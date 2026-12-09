"""Opt-in daily Card of the Day reminder command and inline settings handler."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import cast

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot import config as bot_config
from bot.database import (
    add_user,
    get_latest_cached_card_of_day,
    get_user_reminder,
    get_user_streak,
    log_analytics_event,
    save_card_checkin,
    upsert_user_reminder,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import checkin_after_kb, reminder_settings_kb
from bot.services.retention import (
    DEFAULT_REMINDER_HOUR,
    DEFAULT_REMINDER_MINUTE,
    MAX_TZ_OFFSET_MIN,
    MIN_TZ_OFFSET_MIN,
    days_until_next_reward,
    default_tz_for_lang,
    effective_current_streak,
    format_hhmm,
    format_tz_offset,
    parse_reminder_time,
)

router = Router(name="reminder_router")


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[reminder] log_analytics_event({event_name}) skipped: {e}")


async def _safe_callback_answer(callback: CallbackQuery) -> None:
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[reminder] callback.answer ignored: {e}")


async def _render_reminder_panel(user_id: int, lang: str) -> tuple[str, InlineKeyboardMarkup]:
    rem = await get_user_reminder(user_id)
    streak = await get_user_streak(user_id)

    today_iso = datetime.now(UTC).date().isoformat()
    raw_current = int(streak.get("current_streak") or 0)
    raw_last = streak.get("last_draw_date")
    last_date_str = str(raw_last) if raw_last else None
    active_streak = effective_current_streak(raw_current, last_date_str, today_iso)
    best = int(streak.get("longest_streak") or 0)

    cfg_days = getattr(bot_config, "STREAK_REWARD_DAYS", 7)
    try:
        reward_days = max(2, int(cfg_days))
    except (TypeError, ValueError):
        reward_days = 7
    left = days_until_next_reward(active_streak, reward_days)

    if rem is not None:
        enabled = bool(rem["enabled"])
        hour_local = int(rem["hour_local"])
        minute_local = int(rem["minute_local"])
        tz_offset_min = int(rem["tz_offset_min"])
    else:
        enabled = False
        hour_local = DEFAULT_REMINDER_HOUR
        minute_local = DEFAULT_REMINDER_MINUTE
        tz_offset_min = default_tz_for_lang(lang)

    status_str = t("reminder_status_on" if enabled else "reminder_status_off", lang)
    text = t(
        "reminder_panel",
        lang,
        status=status_str,
        time_str=format_hhmm(hour_local, minute_local),
        tz_str=format_tz_offset(tz_offset_min),
        streak=str(active_streak),
        best=str(best),
        reward_days=str(reward_days),
        left=str(left),
    )
    kb = reminder_settings_kb(
        lang,
        enabled=enabled,
        hour_local=hour_local,
        minute_local=minute_local,
        tz_offset_min=tz_offset_min,
    )
    return text, kb


@router.message(Command("reminder"))
async def cmd_reminder(message: Message, command: CommandObject | None = None) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[reminder] add_user skipped: {e}")

    raw_args = command.args if (command is not None and command.args is not None) else ""
    if not raw_args and isinstance(message.text, str):
        parts = message.text.strip().split(maxsplit=1)
        raw_args = parts[1] if len(parts) > 1 else ""
    arg = raw_args.strip().lower()

    invalid = False
    if arg in ("off", "stop", "disable", "выкл"):
        await upsert_user_reminder(user_id, enabled=False, language=lang)
        await _safe_log_event(user_id, "reminder_disabled", meta="command")
    elif arg in ("on", "enable", "вкл"):
        await upsert_user_reminder(user_id, enabled=True, language=lang)
        await _safe_log_event(user_id, "reminder_enabled", meta="command")
    elif arg:
        parsed = parse_reminder_time(arg)
        if parsed is not None:
            hour, minute = parsed
            await upsert_user_reminder(
                user_id,
                enabled=True,
                hour_local=hour,
                minute_local=minute,
                language=lang,
            )
            await _safe_log_event(user_id, "reminder_enabled", meta=format_hhmm(hour, minute))
        else:
            invalid = True

    panel_text, kb = await _render_reminder_panel(user_id, lang)
    out_text = f"{t('reminder_invalid_time', lang)}\n\n{panel_text}" if invalid else panel_text
    await message.answer(out_text, reply_markup=kb, parse_mode=None)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("rem:")))
async def handle_reminder_callback(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message or not callback.data:
        return

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[reminder] callback add_user skipped: {e}")

    payload = callback.data[4:]
    if payload == "menu":
        panel_text, kb = await _render_reminder_panel(user_id, lang)
        await target_msg.answer(panel_text, reply_markup=kb, parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if payload == "on":
        await upsert_user_reminder(user_id, enabled=True, language=lang)
        await _safe_log_event(user_id, "reminder_enabled", meta="button")
    elif payload == "off":
        await upsert_user_reminder(user_id, enabled=False, language=lang)
        await _safe_log_event(user_id, "reminder_disabled", meta="button")
    elif payload.startswith("time:"):
        try:
            hour = int(payload.split(":", 1)[1])
        except ValueError:
            await _safe_callback_answer(callback)
            return
        if not (0 <= hour <= 23):
            await _safe_callback_answer(callback)
            return
        await upsert_user_reminder(
            user_id,
            enabled=True,
            hour_local=hour,
            minute_local=0,
            language=lang,
        )
        await _safe_log_event(user_id, "reminder_enabled", meta=format_hhmm(hour, 0))
    elif payload.startswith("tz:"):
        try:
            offset = int(payload.split(":", 1)[1])
        except ValueError:
            await _safe_callback_answer(callback)
            return
        if not (MIN_TZ_OFFSET_MIN <= offset <= MAX_TZ_OFFSET_MIN):
            await _safe_callback_answer(callback)
            return
        existing = await get_user_reminder(user_id)
        existing_enabled = bool(existing["enabled"]) if existing is not None else False
        await upsert_user_reminder(
            user_id,
            enabled=existing_enabled,
            tz_offset_min=offset,
            language=lang,
        )
    else:
        await _safe_callback_answer(callback)
        return

    panel_text, kb = await _render_reminder_panel(user_id, lang)
    try:
        await target_msg.edit_text(panel_text, reply_markup=kb, parse_mode=None)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e).lower():
            await target_msg.answer(panel_text, reply_markup=kb, parse_mode=None)
    except Exception:
        await target_msg.answer(panel_text, reply_markup=kb, parse_mode=None)

    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("checkin:")))
async def handle_evening_checkin(callback: CallbackQuery) -> None:
    """Record 1-tap evening reflection score for today's Card of the Day."""
    if not callback.from_user or not callback.message or not callback.data:
        return

    parts = callback.data.split(":")
    if len(parts) != 3:
        await _safe_callback_answer(callback)
        return
    exec_date, score = parts[1].strip(), parts[2].strip().lower()
    if score not in ("hit", "partial", "miss"):
        await _safe_callback_answer(callback)
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    cached = await get_latest_cached_card_of_day(user_id, exec_date, preferred_language=lang)
    card_name = cached[0] if cached is not None else "Card of the Day"
    await save_card_checkin(user_id, exec_date, card_name, score)
    await _safe_log_event(user_id, "evening_checkin", meta=score)

    reply_text = t(f"checkin_reply_{score}", lang)
    kb = checkin_after_kb(lang, show_story=(score == "hit"))
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    try:
        await target_msg.edit_text(reply_text, reply_markup=kb, parse_mode=None)
    except TelegramBadRequest:
        await target_msg.answer(reply_text, reply_markup=kb, parse_mode=None)
    except Exception:
        await target_msg.answer(reply_text, reply_markup=kb, parse_mode=None)
    await _safe_callback_answer(callback)
