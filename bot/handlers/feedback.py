"""Inline thumbs-up / thumbs-down reading quality feedback callback handler."""

from __future__ import annotations

import logging
from typing import Any, cast

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot.database import (
    FEEDBACK_REASONS,
    get_reading_by_id,
    log_analytics_event,
    set_feedback_reason,
    upsert_reading_feedback,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import update_feedback_markup

router = Router(name="feedback_router")


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[feedback] log_analytics_event({event_name}) skipped: {e}")


async def _safe_callback_answer(
    callback: CallbackQuery,
    text: str | None = None,
) -> None:
    try:
        if text is not None:
            await callback.answer(text)
        else:
            await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[feedback] callback.answer ignored: {e}")


async def _safe_get_reading_by_id(reading_id: int) -> dict[str, Any] | None:
    if reading_id <= 0:
        return None
    try:
        return await get_reading_by_id(reading_id)
    except Exception as e:
        logging.debug(f"[feedback] get_reading_by_id skipped: {e}")
        return None


async def _edit_feedback_markup(
    callback: CallbackQuery,
    reading_id: int,
    lang: str,
    rating: int,
    *,
    show_reasons: bool,
) -> None:
    if callback.message is None:
        return
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    current_markup = getattr(target_msg, "reply_markup", None)
    typed_markup = current_markup if isinstance(current_markup, InlineKeyboardMarkup) else None
    new_kb = update_feedback_markup(
        typed_markup, reading_id, lang, user_rating=rating, show_reasons=show_reasons
    )
    try:
        await target_msg.edit_reply_markup(reply_markup=new_kb)
    except Exception as e:
        logging.debug(f"[feedback] edit_reply_markup skipped: {e}")


@router.callback_query(lambda c: bool(c.data and c.data.startswith("fbr:")))
async def handle_feedback_reason(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.data:
        return

    parts = callback.data.split(":")
    if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in FEEDBACK_REASONS:
        await _safe_callback_answer(callback)
        return

    reading_id, reason = int(parts[1]), parts[2]
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)

    reading = await _safe_get_reading_by_id(reading_id)
    if reading is None or int(reading["user_id"]) != user_id:
        await _safe_callback_answer(callback, text=t("fb_not_found", lang))
        return

    if await set_feedback_reason(reading_id, user_id, reason):
        await _safe_log_event(user_id, "feedback_reason", meta=f"{reading['spread']}:{reason}")
    await _edit_feedback_markup(callback, reading_id, lang, -1, show_reasons=False)
    await _safe_callback_answer(callback, text=t("fb_reason_thanks", lang))


@router.callback_query(lambda c: bool(c.data and c.data.startswith("fb:")))
async def handle_reading_feedback(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.data:
        return

    parts = callback.data.split(":")
    if len(parts) != 3 or parts[0] != "fb":
        await _safe_callback_answer(callback)
        return

    try:
        reading_id = int(parts[1])
        rating = int(parts[2])
    except ValueError:
        await _safe_callback_answer(callback)
        return

    if reading_id <= 0 or rating not in (-1, 1):
        await _safe_callback_answer(callback)
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)

    reading = await _safe_get_reading_by_id(reading_id)
    if reading is None or int(reading["user_id"]) != user_id:
        await _safe_callback_answer(callback, text=t("fb_not_found", lang))
        return

    spread = str(reading["spread"])
    res = await upsert_reading_feedback(reading_id, user_id, spread, rating)
    if res.get("changed"):
        vote_label = "up" if rating == 1 else "down"
        await _safe_log_event(user_id, "reading_feedback", meta=f"{spread}:{vote_label}")

    # Ask for a reason only when the vote has just become a thumbs-down.
    await _edit_feedback_markup(
        callback, reading_id, lang, rating, show_reasons=rating == -1 and bool(res.get("changed"))
    )

    toast = t("fb_thanks_up" if rating == 1 else "fb_thanks_down", lang)
    await _safe_callback_answer(callback, text=toast)
