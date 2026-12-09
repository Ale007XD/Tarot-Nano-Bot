"""Social viral & Weekly Wrapped handlers: /pair, /gift, /weekly + deep-link claimers."""

from __future__ import annotations

import inspect
import logging
from pathlib import Path
from typing import Any, cast

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, FSInputFile, Message

from bot.database import (
    add_user,
    claim_gift_card,
    complete_pair_reading,
    create_gift_card,
    create_pair_reading,
    get_cached_weekly_summary,
    get_pair_reading,
    get_pending_gift,
    get_recent_daily_cards,
    log_analytics_event,
    save_pending_gift,
    save_reading,
    save_weekly_summary_cache,
)
from bot.handlers.tarot import _send_spread_cards_media
from bot.i18n import lang_from_user, t
from bot.keyboards import (
    get_bot_username,
    gift_occasion_kb,
    gift_received_kb,
    gift_recipient_kb,
    gift_share_kb,
    pair_invite_kb,
    pair_join_kb,
    pair_mode_kb,
    pair_result_kb,
    pair_topic_kb,
    start_kb,
    weekly_wrapped_kb,
)
from bot.services.payment_service import (
    create_gift_spread_invoice,
    create_pair_deep_invoice,
)
from bot.services.pricing import get_price_stars
from bot.services.rate_limit import llm_guard
from bot.services.social_viral import (
    GIFT_OCCASIONS,
    GIFT_SPREAD_SKU,
    PAIR_DEEP_SKU,
    PAIR_MODES,
    draw_gift_card,
    draw_pair_half,
    generate_gift_message,
    generate_pair_basic_synthesis,
    generate_pair_half_teaser,
    generate_share_token,
    gift_occasion_label,
    pair_mode_label,
    sanitize_person_name,
)
from bot.services.spreads import SPREAD_PAIR, SPREAD_WEEKLY
from bot.services.story_card import build_weekly_wrapped_story_async
from bot.services.tarot_prompts import sanitize_question
from bot.services.weekly_wrapped import (
    MAX_WEEKLY_CARDS,
    MIN_WEEKLY_CARDS,
    current_iso_week_key,
    generate_weekly_wrapped_text,
    pick_dominant_archetype,
)
from bot.tools.tarot_tools import CARDS_DIR

router = Router(name="social_router")


class PairStates(StatesGroup):
    waiting_for_topic = State()


class GiftStates(StatesGroup):
    waiting_for_recipient = State()


async def _maybe_await(value: object) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _user_display_name(user: object, fallback: str) -> str:
    if user is None:
        return fallback
    first_raw: object = getattr(user, "first_name", None)
    if isinstance(first_raw, str) and first_raw.strip():
        return sanitize_person_name(first_raw, fallback)
    uname_raw: object = getattr(user, "username", None)
    if isinstance(uname_raw, str) and uname_raw.strip():
        return sanitize_person_name(uname_raw, fallback)
    return fallback


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[social] log_analytics_event({event_name}) skipped: {e}")


async def _safe_ensure_user(user_id: int, username: str | None, lang: str) -> None:
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[social] add_user skipped: {e}")


async def _safe_callback_answer(
    callback: CallbackQuery,
    text: str | None = None,
    *,
    show_alert: bool = False,
) -> None:
    try:
        if text is not None:
            await callback.answer(text, show_alert=show_alert)
        else:
            await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[social] callback.answer ignored: {e}")


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await _maybe_await(message.answer(text, **kwargs))
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await _maybe_await(message.answer(text, **fallback_kwargs))
        raise


async def _safe_answer_photo_or_text(
    message: Message,
    *,
    image_path: Path | None,
    text: str,
    reply_markup: Any = None,
    buffered_photo: BufferedInputFile | None = None,
) -> None:
    photo_obj: FSInputFile | BufferedInputFile | None = buffered_photo
    if photo_obj is None and image_path is not None and image_path.exists():
        photo_obj = FSInputFile(image_path)

    if photo_obj is not None and len(text) <= 1024:
        try:
            await _maybe_await(
                message.answer_photo(photo=photo_obj, caption=text, reply_markup=reply_markup)
            )
            return
        except TelegramBadRequest as e:
            if "can't parse entities" in str(e).lower():
                await _maybe_await(
                    message.answer_photo(
                        photo=photo_obj,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=None,
                    )
                )
                return
            logging.debug(f"[social] answer_photo failed, falling back to text: {e}")
    elif photo_obj is not None:
        try:
            await _maybe_await(message.answer_photo(photo=photo_obj))
        except Exception as e:
            logging.debug(f"[social] standalone photo skipped: {e}")

    await _safe_answer(message, text, reply_markup=reply_markup)


async def _safe_send_bot_message(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    reply_markup: Any = None,
) -> None:
    try:
        await _maybe_await(bot.send_message(chat_id, text, reply_markup=reply_markup))
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            await _maybe_await(
                bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode=None)
            )
            return
        logging.debug(f"[social] bot.send_message to {chat_id} ignored: {e}")
    except Exception as e:
        logging.debug(f"[social] bot.send_message to {chat_id} skipped: {e}")


# ---------------------------------------------------------------------------
# Dual-Player Pair Reading ("Mirror of Bond")
# ---------------------------------------------------------------------------


async def _execute_pair_creator_half(
    target_message: Message,
    *,
    user_id: int,
    creator_name: str,
    mode: str,
    topic: str | None,
    lang: str,
) -> None:
    if not llm_guard.try_acquire_lock(user_id):
        await _safe_answer(target_message, t("err_request_in_progress", lang), parse_mode=None)
        return

    try:
        decision = llm_guard.consume_rate_limit(user_id)
        if not decision.allowed:
            await _safe_answer(
                target_message,
                t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                parse_mode=None,
            )
            return

        drawn = draw_pair_half()
        cards_text = str(drawn["cards_text"])
        card_files = [str(f) for f in drawn["card_files"]]
        teaser = await generate_pair_half_teaser(
            creator_name=creator_name,
            mode=mode,
            cards_text=cards_text,
            topic=topic,
            language=lang,
        )
    finally:
        llm_guard.release_lock(user_id)

    token = generate_share_token()
    await create_pair_reading(
        token=token,
        creator_id=user_id,
        creator_name=creator_name,
        mode=mode,
        topic=topic,
        language=lang,
        cards_a=cards_text,
        card_files_a=card_files,
    )
    await _safe_log_event(user_id, "pair_created", meta=mode)

    mode_str = pair_mode_label(mode, lang)
    await _send_spread_cards_media(
        target_message,
        image_paths=[CARDS_DIR / fname for fname in card_files],
        caption=f"💞 {mode_str}",
    )
    body = t("pair_creator_ready", lang, mode=mode_str, cards=cards_text, teaser=teaser)
    await _safe_answer(
        target_message,
        body,
        reply_markup=pair_invite_kb(lang, token),
    )


@router.message(Command("pair"))
async def cmd_pair(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user:
        return
    if state is not None:
        await state.clear()

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)
    await _safe_answer(message, t("pair_mode_prompt", lang), reply_markup=pair_mode_kb(lang))


@router.callback_query(lambda c: c.data == "pair:start")
async def handle_pair_start(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(target_msg, t("pair_mode_prompt", lang), reply_markup=pair_mode_kb(lang))
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: c.data == "pair:cancel")
async def handle_pair_cancel(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()
    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(target_msg, t("pair_cancelled", lang), parse_mode=None)
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("pair:mode:")))
async def handle_pair_mode(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    mode = callback.data.split("pair:mode:", 1)[1].strip()
    if mode not in PAIR_MODES:
        await _safe_callback_answer(callback)
        return

    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    if state is not None:
        await state.set_state(PairStates.waiting_for_topic)
        await state.update_data(pair_mode=mode)
        await _safe_answer(
            target_msg,
            t("pair_topic_prompt", lang),
            reply_markup=pair_topic_kb(mode, lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    await _safe_callback_answer(callback)
    default_name = "Участник 1" if lang == "ru" else "Person A"
    creator_name = _user_display_name(callback.from_user, default_name)
    await _execute_pair_creator_half(
        target_msg,
        user_id=callback.from_user.id,
        creator_name=creator_name,
        mode=mode,
        topic=None,
        lang=lang,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("pair:go:")))
async def handle_pair_skip_topic(
    callback: CallbackQuery,
    state: FSMContext | None = None,
) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if state is not None:
        await state.clear()

    mode = callback.data.split("pair:go:", 1)[1].strip()
    if mode not in PAIR_MODES:
        mode = "love"

    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_callback_answer(callback)
    default_name = "Участник 1" if lang == "ru" else "Person A"
    creator_name = _user_display_name(callback.from_user, default_name)
    await _execute_pair_creator_half(
        target_msg,
        user_id=callback.from_user.id,
        creator_name=creator_name,
        mode=mode,
        topic=None,
        lang=lang,
    )


@router.message(PairStates.waiting_for_topic, F.text, ~F.text.startswith("/"))
async def handle_pair_topic_input(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)
    data = await state.get_data()
    raw_mode = data.get("pair_mode")
    mode = raw_mode if isinstance(raw_mode, str) and raw_mode in PAIR_MODES else "love"

    cleaned = sanitize_question(message.text)
    if not cleaned:
        await _safe_answer(
            message,
            t("topic_custom_empty", lang),
            reply_markup=pair_topic_kb(mode, lang),
            parse_mode=None,
        )
        return

    await state.clear()
    default_name = "Участник 1" if lang == "ru" else "Person A"
    creator_name = _user_display_name(message.from_user, default_name)
    await _execute_pair_creator_half(
        message,
        user_id=message.from_user.id,
        creator_name=creator_name,
        mode=mode,
        topic=cleaned,
        lang=lang,
    )


async def handle_pair_deeplink(
    message: Message,
    *,
    user_id: int,
    lang: str,
    token: str,
) -> None:
    """Handle `/start pair_<token>` invitation for Partner 2 (or self-preview for Creator)."""
    pair = await get_pair_reading(token)
    if pair is None:
        await _safe_answer(
            message,
            t("pair_not_found", lang),
            reply_markup=start_kb(lang),
            parse_mode=None,
        )
        return

    if str(pair["status"]) != "waiting":
        await _safe_answer(
            message,
            t("pair_already_done", lang),
            reply_markup=start_kb(lang),
            parse_mode=None,
        )
        return

    if int(pair["creator_id"]) == user_id:
        await _safe_answer(
            message,
            t("pair_self_join_hint", lang),
            reply_markup=pair_invite_kb(lang, str(pair["token"])),
            parse_mode=None,
        )
        return

    mode_str = pair_mode_label(str(pair["mode"]), lang)
    invite_text = t(
        "pair_invite_card",
        lang,
        creator=str(pair["creator_name"]),
        mode=mode_str,
        cards=str(pair["cards_a"]),
    )
    await _safe_answer(
        message,
        invite_text,
        reply_markup=pair_join_kb(lang, str(pair["token"])),
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("pair:join:")))
async def handle_pair_join(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    token = callback.data.split("pair:join:", 1)[1].strip().lower()
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    pair = await get_pair_reading(token)
    if pair is None:
        await _safe_answer(target_msg, t("pair_not_found", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if str(pair["status"]) != "waiting":
        await _safe_answer(target_msg, t("pair_already_done", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if int(pair["creator_id"]) == user_id:
        await _safe_answer(
            target_msg,
            t("pair_self_join_hint", lang),
            reply_markup=pair_invite_kb(lang, token),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if not llm_guard.try_acquire_lock(user_id):
        await _safe_answer(target_msg, t("err_request_in_progress", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    try:
        decision = llm_guard.consume_rate_limit(user_id)
        if not decision.allowed:
            await _safe_answer(
                target_msg,
                t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                parse_mode=None,
            )
            await _safe_callback_answer(callback)
            return

        default_b = "Участник 2" if lang == "ru" else "Person B"
        partner_name = _user_display_name(callback.from_user, default_b)
        drawn = draw_pair_half(exclude_cards=str(pair["cards_a"]))
        cards_b = str(drawn["cards_text"])
        card_files_b = [str(f) for f in drawn["card_files"]]
        topic = str(pair["topic"]) if pair.get("topic") else None

        synthesis = await generate_pair_basic_synthesis(
            creator_name=str(pair["creator_name"]),
            partner_name=partner_name,
            mode=str(pair["mode"]),
            cards_a=str(pair["cards_a"]),
            cards_b=cards_b,
            topic=topic,
            language=lang,
        )
    finally:
        llm_guard.release_lock(user_id)

    completed = await complete_pair_reading(
        token=token,
        partner_id=user_id,
        partner_name=partner_name,
        cards_b=cards_b,
        card_files_b=card_files_b,
        basic_result=synthesis,
    )
    if not completed:
        await _safe_answer(target_msg, t("pair_already_done", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    await _safe_callback_answer(callback)
    await _safe_log_event(user_id, "pair_completed", meta=str(pair["mode"]))
    await save_reading(
        user_id=user_id,
        spread=SPREAD_PAIR,
        cards=f"{pair['cards_a']}\n---\n{cards_b}",
        interpretation=synthesis,
        paid=0,
        execution_id=f"pair:{token}",
        trace_hash=None,
    )

    mode_label = pair_mode_label(str(pair["mode"]), lang)
    partner_header = t(
        "pair_synthesis_header",
        lang,
        mode=mode_label,
        creator_name=str(pair["creator_name"]),
        partner_name=partner_name,
        cards_a=str(pair["cards_a"]),
        cards_b=cards_b,
    )
    await _send_spread_cards_media(
        target_msg,
        image_paths=[CARDS_DIR / fname for fname in card_files_b],
        caption=f"💞 {mode_label}",
    )
    partner_msg = f"{partner_header}\n\n{synthesis}"
    await _safe_answer(
        target_msg,
        partner_msg,
        reply_markup=pair_result_kb(lang, token, deep_unlocked=False),
    )

    if callback.bot is not None:
        creator_id = int(pair["creator_id"])
        creator_lang = str(pair.get("language") or lang)
        creator_header = t(
            "pair_synthesis_header",
            creator_lang,
            mode=pair_mode_label(str(pair["mode"]), creator_lang),
            creator_name=str(pair["creator_name"]),
            partner_name=partner_name,
            cards_a=str(pair["cards_a"]),
            cards_b=cards_b,
        )
        creator_text = (
            t("pair_creator_notify", creator_lang, partner_name=partner_name)
            + f"{creator_header}\n\n{synthesis}"
        )
        await _safe_send_bot_message(
            callback.bot,
            creator_id,
            creator_text,
            reply_markup=pair_result_kb(creator_lang, token, deep_unlocked=False),
        )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("pair:deep:")))
async def handle_pair_deep_buy(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    token = callback.data.split("pair:deep:", 1)[1].strip().lower()
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )

    pair = await get_pair_reading(token)
    if pair is None or str(pair["status"]) != "completed":
        await _safe_answer(target_msg, t("pair_not_found", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if pair.get("deep_result"):
        await _safe_answer(
            target_msg,
            t("pair_deep_already_unlocked", lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if callback.bot is None:
        await _safe_callback_answer(callback)
        return

    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    price = get_price_stars(PAIR_DEEP_SKU)
    await create_pair_deep_invoice(callback.bot, user_id, token=token, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{PAIR_DEEP_SKU}")
    await _safe_callback_answer(callback)


# ---------------------------------------------------------------------------
# Gift Support Cards & Gift Certificates ("Карта другу")
# ---------------------------------------------------------------------------


async def _execute_gift_create(
    target_message: Message,
    *,
    sender_id: int,
    sender_name: str,
    recipient_name: str,
    occasion: str,
    lang: str,
) -> None:
    if not llm_guard.try_acquire_lock(sender_id):
        await _safe_answer(target_message, t("err_request_in_progress", lang), parse_mode=None)
        return

    try:
        decision = llm_guard.consume_rate_limit(sender_id)
        if not decision.allowed:
            await _safe_answer(
                target_message,
                t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                parse_mode=None,
            )
            return

        token = generate_share_token()
        drawn = draw_gift_card(token)
        card_name = str(drawn["card_name"])
        card_file = str(drawn["card_file"])
        blessing = await generate_gift_message(
            sender_name=sender_name,
            recipient_name=recipient_name,
            occasion=occasion,
            card_name=card_name,
            language=lang,
        )
    finally:
        llm_guard.release_lock(sender_id)

    await save_pending_gift(sender_id, recipient_name, occasion)
    await create_gift_card(
        token=token,
        sender_id=sender_id,
        sender_name=sender_name,
        recipient_name=recipient_name,
        occasion=occasion,
        language=lang,
        card_name=card_name,
        card_file=card_file,
        message_text=blessing,
        bonus_spreads=0,
        paid=0,
    )
    await _safe_log_event(sender_id, "gift_created", meta=f"free:{occasion}")

    text = t(
        "gift_ready_free",
        lang,
        recipient=recipient_name,
        occasion=gift_occasion_label(occasion, lang),
        card=card_name,
        message=blessing,
    )
    kb = gift_share_kb(lang, token, occasion=occasion, is_paid=False)
    await _safe_answer_photo_or_text(
        target_message,
        image_path=CARDS_DIR / card_file,
        text=text,
        reply_markup=kb,
    )


@router.message(Command("gift"))
async def cmd_gift(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user:
        return
    if state is not None:
        await state.clear()

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)
    await _safe_answer(
        message,
        t("gift_occasion_prompt", lang),
        reply_markup=gift_occasion_kb(lang),
    )


@router.callback_query(lambda c: c.data == "gift:start")
async def handle_gift_start(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(
        target_msg,
        t("gift_occasion_prompt", lang),
        reply_markup=gift_occasion_kb(lang),
    )
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: c.data == "gift:cancel")
async def handle_gift_cancel(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()
    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(target_msg, t("gift_cancelled", lang), parse_mode=None)
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("gift:occ:")))
async def handle_gift_occasion(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    occasion = callback.data.split("gift:occ:", 1)[1].strip()
    if occasion not in GIFT_OCCASIONS:
        await _safe_callback_answer(callback)
        return

    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    if state is not None:
        await state.set_state(GiftStates.waiting_for_recipient)
        await state.update_data(gift_occasion=occasion)
        await _safe_answer(
            target_msg,
            t("gift_recipient_prompt", lang),
            reply_markup=gift_recipient_kb(occasion, lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    await _safe_callback_answer(callback)
    sender_fallback = "Друг" if lang == "ru" else "A friend"
    recip_fallback = "Другу" if lang == "ru" else "Friend"
    await _execute_gift_create(
        target_msg,
        sender_id=callback.from_user.id,
        sender_name=_user_display_name(callback.from_user, sender_fallback),
        recipient_name=recip_fallback,
        occasion=occasion,
        lang=lang,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("gift:skip:")))
async def handle_gift_skip_name(
    callback: CallbackQuery,
    state: FSMContext | None = None,
) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if state is not None:
        await state.clear()

    occasion = callback.data.split("gift:skip:", 1)[1].strip()
    if occasion not in GIFT_OCCASIONS:
        occasion = "support"

    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_callback_answer(callback)
    sender_fallback = "Друг" if lang == "ru" else "A friend"
    recip_fallback = "Другу" if lang == "ru" else "Friend"
    await _execute_gift_create(
        target_msg,
        sender_id=callback.from_user.id,
        sender_name=_user_display_name(callback.from_user, sender_fallback),
        recipient_name=recip_fallback,
        occasion=occasion,
        lang=lang,
    )


@router.message(GiftStates.waiting_for_recipient, F.text, ~F.text.startswith("/"))
async def handle_gift_recipient_input(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        return

    lang = lang_from_user(message.from_user)
    data = await state.get_data()
    raw_occ = data.get("gift_occasion")
    occasion = raw_occ if isinstance(raw_occ, str) and raw_occ in GIFT_OCCASIONS else "support"

    recip_fallback = "Другу" if lang == "ru" else "Friend"
    clean_recip = sanitize_person_name(message.text, "")
    if not clean_recip:
        await _safe_answer(
            message,
            t("topic_custom_empty", lang),
            reply_markup=gift_recipient_kb(occasion, lang),
            parse_mode=None,
        )
        return

    await state.clear()
    sender_fallback = "Друг" if lang == "ru" else "A friend"
    await _execute_gift_create(
        message,
        sender_id=message.from_user.id,
        sender_name=_user_display_name(message.from_user, sender_fallback),
        recipient_name=clean_recip or recip_fallback,
        occasion=occasion,
        lang=lang,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("gift:buy:")))
async def handle_gift_buy_cert(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return
    if callback.bot is None:
        await _safe_callback_answer(callback)
        return

    occasion = callback.data.split("gift:buy:", 1)[1].strip()
    if occasion not in GIFT_OCCASIONS:
        occasion = "support"

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    pending = await get_pending_gift(user_id)
    recip_fallback = "Другу" if lang == "ru" else "Friend"
    recipient_name = pending[0] if pending is not None and pending[0].strip() else recip_fallback
    await save_pending_gift(user_id, recipient_name, occasion)

    price = get_price_stars(GIFT_SPREAD_SKU)
    await create_gift_spread_invoice(
        callback.bot,
        user_id,
        recipient_name=recipient_name,
        occasion=occasion,
        lang=lang,
    )
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{GIFT_SPREAD_SKU}")
    await _safe_callback_answer(callback)


async def handle_gift_deeplink(
    message: Message,
    *,
    user_id: int,
    lang: str,
    token: str,
) -> None:
    """Handle `/start gift_<token>`: sender preview never claims; recipient claims once."""
    claimed = await claim_gift_card(token, user_id)
    if claimed is None:
        await _safe_answer(
            message,
            t("gift_not_found", lang),
            reply_markup=start_kb(lang),
            parse_mode=None,
        )
        return

    if bool(claimed.get("already_claimed")):
        await _safe_answer(
            message,
            t("gift_already_claimed", lang),
            reply_markup=gift_received_kb(lang),
            parse_mode=None,
        )
        return

    header = t(
        "gift_received_header",
        lang,
        sender=str(claimed["sender_name"]),
        recipient=str(claimed["recipient_name"]),
        occasion=gift_occasion_label(str(claimed["occasion"]), lang),
        card=str(claimed["card_name"]),
    )
    body = f"{header}\n\n{claimed['message_text']}"
    is_sender = bool(claimed.get("is_sender"))
    if is_sender:
        body += t("gift_sender_preview_note", lang)
        kb = gift_share_kb(
            lang,
            str(claimed["token"]),
            occasion=str(claimed["occasion"]),
            is_paid=bool(claimed.get("paid")),
        )
    else:
        bonus_granted = int(claimed.get("bonus_granted") or 0)
        if bonus_granted > 0:
            body += t("gift_received_bonus", lang)
        kb = gift_received_kb(lang)
        meta = f"paid:{bonus_granted}" if bool(claimed.get("paid")) else "free"
        await _safe_log_event(user_id, "gift_claimed", meta=meta)

    card_file = str(claimed.get("card_file") or "")
    await _safe_answer_photo_or_text(
        message,
        image_path=(CARDS_DIR / card_file) if card_file else None,
        text=body,
        reply_markup=kb,
    )


# ---------------------------------------------------------------------------
# 7-Day Weekly Tarot Wrapped (/weekly & weekly:open)
# ---------------------------------------------------------------------------


async def _send_weekly_wrapped(
    target_message: Message,
    *,
    user_id: int,
    lang: str,
) -> None:
    cards = await get_recent_daily_cards(user_id, limit=MAX_WEEKLY_CARDS)
    if len(cards) < MIN_WEEKLY_CARDS:
        await _safe_answer(
            target_message,
            t(
                "weekly_need_more_cards",
                lang,
                min_cards=str(MIN_WEEKLY_CARDS),
                count=str(len(cards)),
            ),
            reply_markup=start_kb(lang),
        )
        return

    week_key = current_iso_week_key()
    cached = await get_cached_weekly_summary(user_id, week_key, language=lang)
    _, card_file = pick_dominant_archetype(cards, lang=lang)

    if cached is not None:
        archetype, summary, _ = cached
        await _safe_log_event(user_id, "weekly_wrapped_generated", meta="cache")
    else:
        if not llm_guard.try_acquire_lock(user_id):
            await _safe_answer(target_message, t("err_request_in_progress", lang), parse_mode=None)
            return

        try:
            decision = llm_guard.consume_rate_limit(user_id)
            if not decision.allowed:
                await _safe_answer(
                    target_message,
                    t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                    parse_mode=None,
                )
                return

            archetype, card_file = pick_dominant_archetype(cards, lang=lang)
            summary = await generate_weekly_wrapped_text(
                cards=cards,
                archetype=archetype,
                language=lang,
            )
        finally:
            llm_guard.release_lock(user_id)

        cards_list = [str(row.get("card_name") or "") for row in cards if row.get("card_name")]
        await save_weekly_summary_cache(
            user_id=user_id,
            week_key=week_key,
            language=lang,
            archetype=archetype,
            summary_text=summary,
            cards_list=cards_list,
        )
        await save_reading(
            user_id=user_id,
            spread=SPREAD_WEEKLY,
            cards=", ".join(cards_list),
            interpretation=summary,
            paid=0,
            execution_id=f"weekly:{week_key}",
            trace_hash=None,
        )
        await _safe_log_event(
            user_id,
            "weekly_wrapped_generated",
            meta=f"{week_key}:{len(cards)}",
        )

    png_bytes = await build_weekly_wrapped_story_async(
        archetype_name=archetype,
        summary=summary,
        card_count=len(cards),
        card_file=card_file,
        week_label=week_key,
        lang=lang,
        bot_username=get_bot_username(),
        cards_dir=CARDS_DIR,
    )
    photo = BufferedInputFile(png_bytes, filename=f"weekly_{week_key}.png")
    caption = t(
        "weekly_caption",
        lang,
        week=week_key,
        archetype=archetype,
        count=str(len(cards)),
        summary=summary,
    )
    kb = weekly_wrapped_kb(lang, ref_user_id=user_id)
    await _safe_answer_photo_or_text(
        target_message,
        image_path=None,
        text=caption,
        reply_markup=kb,
        buffered_photo=photo,
    )


@router.message(Command("weekly"))
async def cmd_weekly(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user:
        return
    if state is not None:
        await state.clear()

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)
    await _send_weekly_wrapped(message, user_id=user_id, lang=lang)


@router.callback_query(lambda c: c.data == "weekly:open")
async def handle_weekly_open(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message:
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_ensure_user(user_id, username, lang)

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_callback_answer(callback)
    await _send_weekly_wrapped(target_msg, user_id=user_id, lang=lang)
