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
    has_drawn_card_on_dates,
    log_analytics_event,
    mark_reminder_sent,
    upsert_user_reminder,
)
from bot.i18n import t
from bot.keyboards import reminder_push_kb
from bot.services.retention import (
    compute_local_datetime,
    days_until_next_reward,
    effective_current_streak,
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


async def reminder_loop(bot: Bot, *, poll_seconds: int | None = None) -> None:
    """Forever polling loop invoking run_reminder_tick once every poll_seconds."""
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
        await asyncio.sleep(interval)
