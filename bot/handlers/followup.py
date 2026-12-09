"""Follow-up clarifying card callback and optional question FSM handler."""

from __future__ import annotations

import logging
from typing import Any, cast

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.database import (
    add_user,
    consume_free_followup,
    get_reading_by_id,
    get_user_free_followups,
    increment_free_followups,
    log_analytics_event,
    save_pending_followup,
    save_reading,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import followup_question_kb, share_kb
from bot.services.followup import (
    FOLLOWUP_SKU,
    SPREAD_FOLLOWUP,
    draw_clarifier_card,
    generate_followup_reading,
)
from bot.services.payment_service import create_followup_invoice
from bot.services.pricing import get_price_stars
from bot.services.rate_limit import llm_guard
from bot.services.tarot_prompts import sanitize_question
from bot.tools.tarot_tools import CARDS_DIR

router = Router(name="followup_router")


class FollowupStates(StatesGroup):
    waiting_for_question = State()


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[followup] log_analytics_event({event_name}) skipped: {e}")


async def _safe_callback_answer(callback: CallbackQuery) -> None:
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[followup] callback.answer ignored: {e}")


async def _safe_get_free_followups(user_id: int) -> int:
    try:
        return await get_user_free_followups(user_id)
    except Exception as e:
        logging.debug(f"[followup] get_user_free_followups skipped: {e}")
        return 0


async def _deliver_free_followup(
    target_message: Message,
    *,
    user_id: int,
    reading: dict[str, Any],
    question: str | None,
    lang: str,
) -> None:
    if not llm_guard.try_acquire_lock(user_id):
        await increment_free_followups(user_id, 1)
        await target_message.answer(t("err_request_in_progress", lang), parse_mode=None)
        return

    try:
        decision = llm_guard.consume_rate_limit(user_id)
        if not decision.allowed:
            await increment_free_followups(user_id, 1)
            await target_message.answer(
                t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                parse_mode=None,
            )
            return

        parent_spread = str(reading["spread"])
        parent_cards = str(reading["cards"])
        parent_interp = str(reading["interpretation"])
        drawn = draw_clarifier_card(parent_cards or None)
        card_name = str(drawn["card_name"])
        card_file = str(drawn["card_file"])

        try:
            interpretation = await generate_followup_reading(
                parent_spread=parent_spread,
                parent_cards=parent_cards,
                parent_interpretation=parent_interp,
                clarifier_card=card_name,
                question=question,
                language=lang,
            )
        except Exception as e:
            logging.error(f"[followup] free clarifier generation failed: {e}")
            await increment_free_followups(user_id, 1)
            await target_message.answer(t("err_reading_failed", lang), parse_mode=None)
            return
    finally:
        llm_guard.release_lock(user_id)

    raw_fu_id: object = await save_reading(
        user_id=user_id,
        spread=SPREAD_FOLLOWUP,
        cards=f"Clarifier: {card_name}",
        interpretation=interpretation,
        paid=0,
        execution_id=f"followup_free:{reading['id']}",
        trace_hash=None,
    )
    followup_reading_id = (
        raw_fu_id
        if isinstance(raw_fu_id, int) and not isinstance(raw_fu_id, bool) and raw_fu_id > 0
        else None
    )
    await _safe_log_event(user_id, "followup_free_used", meta=str(reading["id"]))

    title_line = t("followup_free_title", lang)
    from aiogram.types import FSInputFile

    img_path = CARDS_DIR / card_file
    if img_path.exists():
        try:
            await target_message.answer_photo(photo=FSInputFile(img_path), caption=title_line)
        except Exception:
            await target_message.answer_photo(
                photo=FSInputFile(img_path), caption=title_line, parse_mode=None
            )

    msg_parts = [title_line]
    if question:
        msg_parts.append(t("reading_question_header", lang, question=question))
    msg_parts.extend([f"🃏 {card_name}", interpretation])
    msg = "\n\n".join(msg_parts)
    kb = share_kb(
        lang,
        ref_user_id=user_id,
        reading_id=followup_reading_id,
        allow_followup=False,
    )
    try:
        if len(msg) > 4000:
            await target_message.answer(msg[:4000])
            await target_message.answer(msg[4000:], reply_markup=kb)
        else:
            await target_message.answer(msg, reply_markup=kb)
    except TelegramBadRequest:
        await target_message.answer(msg[:4000], reply_markup=kb, parse_mode=None)


async def _safe_get_reading_by_id(reading_id: int) -> dict[str, Any] | None:
    if reading_id <= 0:
        return None
    try:
        return await get_reading_by_id(reading_id)
    except Exception as e:
        logging.debug(f"[followup] get_reading_by_id skipped: {e}")
        return None


def _parse_trailing_id(data: str, prefix: str) -> int:
    if not data.startswith(prefix):
        return 0
    raw = data[len(prefix) :].strip()
    try:
        val = int(raw)
    except ValueError:
        return 0
    return val if val > 0 else 0


@router.callback_query(lambda c: bool(c.data and c.data.startswith("fu:ask:")))
async def handle_followup_ask(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    reading_id = _parse_trailing_id(callback.data, "fu:ask:")

    reading = await _safe_get_reading_by_id(reading_id)
    if reading is None or int(reading["user_id"]) != user_id:
        await target_msg.answer(t("followup_not_found", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    price = get_price_stars(FOLLOWUP_SKU)
    free_fu = await _safe_get_free_followups(user_id)
    if state is not None:
        await state.set_state(FollowupStates.waiting_for_question)
        await state.update_data(followup_reading_id=reading_id)
        prompt_text = (
            t("followup_free_prompt", lang)
            if free_fu > 0
            else t("followup_prompt", lang, price=str(price))
        )
        await target_msg.answer(
            prompt_text,
            reply_markup=followup_question_kb(
                reading_id, lang, price_stars=price, free_followups=free_fu
            ),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if free_fu > 0 and await consume_free_followup(user_id):
        await _safe_callback_answer(callback)
        await _deliver_free_followup(
            target_msg,
            user_id=user_id,
            reading=reading,
            question=None,
            lang=lang,
        )
        return

    if callback.bot is None:
        await _safe_callback_answer(callback)
        return

    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[followup] headless add_user skipped: {e}")

    await save_pending_followup(user_id, reading_id, None)
    await create_followup_invoice(callback.bot, user_id, reading_id=reading_id, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{FOLLOWUP_SKU}")
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: c.data == "fu:cancel")
async def handle_followup_cancel(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return

    if state is not None:
        await state.clear()

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    lang = lang_from_user(callback.from_user)
    await target_msg.answer(t("followup_cancelled", lang), parse_mode=None)
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("fu:go:")))
async def handle_followup_go(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if state is not None:
        await state.clear()
    if not callback.from_user or not callback.data:
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    reading_id = _parse_trailing_id(callback.data, "fu:go:")
    reading = await _safe_get_reading_by_id(reading_id)
    if reading is None or int(reading["user_id"]) != user_id:
        if callback.message is not None:
            target_msg = (
                callback.message
                if isinstance(callback.message, Message)
                else cast("Message", callback.message)
            )
            await target_msg.answer(t("followup_not_found", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if callback.message is not None and await consume_free_followup(user_id):
        target_msg = (
            callback.message
            if isinstance(callback.message, Message)
            else cast("Message", callback.message)
        )
        await _safe_callback_answer(callback)
        await _deliver_free_followup(
            target_msg,
            user_id=user_id,
            reading=reading,
            question=None,
            lang=lang,
        )
        return

    if not callback.bot:
        await _safe_callback_answer(callback)
        return

    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[followup] fu:go add_user skipped: {e}")

    await save_pending_followup(user_id, reading_id, None)
    price = get_price_stars(FOLLOWUP_SKU)
    await create_followup_invoice(callback.bot, user_id, reading_id=reading_id, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{FOLLOWUP_SKU}")
    await _safe_callback_answer(callback)


@router.message(FollowupStates.waiting_for_question, F.text, ~F.text.startswith("/"))
async def handle_followup_question_input(message: Message, state: FSMContext) -> None:
    if not message.from_user or not message.bot:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    state_data = await state.get_data()
    raw_rid = state_data.get("followup_reading_id")
    reading_id = (
        raw_rid if isinstance(raw_rid, int) and not isinstance(raw_rid, bool) and raw_rid > 0 else 0
    )

    reading = await _safe_get_reading_by_id(reading_id)
    if reading is None or int(reading["user_id"]) != user_id:
        await state.clear()
        await message.answer(t("followup_not_found", lang), parse_mode=None)
        return

    raw_text = message.text if isinstance(message.text, str) else ""
    cleaned = sanitize_question(raw_text)
    if not cleaned:
        free_fu = await _safe_get_free_followups(user_id)
        await message.answer(
            t("topic_custom_empty", lang),
            reply_markup=followup_question_kb(reading_id, lang, free_followups=free_fu),
            parse_mode=None,
        )
        return

    await state.clear()
    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[followup] question add_user skipped: {e}")

    if await consume_free_followup(user_id):
        await _deliver_free_followup(
            message,
            user_id=user_id,
            reading=reading,
            question=cleaned,
            lang=lang,
        )
        return

    await save_pending_followup(user_id, reading_id, cleaned)
    price = get_price_stars(FOLLOWUP_SKU)
    await create_followup_invoice(message.bot, user_id, reading_id=reading_id, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{FOLLOWUP_SKU}")
