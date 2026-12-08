"""Tests for Point 9: daily opt-in Card of the Day reminders, streaks, and Day-7 bonus."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import CommandObject
from aiogram.methods import SendMessage

import bot.config as bot_config
import bot.handlers.admin as admin_mod
import bot.main as bot_main
from bot.database import (
    add_user,
    get_enabled_reminders,
    get_retention_stats,
    get_user,
    get_user_reminder,
    get_user_streak,
    record_daily_draw_streak,
    save_card_of_day_cache,
    upsert_user_reminder,
)
from bot.handlers.admin import admin_stats
from bot.handlers.reminder import cmd_reminder, handle_reminder_callback
from bot.handlers.tarot import draw
from bot.i18n import _TEXTS
from bot.keyboards import paywall_kb, reminder_settings_kb
from bot.services.reminder_scheduler import run_reminder_tick
from bot.services.retention import (
    compute_local_datetime,
    compute_streak_transition,
    days_until_next_reward,
    effective_current_streak,
    format_tz_offset,
    is_reminder_due,
    parse_reminder_time,
)


def _make_card_trace(
    card_name: str = "The Sun", interpretation: str = "Ясный ориентир."
) -> MagicMock:
    draw_step = MagicMock()
    draw_step.step_id = "draw_card"
    draw_step.id = "draw_card"
    draw_step.output = {"card_name": card_name, "card_file": "the_sun.jpg"}

    llm_step = MagicMock()
    llm_step.step_id = "llm_interpret"
    llm_step.id = "llm_interpret"
    llm_step.output = interpretation

    trace = MagicMock()
    trace.trace_id = "tid-p9-card"
    trace.status = "SUCCESS"
    trace.steps = [draw_step, llm_step]
    return trace


def _extract_delivered_card_payload(msg_mock: MagicMock) -> tuple[str, Any]:
    if msg_mock.answer.await_count:
        args = msg_mock.answer.call_args.args
        kwargs = msg_mock.answer.call_args.kwargs
        return str(args[0]), kwargs["reply_markup"]
    kwargs = msg_mock.answer_photo.call_args.kwargs
    return str(kwargs["caption"]), kwargs["reply_markup"]


def test_retention_pure_calculations() -> None:
    # Consecutive days up to Day 7 reward, same-day idempotency, gap reset, and backdate guard
    cur, longest, total, last_reward = 0, 0, 0, 0
    last_date: str | None = None
    for day_offset in range(1, 8):
        d = (date(2026, 12, 1) + timedelta(days=day_offset - 1)).isoformat()
        upd = compute_streak_transition(
            prev_current=cur,
            prev_longest=longest,
            prev_last_date=last_date,
            prev_total_days=total,
            prev_last_reward=last_reward,
            draw_date=d,
            reward_interval=7,
        )
        assert upd.advanced is True
        assert upd.current_streak == day_offset
        assert upd.reward_granted is (day_offset == 7)
        cur, longest, total, last_date, last_reward = (
            upd.current_streak,
            upd.longest_streak,
            upd.total_draw_days,
            upd.last_draw_date,
            upd.last_reward_streak,
        )

    assert cur == 7 and longest == 7 and total == 7
    assert days_until_next_reward(7, 7) == 7

    # Same-day & backdated draws are no-ops
    same_day = compute_streak_transition(
        prev_current=cur,
        prev_longest=longest,
        prev_last_date=last_date,
        prev_total_days=total,
        prev_last_reward=last_reward,
        draw_date="2026-12-07",
        reward_interval=7,
    )
    assert same_day.advanced is False and same_day.reward_granted is False

    backdated = compute_streak_transition(
        prev_current=cur,
        prev_longest=longest,
        prev_last_date=last_date,
        prev_total_days=total,
        prev_last_reward=last_reward,
        draw_date="2026-12-05",
        reward_interval=7,
    )
    assert backdated.advanced is False

    # Missing >= 2 days breaks streak while preserving longest_streak
    broken = compute_streak_transition(
        prev_current=cur,
        prev_longest=longest,
        prev_last_date=last_date,
        prev_total_days=total,
        prev_last_reward=last_reward,
        draw_date="2026-12-09",
        reward_interval=7,
    )
    assert broken.advanced is True
    assert broken.current_streak == 1
    assert broken.longest_streak == 7
    assert broken.total_draw_days == 8
    assert broken.last_reward_streak == 0

    assert effective_current_streak(5, "2026-12-07", "2026-12-07") == 5
    assert effective_current_streak(5, "2026-12-07", "2026-12-08") == 5
    assert effective_current_streak(5, "2026-12-07", "2026-12-09") == 0

    # Reminder time & timezone helpers
    assert parse_reminder_time("9") == (9, 0)
    assert parse_reminder_time("08:30") == (8, 30)
    assert parse_reminder_time("23:59") == (23, 59)
    for bad in ("", "24:00", "09:60", "09:5", "abc", "-1:00"):
        assert parse_reminder_time(bad) is None

    assert format_tz_offset(0) == "UTC"
    assert format_tz_offset(180) == "UTC+3"
    assert format_tz_offset(-300) == "UTC-5"
    assert format_tz_offset(330) == "UTC+5:30"

    now_utc = datetime(2026, 12, 8, 6, 15, tzinfo=UTC)
    msk_dt = compute_local_datetime(now_utc, 180)  # 09:15 local
    assert is_reminder_due(9, 0, msk_dt, None) is True
    assert is_reminder_due(9, 0, msk_dt, "2026-12-08") is False
    assert is_reminder_due(8, 0, msk_dt, None) is False  # > 60m past
    assert is_reminder_due(10, 0, msk_dt, None) is False  # not yet due


@pytest.mark.asyncio
async def test_sqlite_streaks_rewards_and_retention_stats(isolated_db: str) -> None:
    await add_user(901, "streak_user", language="ru")

    for i in range(1, 7):
        res = await record_daily_draw_streak(901, f"2026-12-{i:02d}")
        assert res["current_streak"] == i
        assert res["reward_granted"] is False
    row_before = await get_user(901)
    assert row_before is not None and row_before[3] == 1

    day7 = await record_daily_draw_streak(901, "2026-12-07")
    assert day7["current_streak"] == 7
    assert day7["reward_granted"] is True
    row_day7 = await get_user(901)
    assert row_day7 is not None and row_day7[3] == 2

    # Same-day repeat never double-credits
    repeat7 = await record_daily_draw_streak(901, "2026-12-07")
    assert repeat7["advanced"] is False and repeat7["reward_granted"] is False
    row_rep = await get_user(901)
    assert row_rep is not None and row_rep[3] == 2

    # Day 14 grants a second +1 free spread
    for i in range(8, 15):
        res = await record_daily_draw_streak(901, f"2026-12-{i:02d}")
    assert res["current_streak"] == 14
    assert res["reward_granted"] is True
    row_day14 = await get_user(901)
    assert row_day14 is not None and row_day14[3] == 3

    streak_row = await get_user_streak(901)
    assert streak_row["longest_streak"] == 14
    assert streak_row["total_draw_days"] == 14

    await upsert_user_reminder(901, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)
    rem = await get_user_reminder(901)
    assert rem is not None and rem["enabled"] is True and rem["language"] == "ru"
    enabled = await get_enabled_reminders()
    assert len(enabled) == 1 and enabled[0]["user_id"] == 901

    stats = await get_retention_stats(reference_date="2026-12-14")
    assert stats == {"active_reminders": 1, "active_streaks": 1, "max_streak": 14}


@pytest.mark.asyncio
async def test_card_of_day_streak_reward_and_optin_cta(isolated_db: str) -> None:
    await add_user(902, "day7_drawer", language="ru")
    today = datetime.now().date()
    for offset in range(6, 0, -1):
        d = (today - timedelta(days=offset)).isoformat()
        await record_daily_draw_streak(902, d)

    trace = _make_card_trace("The Sun", "Сильная ясность.")
    mock_run = AsyncMock(return_value=trace)

    def _make_cb(uid: int) -> MagicMock:
        cb = MagicMock()
        cb.from_user = MagicMock(id=uid, language_code="ru")
        cb.message = MagicMock()
        cb.message.answer = AsyncMock()
        cb.message.answer_photo = AsyncMock()
        cb.message.bot = None
        cb.answer = AsyncMock()
        return cb

    with (
        patch("bot.handlers.tarot.run_card_of_day", new=mock_run),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-p9-streak"),
    ):
        cb1 = _make_cb(902)
        await draw(cb1)

        text1, kb1 = _extract_delivered_card_payload(cb1.message)
        assert "7" in text1
        assert "2" in kb1.inline_keyboard[0][0].text  # Day-7 +1 free reading reflected immediately!
        cbs1 = [btn.callback_data for row in kb1.inline_keyboard for btn in row]
        assert "rem:menu" in cbs1  # unsubscribed -> shows opt-in CTA

        user_after_7 = await get_user(902)
        assert user_after_7 is not None and user_after_7[3] == 2

        # Repeated draw today hits cache without double-crediting
        cb2 = _make_cb(902)
        await draw(cb2)
        assert mock_run.await_count == 1
        user_after_rep = await get_user(902)
        assert user_after_rep is not None and user_after_rep[3] == 2

        # Enabling reminders hides the rem:menu CTA button on Card of the Day
        await upsert_user_reminder(
            902, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180
        )
        cb3 = _make_cb(902)
        await draw(cb3)
        _, kb3 = _extract_delivered_card_payload(cb3.message)
        cbs3 = [btn.callback_data for row in kb3.inline_keyboard for btn in row]
        assert "rem:menu" not in cbs3

    # Default paywall_kb stays backward-compatible unless show_reminder_cta=True
    assert len(paywall_kb("ru", free_spreads=0).inline_keyboard) == 2
    assert len(reminder_settings_kb("ru", enabled=True).inline_keyboard) == 3


@pytest.mark.asyncio
async def test_reminder_command_and_callbacks(isolated_db: str) -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    assert "reminder" in [c.command for c in bot_main._USER_COMMANDS_RU]
    assert "reminder" in [c.command for c in bot_main._USER_COMMANDS_EN]

    await add_user(903, "optin_user", language="ru")

    msg_open = MagicMock()
    msg_open.from_user = MagicMock(id=903, username="optin_user", language_code="ru")
    msg_open.text = "/reminder"
    msg_open.answer = AsyncMock()
    await cmd_reminder(msg_open, CommandObject(prefix="/", command="reminder", args=None))
    assert "Выключено" in msg_open.answer.call_args.args[0]
    assert "09:00" in msg_open.answer.call_args.args[0]

    def _make_rem_cb(data: str) -> MagicMock:
        cb = MagicMock()
        cb.from_user = MagicMock(id=903, username="optin_user", language_code="ru")
        cb.data = data
        cb.answer = AsyncMock()
        cb.message = MagicMock()
        cb.message.answer = AsyncMock()
        cb.message.edit_text = AsyncMock()
        return cb

    cb_menu = _make_rem_cb("rem:menu")
    await handle_reminder_callback(cb_menu)
    cb_menu.message.answer.assert_awaited_once()

    await handle_reminder_callback(_make_rem_cb("rem:on"))
    rem = await get_user_reminder(903)
    assert rem is not None and rem["enabled"] is True

    await handle_reminder_callback(_make_rem_cb("rem:time:20"))
    rem = await get_user_reminder(903)
    assert rem is not None and rem["hour_local"] == 20 and rem["minute_local"] == 0

    await handle_reminder_callback(_make_rem_cb("rem:tz:0"))
    rem = await get_user_reminder(903)
    assert rem is not None and rem["tz_offset_min"] == 0 and rem["enabled"] is True

    await handle_reminder_callback(_make_rem_cb("rem:off"))
    rem = await get_user_reminder(903)
    assert rem is not None and rem["enabled"] is False

    # Text command overrides: HH:MM enables, off disables, bad input preserves existing time
    msg_time = MagicMock()
    msg_time.from_user = MagicMock(id=903, username="optin_user", language_code="ru")
    msg_time.text = "/reminder 08:30"
    msg_time.answer = AsyncMock()
    await cmd_reminder(msg_time, CommandObject(prefix="/", command="reminder", args="08:30"))
    rem = await get_user_reminder(903)
    assert rem is not None and rem["enabled"] is True
    assert rem["hour_local"] == 8 and rem["minute_local"] == 30

    msg_bad = MagicMock()
    msg_bad.from_user = MagicMock(id=903, username="optin_user", language_code="ru")
    msg_bad.text = "/reminder 99:99"
    msg_bad.answer = AsyncMock()
    await cmd_reminder(msg_bad, CommandObject(prefix="/", command="reminder", args="99:99"))
    assert "08:30" in msg_bad.answer.call_args.args[0]
    rem = await get_user_reminder(903)
    assert rem is not None and rem["hour_local"] == 8 and rem["minute_local"] == 30


@pytest.mark.asyncio
async def test_reminder_scheduler_tick_idempotent_smart_skip_and_auto_disable(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_mod, "DB_PATH", isolated_db)
    monkeypatch.setattr(bot_config, "STREAK_REWARD_DAYS", 7)

    # 910: due at 09:15 local (UTC+3), active streak 3 yesterday -> receives push with streak + buttons
    await add_user(910, "due_user", language="ru")
    await record_daily_draw_streak(910, "2026-12-05")
    await record_daily_draw_streak(910, "2026-12-06")
    await record_daily_draw_streak(910, "2026-12-07")
    await upsert_user_reminder(910, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)

    # 911: due at 09:15 local (UTC+3), but already drew Card of the Day today -> smart skip
    await add_user(911, "drawn_user", language="ru")
    await upsert_user_reminder(911, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)
    await save_card_of_day_cache(911, "2026-12-08", "ru", "The Star", "Ясный путь.", "the_star.jpg")

    # 912: UTC (offset 0) at 06:15 local when scheduled for 09:00 -> not due yet
    await add_user(912, "later_user", language="en")
    await upsert_user_reminder(912, enabled=True, hour_local=9, minute_local=0, tz_offset_min=0)

    # 913: due at 09:15 local, but bot blocked -> auto-disabled cleanly
    await add_user(913, "blocked_user", language="ru")
    await upsert_user_reminder(913, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)

    sent_calls: list[tuple[int, str, Any]] = []

    async def fake_send_message(
        chat_id: int,
        text: str,
        **kwargs: Any,
    ) -> None:
        if chat_id == 913:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=913, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        sent_calls.append((chat_id, text, kwargs.get("reply_markup")))

    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=fake_send_message)

    tick_time = datetime(2026, 12, 8, 6, 15, tzinfo=UTC)  # 09:15 MSK, 06:15 UTC
    res1 = await run_reminder_tick(bot, now_utc=tick_time, send_delay=0.0)
    assert res1.checked == 4
    assert res1.sent == 1
    assert res1.skipped_already_drawn == 1
    assert res1.skipped_not_due == 1
    assert res1.auto_disabled == 1
    assert res1.errors == 0

    assert len(sent_calls) == 1
    uid, msg_text, kb = sent_calls[0]
    assert uid == 910
    assert "3" in msg_text
    cbs = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "draw" in cbs and "rem:menu" in cbs

    rem_913 = await get_user_reminder(913)
    assert rem_913 is not None and rem_913["enabled"] is False

    # Same-day second tick is strictly idempotent for 910 & 911
    res2 = await run_reminder_tick(bot, now_utc=tick_time, send_delay=0.0)
    assert res2.sent == 0
    assert res2.checked == 3

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT user_id, event_name, meta FROM analytics_events WHERE user_id IN (910, 913)"
        )
        ev_rows = {(int(r[0]), str(r[1]), str(r[2])) for r in await cur.fetchall()}
    assert (910, "reminder_sent", "2026-12-08") in ev_rows
    assert (913, "reminder_disabled", "blocked") in ev_rows

    # Admin /stats surfaces active opt-in reminders & streaks
    msg_stats = MagicMock()
    msg_stats.answer = AsyncMock()
    msg_stats.answer_photo = AsyncMock()
    await admin_stats(msg_stats)
    caption = (
        msg_stats.answer_photo.call_args.kwargs["caption"]
        if msg_stats.answer_photo.await_count
        else msg_stats.answer.call_args.args[0]
    )
    assert "Напоминания (opt-in):" in caption
