"""Tests for Sprint 12: Production Hardening (rate limit, WAL /getdb, /getlogs, /broadcast)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import CommandObject
from aiogram.methods import SendMessage
from aiogram.types import BufferedInputFile, FSInputFile

import bot.config as bot_config
import bot.handlers.admin as admin_mod
from bot.database import (
    add_user,
    get_broadcast_recipients,
    get_user,
    get_user_reminder,
    record_payment_if_new,
    save_reading,
    upsert_user_reminder,
)
from bot.handlers.admin import (
    admin_broadcast,
    admin_getdb,
    admin_getlogs,
    handle_admin_broadcast_callback,
)
from bot.handlers.tarot import draw, full_reading
from bot.i18n import _TEXTS
from bot.services.broadcast import broadcast_manager, parse_broadcast_command
from bot.services.ops import read_log_tail_bytes, resolve_log_path, setup_logging
from bot.services.rate_limit import UserRequestGuard, llm_guard


@pytest.fixture(autouse=True)
def _reset_hardening_state() -> Iterator[None]:
    llm_guard.reset()
    broadcast_manager.reset()
    yield
    llm_guard.reset()
    broadcast_manager.reset()


def _make_card_trace(card_name: str = "The Sun", interp: str = "Bright day ahead.") -> Any:
    s_draw = MagicMock()
    s_draw.step_id = "draw_card"
    s_draw.id = "draw_card"
    s_draw.output = {"card_name": card_name, "card_file": None}

    s_interp = MagicMock()
    s_interp.step_id = "llm_interpret"
    s_interp.id = "llm_interpret"
    s_interp.output = interp

    trace = MagicMock()
    trace.trace_id = "trace-hardening-cotd"
    trace.status = "SUCCESS"
    trace.steps = [s_draw, s_interp]
    return trace


def _make_spread_trace(
    cards_text: str = "Past: The Fool\nPresent: The Sun\nFuture: The Star",
    interp: str = "Clear path forward.",
) -> Any:
    s_draw = MagicMock()
    s_draw.step_id = "draw_spread"
    s_draw.id = "draw_spread"
    s_draw.output = {"cards_text": cards_text, "card_files": []}

    s_interp = MagicMock()
    s_interp.step_id = "llm_interpret"
    s_interp.id = "llm_interpret"
    s_interp.output = interp

    trace = MagicMock()
    trace.trace_id = "trace-hardening-full"
    trace.status = "SUCCESS"
    trace.steps = [s_draw, s_interp]
    return trace


def _make_user_cb(user_id: int, data: str = "draw", *, lang: str = "ru") -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(id=user_id, username=f"user_{user_id}", language_code=lang)
    cb.data = data
    cb.bot = MagicMock()
    cb.bot.send_invoice = AsyncMock()
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    cb.message.answer_media_group = AsyncMock()
    cb.answer = AsyncMock()
    return cb


def _make_admin_msg(admin_id: int = 1, text: str = "") -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(id=admin_id, username="admin", language_code="ru")
    msg.chat = MagicMock(id=admin_id)
    msg.text = text
    msg.bot = MagicMock()
    msg.bot.send_message = AsyncMock()
    msg.answer = AsyncMock()
    msg.answer_document = AsyncMock()
    return msg


def _make_admin_cb(admin_id: int, data: str, bot: MagicMock) -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(id=admin_id, username="admin", language_code="ru")
    cb.data = data
    cb.bot = bot
    cb.message = MagicMock()
    cb.message.edit_text = AsyncMock()
    cb.message.answer = AsyncMock()
    cb.answer = AsyncMock()
    return cb


def test_user_request_guard_lock_and_sliding_window() -> None:
    now = 100.0
    guard = UserRequestGuard(max_requests=2, window_seconds=10, clock=lambda: now)

    assert guard.try_acquire_lock(42) is True
    assert guard.is_in_flight(42) is True
    assert guard.try_acquire_lock(42) is False
    assert guard.try_acquire_lock(99) is True
    guard.release_lock(42)
    guard.release_lock(99)
    assert guard.is_in_flight(42) is False

    d1 = guard.consume_rate_limit(42)
    assert d1.allowed is True
    now = 103.0
    d2 = guard.consume_rate_limit(42)
    assert d2.allowed is True

    d3 = guard.consume_rate_limit(42)
    assert d3.allowed is False
    assert d3.reason == "rate_limited"
    assert d3.retry_after_seconds == 7

    # Independent user is unaffected
    assert guard.consume_rate_limit(99).allowed is True

    # Oldest slot (100.0) expires once clock advances past 110.0
    now = 110.5
    d4 = guard.consume_rate_limit(42)
    assert d4.allowed is True


@pytest.mark.asyncio
async def test_tarot_per_user_lock_and_rate_limit(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    await add_user(5001, "lock_draw", language="ru")
    entered = asyncio.Event()
    proceed = asyncio.Event()
    cotd_trace = _make_card_trace()

    async def slow_cotd(**kwargs: Any) -> Any:
        entered.set()
        await proceed.wait()
        return cotd_trace

    with (
        patch("bot.handlers.tarot.run_card_of_day", side_effect=slow_cotd) as mock_cotd,
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-cotd"),
    ):
        cb1 = _make_user_cb(5001, "draw", lang="ru")
        cb2 = _make_user_cb(5001, "draw", lang="ru")

        t1 = asyncio.create_task(draw(cb1))
        await entered.wait()
        await draw(cb2)
        proceed.set()
        await t1

        assert mock_cotd.await_count == 1
        assert "уже готовится" in cb2.message.answer.call_args.args[0]
        assert llm_guard.is_in_flight(5001) is False

        # Subsequent cached calls never burn rate-limit tokens even with max=1
        monkeypatch.setattr(bot_config, "LLM_RATE_LIMIT_MAX", 1)
        cb_cached = _make_user_cb(5001, "draw", lang="ru")
        await draw(cb_cached)
        assert mock_cotd.await_count == 1
        assert "The Sun" in cb_cached.message.answer.call_args.args[0]

    # Full reading concurrent double-click must only consume 1 free spread (1 -> 0)
    await add_user(5002, "lock_full", language="ru")
    full_entered = asyncio.Event()
    full_proceed = asyncio.Event()
    spread_trace = _make_spread_trace()

    async def slow_full(**kwargs: Any) -> Any:
        full_entered.set()
        await full_proceed.wait()
        return spread_trace

    monkeypatch.setattr(bot_config, "LLM_RATE_LIMIT_MAX", 5)
    with (
        patch("bot.handlers.tarot.run_full_reading", side_effect=slow_full) as mock_full,
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-full"),
    ):
        f1 = _make_user_cb(5002, "buy", lang="ru")
        f2 = _make_user_cb(5002, "buy", lang="ru")

        task_full = asyncio.create_task(full_reading(f1))
        await full_entered.wait()
        await full_reading(f2)
        full_proceed.set()
        await task_full

        assert mock_full.await_count == 1
        assert "уже готовится" in f2.message.answer.call_args.args[0]

    u5002 = await get_user(5002)
    assert u5002 is not None and int(u5002[3]) == 0

    # Rate-limit blocks 3rd uncached full_reading when LLM_RATE_LIMIT_MAX=2
    await add_user(5003, "rl_user", language="en")
    monkeypatch.setattr(bot_config, "LLM_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(bot_config, "LLM_RATE_LIMIT_WINDOW_SECONDS", 60)

    with (
        patch(
            "bot.handlers.tarot.run_full_reading", new=AsyncMock(side_effect=RuntimeError("fail"))
        ) as mock_err,
    ):
        # Lock must still release after exception, while rate-limit records attempts
        await full_reading(_make_user_cb(5003, "buy", lang="en"))
        assert llm_guard.is_in_flight(5003) is False
        await full_reading(_make_user_cb(5003, "buy", lang="en"))
        assert mock_err.await_count == 2

        cb_limited = _make_user_cb(5003, "buy", lang="en")
        await full_reading(cb_limited)
        assert mock_err.await_count == 2
        assert "Too many reading requests" in cb_limited.message.answer.call_args.args[0]


@pytest.mark.asyncio
async def test_wal_safe_getdb_snapshot_and_cleanup(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_mod, "DB_PATH", isolated_db)

    # Hold an open WAL writer with an uncommitted checkpoint so raw file would miss the WAL row
    async with aiosqlite.connect(isolated_db) as wal_conn:
        await wal_conn.execute("PRAGMA journal_mode=WAL")
        await wal_conn.execute("PRAGMA wal_autocheckpoint=0")
        await wal_conn.execute(
            "INSERT INTO users(user_id, username, source, language, created_at) "
            "VALUES(7777, 'wal_live', 'organic', 'ru', 1)"
        )
        await wal_conn.commit()

        snapshot_paths: list[Path] = []
        snapshot_rows: list[Any] = []
        integrity_results: list[str] = []

        async def inspect_doc(doc: FSInputFile, **kwargs: Any) -> None:
            snap_path = Path(doc.path)
            snapshot_paths.append(snap_path)
            assert snap_path.exists()
            with sqlite3.connect(str(snap_path)) as snap_db:
                ic = snap_db.execute("PRAGMA integrity_check").fetchone()
                integrity_results.append(str(ic[0]) if ic else "")
                row = snap_db.execute("SELECT username FROM users WHERE user_id = 7777").fetchone()
                snapshot_rows.append(row)

        msg = _make_admin_msg(1, "/getdb")
        msg.answer_document = AsyncMock(side_effect=inspect_doc)
        await admin_getdb(msg)

    assert integrity_results == ["ok"]
    assert snapshot_rows == [("wal_live",)]
    assert len(snapshot_paths) == 1
    assert not snapshot_paths[0].exists()
    assert not snapshot_paths[0].parent.exists()


@pytest.mark.asyncio
async def test_rotating_logging_and_getlogs_tail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_path = tmp_path / "logs" / "bot.log"
    test_logger = logging.getLogger("tarot.hardening.test")
    test_logger.propagate = False
    test_logger.handlers.clear()

    try:
        resolved1 = setup_logging(log_path, max_bytes=1200, backup_count=2, logger=test_logger)
        resolved2 = setup_logging(log_path, max_bytes=1200, backup_count=2, logger=test_logger)
        assert resolved1 == resolved2 == log_path.resolve()
        rotating_handlers = [h for h in test_logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(rotating_handlers) == 1

        for idx in range(40):
            test_logger.info("hardening-line-%03d %s", idx, "x" * 40)

        rotated_backup = Path(f"{log_path}.1")
        assert log_path.exists() and rotated_backup.exists()

        # Overwrite with 520 numbered lines to verify exact 500-line tail extraction via /getlogs
        monkeypatch.setattr(bot_config, "LOG_FILE", str(log_path))
        assert resolve_log_path() == log_path

        log_path.write_text("\n".join(f"log-entry-{i}" for i in range(520)), encoding="utf-8")
        tail_bytes, count = read_log_tail_bytes(log_path, max_lines=500, logger=test_logger)
        assert count == 500
        assert tail_bytes.splitlines()[0] == b"log-entry-20"
        assert tail_bytes.splitlines()[-1] == b"log-entry-519"

        msg = _make_admin_msg(1, "/getlogs")
        await admin_getlogs(msg)
        doc = msg.answer_document.call_args.args[0]
        assert isinstance(doc, BufferedInputFile)
        sent_lines = doc.data.splitlines()
        assert len(sent_lines) == 500
        assert sent_lines[0] == b"log-entry-20"
        assert sent_lines[-1] == b"log-entry-519"

        # Empty log file should return a clear status message instead of failing
        log_path.write_bytes(b"")
        msg_empty = _make_admin_msg(1, "/getlogs")
        await admin_getlogs(msg_empty)
        msg_empty.answer_document.assert_not_awaited()
        assert "пуст" in msg_empty.answer.call_args.args[0]
    finally:
        for h in list(test_logger.handlers):
            h.close()
        test_logger.handlers.clear()


@pytest.mark.asyncio
async def test_segmented_broadcast_lifecycle_retry_after_and_blocked_cleanup(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert parse_broadcast_command(None) is None
    assert parse_broadcast_command("   ") is None
    assert parse_broadcast_command("ru") is None
    assert parse_broadcast_command("unpaid   ") is None
    assert parse_broadcast_command("Привет всем!") == ("all", "Привет всем!")
    assert parse_broadcast_command("RU   Привет\nстрока 2") == ("ru", "Привет\nстрока 2")
    assert parse_broadcast_command("en Hello") == ("en", "Hello")
    assert parse_broadcast_command("unpaid Claim now") == ("unpaid", "Claim now")
    assert parse_broadcast_command("reminders Morning") == ("reminders", "Morning")

    # Seed users covering all 5 segments:
    # 6001: ru, paid via reading (with enabled reminder)
    # 6002: ru, unpaid (with enabled reminder)
    # 6003: en, unpaid (no reminder)
    # 6004: en, paid via payment ledger (with enabled reminder)
    await add_user(6001, "ru_paid", language="ru")
    await add_user(6002, "ru_unpaid", language="ru")
    await add_user(6003, "en_unpaid", language="en")
    await add_user(6004, "en_paid", language="en")

    await save_reading(6001, "yes_no", "The Sun", "Yes", paid=1)
    await record_payment_if_new("chg_paid_6004", 6004, 69, status="completed")
    await upsert_user_reminder(6001, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)
    await upsert_user_reminder(6002, enabled=True, hour_local=9, minute_local=0, tz_offset_min=180)
    await upsert_user_reminder(6004, enabled=True, hour_local=9, minute_local=0, tz_offset_min=0)

    assert await get_broadcast_recipients("all") == [6001, 6002, 6003, 6004]
    assert await get_broadcast_recipients("ru") == [6001, 6002]
    assert await get_broadcast_recipients("en") == [6003, 6004]
    assert await get_broadcast_recipients("unpaid") == [6002, 6003]
    assert await get_broadcast_recipients("reminders") == [6001, 6002, 6004]

    # Draft + cancel sends 0 messages
    admin_msg_cancel = _make_admin_msg(1, "/broadcast unpaid тест отмены")
    await admin_broadcast(
        admin_msg_cancel, CommandObject(prefix="/", command="broadcast", args="unpaid тест отмены")
    )
    cancel_kb = admin_msg_cancel.answer.call_args.kwargs["reply_markup"]
    cancel_data = cancel_kb.inline_keyboard[0][1].callback_data
    cb_cancel = _make_admin_cb(1, cancel_data, admin_msg_cancel.bot)
    await handle_admin_broadcast_callback(cb_cancel)
    admin_msg_cancel.bot.send_message.assert_not_awaited()
    assert "отменена" in cb_cancel.message.edit_text.call_args.args[0]

    # Draft + confirm for `reminders` segment (recipients: 6001, 6002, 6004):
    # - 6001: TelegramRetryAfter(retry_after=2) -> sleeps & retries -> sent
    # - 6002: TelegramForbiddenError -> blocked + auto-disables reminder
    # - 6004: TelegramBadRequest("can't parse entities") -> retries with parse_mode=None -> sent
    sleep_mock = AsyncMock()
    monkeypatch.setattr("bot.services.broadcast.asyncio.sleep", sleep_mock)

    seen_attempts: dict[int, int] = {}

    async def fake_send_message(chat_id: int, text: str, **kwargs: Any) -> None:
        attempt = seen_attempts.get(chat_id, 0) + 1
        seen_attempts[chat_id] = attempt
        if chat_id == 6001 and attempt == 1:
            raise TelegramRetryAfter(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Too Many Requests: retry after 2",
                retry_after=2,
            )
        if chat_id == 6002:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        if chat_id == 6004 and "parse_mode" not in kwargs:
            raise TelegramBadRequest(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Bad Request: can't parse entities",
            )

    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=fake_send_message)

    admin_msg_go = _make_admin_msg(1, "/broadcast reminders _test_msg_")
    admin_msg_go.bot = bot
    await admin_broadcast(
        admin_msg_go, CommandObject(prefix="/", command="broadcast", args="reminders _test_msg_")
    )
    confirm_kb = admin_msg_go.answer.call_args.kwargs["reply_markup"]
    confirm_data = confirm_kb.inline_keyboard[0][0].callback_data

    cb_confirm = _make_admin_cb(1, confirm_data, bot)
    await handle_admin_broadcast_callback(cb_confirm)
    assert "запущена" in cb_confirm.message.edit_text.call_args.args[0]

    task = broadcast_manager._active_task
    assert task is not None
    result = await task

    assert result.segment == "reminders"
    assert result.total == 3
    assert result.sent == 2
    assert result.blocked == 1
    assert result.failed == 0
    assert result.retries == 1

    # Verify RetryAfter sleep(2.0) was invoked
    sleep_delays = [float(call.args[0]) for call in sleep_mock.await_args_list]
    assert 2.0 in sleep_delays

    # Verify blocked user 6002's reminder was auto-disabled, while 6001 & 6004 stay enabled
    rem_6002 = await get_user_reminder(6002)
    rem_6001 = await get_user_reminder(6001)
    assert rem_6002 is not None and rem_6002["enabled"] is False
    assert rem_6001 is not None and rem_6001["enabled"] is True

    # Final summary report sent to admin chat_id=1
    report_calls = [c for c in bot.send_message.await_args_list if c.args[0] == 1]
    assert len(report_calls) == 1
    report_text = str(report_calls[0].args[1])
    assert "Доставлено: 2 / 3" in report_text
    assert "Заблокировали/недоступны: 1" in report_text
    assert "Повторов 429: 1" in report_text
