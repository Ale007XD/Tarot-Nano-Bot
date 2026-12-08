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
    get_reading_by_id,
    log_analytics_event,
    save_pending_followup,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import followup_question_kb
from bot.services.followup import FOLLOWUP_SKU
from bot.services.payment_service import create_followup_invoice
from bot.services.pricing import get_price_stars
from bot.services.tarot_prompts import sanitize_question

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
    if state is not None:
        await state.set_state(FollowupStates.waiting_for_question)
        await state.update_data(followup_reading_id=reading_id)
        await target_msg.answer(
            t("followup_prompt", lang, price=str(price)),
            reply_markup=followup_question_kb(reading_id, lang, price_stars=price),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if callback.bot is None:
        await _safe_callback_answer(callback)
        return

    raw_uname = getattr(callback.from_user, "username", None)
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
    if not callback.from_user or not callback.bot or not callback.data:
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

    raw_uname = getattr(callback.from_user, "username", None)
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
        await message.answer(
            t("topic_custom_empty", lang),
            reply_markup=followup_question_kb(reading_id, lang),
            parse_mode=None,
        )
        return

    await state.clear()
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[followup] question add_user skipped: {e}")

    await save_pending_followup(user_id, reading_id, cleaned)
    price = get_price_stars(FOLLOWUP_SKU)
    await create_followup_invoice(message.bot, user_id, reading_id=reading_id, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{FOLLOWUP_SKU}")
