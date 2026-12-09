"""Pure retention calculations: daily streaks, reward cadence, timezones, and due windows."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone

DEFAULT_REMINDER_HOUR = 9
DEFAULT_REMINDER_MINUTE = 0
DEFAULT_EVENING_HOUR = 21
DEFAULT_REENGAGE_MIN_HOURS = 48
DEFAULT_REENGAGE_MAX_HOURS = 168
REENGAGE_COOLDOWN_DAYS = 14
DEFAULT_TZ_RU = 180
DEFAULT_TZ_EN = 0
MIN_TZ_OFFSET_MIN = -720
MAX_TZ_OFFSET_MIN = 840
REMINDER_WINDOW_MINUTES = 60

_TIME_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?$")


@dataclass(frozen=True)
class StreakUpdate:
    """Result of applying a daily card draw to a user's streak state."""

    current_streak: int
    longest_streak: int
    total_draw_days: int
    last_draw_date: str
    last_reward_streak: int
    advanced: bool
    reward_granted: bool
    next_reward_in: int


def default_tz_for_lang(lang: str) -> int:
    """Return default timezone offset in minutes (UTC+3 for Russian, UTC for English)."""
    return DEFAULT_TZ_RU if (lang or "").strip().lower().startswith("ru") else DEFAULT_TZ_EN


def clamp_tz_offset(tz_offset_min: int) -> int:
    """Clamp UTC offset minutes to valid [-720, +840] range."""
    return max(MIN_TZ_OFFSET_MIN, min(MAX_TZ_OFFSET_MIN, tz_offset_min))


def format_tz_offset(tz_offset_min: int) -> str:
    """Format UTC offset minutes cleanly (e.g. 'UTC', 'UTC+3', 'UTC-5', 'UTC+5:30')."""
    clamped = clamp_tz_offset(tz_offset_min)
    if clamped == 0:
        return "UTC"
    sign = "+" if clamped > 0 else "-"
    hours, minutes = divmod(abs(clamped), 60)
    if minutes == 0:
        return f"UTC{sign}{hours}"
    return f"UTC{sign}{hours}:{minutes:02d}"


def format_hhmm(hour: int, minute: int) -> str:
    """Format hour and minute as zero-padded HH:MM."""
    return f"{hour:02d}:{minute:02d}"


def parse_reminder_time(raw: str) -> tuple[int, int] | None:
    """Parse reminder time like '9', '09', '9:00', or '21:15'; return None if invalid."""
    text = (raw or "").strip()
    match = _TIME_RE.fullmatch(text)
    if match is None:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2)) if match.group(2) is not None else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def days_until_next_reward(current_streak: int, reward_interval: int = 7) -> int:
    """Return number of consecutive draw days until the next streak reward."""
    safe_interval = max(2, reward_interval)
    safe_streak = max(0, current_streak)
    return safe_interval - (safe_streak % safe_interval)


def compute_streak_transition(
    *,
    prev_current: int,
    prev_longest: int,
    prev_last_date: str | None,
    prev_total_days: int,
    prev_last_reward: int,
    draw_date: str,
    reward_interval: int = 7,
) -> StreakUpdate:
    """Compute the next streak state after a Card of the Day draw on draw_date (ISO YYYY-MM-DD)."""
    today = date.fromisoformat(draw_date)
    safe_interval = max(2, reward_interval)
    safe_prev_current = max(0, prev_current)
    safe_prev_longest = max(0, prev_longest)
    safe_prev_total = max(0, prev_total_days)
    safe_prev_reward = max(0, prev_last_reward)

    prev_d: date | None = None
    if prev_last_date:
        try:
            prev_d = date.fromisoformat(prev_last_date)
        except ValueError:
            prev_d = None

    if prev_d is not None and prev_d >= today:
        return StreakUpdate(
            current_streak=safe_prev_current,
            longest_streak=safe_prev_longest,
            total_draw_days=safe_prev_total,
            last_draw_date=prev_last_date or draw_date,
            last_reward_streak=safe_prev_reward,
            advanced=False,
            reward_granted=False,
            next_reward_in=days_until_next_reward(safe_prev_current, safe_interval),
        )

    if prev_d is not None and (today - prev_d).days == 1:
        new_current = safe_prev_current + 1
        base_last_reward = safe_prev_reward
    else:
        new_current = 1
        base_last_reward = 0

    new_total = safe_prev_total + 1
    new_longest = max(safe_prev_longest, new_current)
    reward_granted = (new_current % safe_interval == 0) and (new_current > base_last_reward)
    new_last_reward = new_current if reward_granted else base_last_reward

    return StreakUpdate(
        current_streak=new_current,
        longest_streak=new_longest,
        total_draw_days=new_total,
        last_draw_date=today.isoformat(),
        last_reward_streak=new_last_reward,
        advanced=True,
        reward_granted=reward_granted,
        next_reward_in=days_until_next_reward(new_current, safe_interval),
    )


def effective_current_streak(
    current_streak: int,
    last_draw_date: str | None,
    reference_date: str,
) -> int:
    """Return active streak relative to reference_date (0 if missed >= 2 days or never drawn)."""
    if current_streak <= 0 or not last_draw_date:
        return 0
    try:
        ref = date.fromisoformat(reference_date)
        last = date.fromisoformat(last_draw_date)
    except ValueError:
        return 0
    if (ref - last).days <= 1:
        return current_streak
    return 0


def compute_local_datetime(now_utc: datetime, tz_offset_min: int) -> datetime:
    """Convert now_utc to user's fixed-offset local datetime."""
    aware_utc = now_utc.replace(tzinfo=UTC) if now_utc.tzinfo is None else now_utc.astimezone(UTC)
    tz = timezone(timedelta(minutes=clamp_tz_offset(tz_offset_min)))
    return aware_utc.astimezone(tz)


def is_reminder_due(
    hour_local: int,
    minute_local: int,
    local_dt: datetime,
    last_sent_date: str | None,
    window_minutes: int = REMINDER_WINDOW_MINUTES,
) -> bool:
    """Return True if local_dt falls within [sched, sched + window_minutes) and not sent today."""
    local_date = local_dt.date().isoformat()
    if last_sent_date == local_date:
        return False
    now_min = local_dt.hour * 60 + local_dt.minute
    sched_min = hour_local * 60 + minute_local
    return 0 <= (now_min - sched_min) < window_minutes


def is_evening_checkin_due(
    local_dt: datetime,
    last_checkin_date: str | None,
    checkin_hour: int = DEFAULT_EVENING_HOUR,
    window_minutes: int = REMINDER_WINDOW_MINUTES,
) -> bool:
    """Return True if local_dt falls in the evening check-in window and none sent today."""
    clamped_hour = max(0, min(23, int(checkin_hour)))
    return is_reminder_due(
        clamped_hour,
        0,
        local_dt,
        last_checkin_date,
        window_minutes=window_minutes,
    )


def is_reengage_due(
    last_activity_ts: int,
    now_ts: int,
    *,
    last_reengage_ts: int = 0,
    min_hours: int = DEFAULT_REENGAGE_MIN_HOURS,
    max_hours: int = DEFAULT_REENGAGE_MAX_HOURS,
    cooldown_days: int = REENGAGE_COOLDOWN_DAYS,
) -> bool:
    """Return True if user has been inactive for [min_hours, max_hours] and cooldown elapsed."""
    if last_activity_ts <= 0 or now_ts <= last_activity_ts:
        return False
    elapsed = now_ts - last_activity_ts
    min_sec = max(1, int(min_hours)) * 3600
    max_sec = max(min_sec, int(max_hours) * 3600)
    if not (min_sec <= elapsed <= max_sec):
        return False
    cooldown_sec = max(1, int(cooldown_days)) * 86400
    return last_reengage_ts <= 0 or (now_ts - last_reengage_ts) >= cooldown_sec
