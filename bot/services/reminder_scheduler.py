"""Background scheduler for opt-in daily Card of the Day reminders."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter

from bot import config as bot_config
from bot.database import (
    get_enabled_reminders,
    get_latest_cached_card_of_day,
    get_user_last_reading_ts,
    has_drawn_card_on_dates,
    log_analytics_event,
    mark_evening_checkin_sent,
    mark_reengage_sent,
    mark_reminder_sent,
    upsert_user_reminder,
)
from bot.i18n import t
from bot.keyboards import evening_checkin_kb, reengage_push_kb, reminder_push_kb
from bot.services.retention import (
    DEFAULT_EVENING_HOUR,
    DEFAULT_REENGAGE_MIN_HOURS,
    compute_local_datetime,
    days_until_next_reward,
    effective_current_streak,
    is_evening_checkin_due,
    is_reengage_due,
    is_reminder_due,
)


@dataclass
class ReminderTickResult:
    """Counters summarizing one reminder scheduler pass."""

    checked: int = 0
    sent: int = 0
    skipped_not_due: int = 0
    skipped_already_drawn: int = 0
    auto_disabled: int = 0
    errors: int = 0


@dataclass
class RetentionPushResult:
    """Counters summarizing evening check-in or 48h re-engagement scheduler pass."""

    checked: int = 0
    sent: int = 0
    skipped: int = 0
    auto_disabled: int = 0
    errors: int = 0


def build_reminder_push_text(lang: str, effective_streak: int, reward_days: int) -> str:
    """Format daily push copy with active streak encouragement when streak >= 1."""
    if effective_streak >= 1:
        left = days_until_next_reward(effective_streak, reward_days)
        return t("reminder_push_streak", lang, streak=str(effective_streak), left=str(left))
    return t("reminder_push_plain", lang)


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[reminder] log_analytics_event({event_name}) skipped: {e}")


async def run_reminder_tick(
    bot: Bot,
    *,
    now_utc: datetime | None = None,
    send_delay: float = 0.05,
) -> ReminderTickResult:
    """Evaluate all enabled reminders and deliver due daily pushes idempotently."""
    if now_utc is None:
        now = datetime.now(UTC)
    elif now_utc.tzinfo is None:
        now = now_utc.replace(tzinfo=UTC)
    else:
        now = now_utc.astimezone(UTC)

    cfg_reward = getattr(bot_config, "STREAK_REWARD_DAYS", 7)
    try:
        reward_days = max(2, int(cfg_reward))
    except (TypeError, ValueError):
        reward_days = 7

    result = ReminderTickResult()
    rows = await get_enabled_reminders()
    utc_date = now.date().isoformat()

    for row in rows:
        result.checked += 1
        user_id = int(row["user_id"])
        local_dt = compute_local_datetime(now, int(row["tz_offset_min"]))
        local_date = local_dt.date().isoformat()

        if not is_reminder_due(
            int(row["hour_local"]),
            int(row["minute_local"]),
            local_dt,
            row.get("last_sent_date"),
        ):
            result.skipped_not_due += 1
            continue

        if await has_drawn_card_on_dates(user_id, {local_date, utc_date}):
            await mark_reminder_sent(user_id, local_date)
            result.skipped_already_drawn += 1
            continue

        eff_streak = effective_current_streak(
            int(row.get("current_streak") or 0),
            row.get("last_draw_date"),
            local_date,
        )
        lang = str(row.get("language") or "en")
        text = build_reminder_push_text(lang, eff_streak, reward_days)
        kb = reminder_push_kb(lang)

        try:
            await bot.send_message(user_id, text, reply_markup=kb, parse_mode=None)
        except TelegramForbiddenError:
            await upsert_user_reminder(user_id, enabled=False)
            await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
            result.auto_disabled += 1
        except TelegramBadRequest as e:
            err_lower = str(e).lower()
            if any(
                tok in err_lower
                for tok in ("chat not found", "user is deactivated", "bot was blocked")
            ):
                await upsert_user_reminder(user_id, enabled=False)
                await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
                result.auto_disabled += 1
            else:
                logging.warning(f"[reminder] send failed for user_id={user_id}: {e}")
                result.errors += 1
        except TelegramRetryAfter as e:
            retry = min(float(getattr(e, "retry_after", 1.0)), 30.0)
            await asyncio.sleep(retry)
            result.errors += 1
        except Exception as e:
            logging.warning(f"[reminder] unexpected send error for user_id={user_id}: {e}")
            result.errors += 1
        else:
            await mark_reminder_sent(user_id, local_date)
            await _safe_log_event(user_id, "reminder_sent", meta=local_date)
            result.sent += 1
            if send_delay > 0:
                await asyncio.sleep(send_delay)

    return result


async def run_evening_checkin_tick(
    bot: Bot,
    *,
    now_utc: datetime | None = None,
    send_delay: float = 0.05,
) -> RetentionPushResult:
    """Send 1-tap evening reflection check-ins only to opted-in users who drew today."""
    if now_utc is None:
        now = datetime.now(UTC)
    elif now_utc.tzinfo is None:
        now = now_utc.replace(tzinfo=UTC)
    else:
        now = now_utc.astimezone(UTC)

    raw_hour = getattr(bot_config, "EVENING_CHECKIN_HOUR", DEFAULT_EVENING_HOUR)
    try:
        checkin_hour = max(0, min(23, int(raw_hour)))
    except (TypeError, ValueError):
        checkin_hour = DEFAULT_EVENING_HOUR

    result = RetentionPushResult()
    rows = await get_enabled_reminders()
    utc_date = now.date().isoformat()

    for row in rows:
        result.checked += 1
        user_id = int(row["user_id"])
        local_dt = compute_local_datetime(now, int(row["tz_offset_min"]))
        local_date = local_dt.date().isoformat()
        last_checkin_raw = row.get("last_checkin_date")
        last_checkin = str(last_checkin_raw) if last_checkin_raw else None

        if not is_evening_checkin_due(local_dt, last_checkin, checkin_hour=checkin_hour):
            result.skipped += 1
            continue

        lang = str(row.get("language") or "en")
        cached = await get_latest_cached_card_of_day(user_id, local_date, preferred_language=lang)
        if cached is None and utc_date != local_date:
            cached = await get_latest_cached_card_of_day(user_id, utc_date, preferred_language=lang)
        if cached is None:
            result.skipped += 1
            continue

        card_name = cached[0]
        text = t("evening_checkin_push", lang, card=card_name)
        kb = evening_checkin_kb(lang, local_date)

        try:
            await bot.send_message(user_id, text, reply_markup=kb, parse_mode=None)
        except TelegramForbiddenError:
            await upsert_user_reminder(user_id, enabled=False)
            await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
            result.auto_disabled += 1
        except TelegramBadRequest as e:
            err_lower = str(e).lower()
            if any(
                tok in err_lower
                for tok in ("chat not found", "user is deactivated", "bot was blocked")
            ):
                await upsert_user_reminder(user_id, enabled=False)
                await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
                result.auto_disabled += 1
            else:
                logging.warning(f"[checkin] send failed for user_id={user_id}: {e}")
                result.errors += 1
        except TelegramRetryAfter as e:
            raw_retry: object = getattr(e, "retry_after", 1.0)
            retry = min(float(raw_retry) if isinstance(raw_retry, (int, float)) else 1.0, 30.0)
            await asyncio.sleep(retry)
            result.errors += 1
        except Exception as e:
            logging.warning(f"[checkin] unexpected send error for user_id={user_id}: {e}")
            result.errors += 1
        else:
            await mark_evening_checkin_sent(user_id, local_date)
            await _safe_log_event(user_id, "evening_checkin_sent", meta=local_date)
            result.sent += 1
            if send_delay > 0:
                await asyncio.sleep(send_delay)

    return result


async def run_reengagement_tick(
    bot: Bot,
    *,
    now_utc: datetime | None = None,
    send_delay: float = 0.05,
) -> RetentionPushResult:
    """Send a gentle re-engagement nudge to opted-in users inactive for 48h..168h."""
    if now_utc is None:
        now = datetime.now(UTC)
    elif now_utc.tzinfo is None:
        now = now_utc.replace(tzinfo=UTC)
    else:
        now = now_utc.astimezone(UTC)

    now_ts = int(now.timestamp())
    raw_min_h = getattr(bot_config, "REENGAGE_AFTER_HOURS", DEFAULT_REENGAGE_MIN_HOURS)
    try:
        min_hours = max(1, int(raw_min_h))
    except (TypeError, ValueError):
        min_hours = DEFAULT_REENGAGE_MIN_HOURS

    result = RetentionPushResult()
    rows = await get_enabled_reminders()

    for row in rows:
        result.checked += 1
        user_id = int(row["user_id"])
        last_reengage_ts = int(row.get("last_reengage_ts") or 0)
        last_activity_ts = await get_user_last_reading_ts(user_id)

        if not is_reengage_due(
            last_activity_ts,
            now_ts,
            last_reengage_ts=last_reengage_ts,
            min_hours=min_hours,
        ):
            result.skipped += 1
            continue

        lang = str(row.get("language") or "en")
        text = t("reengage_push_text", lang)
        kb = reengage_push_kb(lang)

        try:
            await bot.send_message(user_id, text, reply_markup=kb, parse_mode=None)
        except TelegramForbiddenError:
            await upsert_user_reminder(user_id, enabled=False)
            await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
            result.auto_disabled += 1
        except TelegramBadRequest as e:
            err_lower = str(e).lower()
            if any(
                tok in err_lower
                for tok in ("chat not found", "user is deactivated", "bot was blocked")
            ):
                await upsert_user_reminder(user_id, enabled=False)
                await _safe_log_event(user_id, "reminder_disabled", meta="blocked")
                result.auto_disabled += 1
            else:
                logging.warning(f"[reengage] send failed for user_id={user_id}: {e}")
                result.errors += 1
        except TelegramRetryAfter as e:
            raw_retry: object = getattr(e, "retry_after", 1.0)
            retry = min(float(raw_retry) if isinstance(raw_retry, (int, float)) else 1.0, 30.0)
            await asyncio.sleep(retry)
            result.errors += 1
        except Exception as e:
            logging.warning(f"[reengage] unexpected send error for user_id={user_id}: {e}")
            result.errors += 1
        else:
            await mark_reengage_sent(user_id, now_ts)
            await _safe_log_event(user_id, "reengage_sent", meta=str(now_ts))
            result.sent += 1
            if send_delay > 0:
                await asyncio.sleep(send_delay)

    return result


async def reminder_loop(bot: Bot, *, poll_seconds: int | None = None) -> None:
    """Forever polling loop invoking reminder, evening check-in & re-engagement ticks."""
    cfg_poll = getattr(bot_config, "REMINDER_POLL_SECONDS", 60)
    raw_poll = poll_seconds if poll_seconds is not None else cfg_poll
    try:
        interval = max(10, int(raw_poll))
    except (TypeError, ValueError):
        interval = 60

    while True:
        try:
            await run_reminder_tick(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("[reminder] tick failed")
        try:
            await run_evening_checkin_tick(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("[checkin] tick failed")
        try:
            await run_reengagement_tick(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("[reengage] tick failed")
        await asyncio.sleep(interval)
