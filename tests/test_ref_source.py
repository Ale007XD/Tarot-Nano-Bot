from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from aiogram.filters import CommandObject

import bot.database as db_module
from bot.database import add_user, get_user_ref_source, get_user_source, init_db
from bot.handlers.start import start
from bot.services.attribution import (
    SOURCE_MINIAPP,
    SOURCE_ORGANIC,
    SOURCE_REFERRAL,
    SOURCE_TG_AFFILIATE,
    parse_start_args,
    parse_start_payload,
    sanitize_ref_source,
)


def _make_start_message(
    user_id: int,
    *,
    text: str | None = "/start",
    username: str = "tarot_user",
    language_code: str = "ru",
) -> Any:
    user = SimpleNamespace(
        id=user_id,
        username=username,
        language_code=language_code,
    )
    return SimpleNamespace(
        from_user=user,
        text=text,
        answer=AsyncMock(),
    )


def test_sanitize_ref_source_cases() -> None:
    assert sanitize_ref_source(None) is None
    assert sanitize_ref_source("") is None
    assert sanitize_ref_source("   \t\n  ") is None
    assert sanitize_ref_source("!@#$%^&*()+=[]{}") is None

    assert sanitize_ref_source("  _tgr_Partner-123  ") == "_tgr_Partner-123"
    assert sanitize_ref_source("miniapp") == "miniapp"
    assert sanitize_ref_source("!@#mini$%app^&*") == "miniapp"

    raw_long = "!@#" + "Z" * 80 + "$%"
    sanitized_long = sanitize_ref_source(raw_long)
    assert sanitized_long == "Z" * 64
    assert len(sanitized_long) == 64


def test_parse_start_args_and_payload_parity() -> None:
    parsed_tgr = parse_start_args("_tgr_partner123", 100)
    assert parsed_tgr.source == SOURCE_TG_AFFILIATE
    assert parsed_tgr.referrer_id is None
    assert parsed_tgr.ref_source == "_tgr_partner123"

    parsed_miniapp = parse_start_args("miniapp", 100)
    assert parsed_miniapp.source == SOURCE_MINIAPP
    assert parsed_miniapp.referrer_id is None
    assert parsed_miniapp.ref_source == "miniapp"

    parsed_ref = parse_start_args("ref_555", 100)
    assert parsed_ref.source == SOURCE_REFERRAL
    assert parsed_ref.referrer_id == 555
    assert parsed_ref.ref_source == "ref_555"

    parsed_src = parse_start_args("src_Tg_Channel", 100)
    assert parsed_src.source == "tg_channel"
    assert parsed_src.referrer_id is None
    assert parsed_src.ref_source == "src_Tg_Channel"

    parsed_text = parse_start_payload("/start _tgr_partner123", 100)
    assert parsed_text == parsed_tgr

    parsed_empty = parse_start_args(None, 100)
    assert parsed_empty.source == SOURCE_ORGANIC
    assert parsed_empty.referrer_id is None
    assert parsed_empty.ref_source is None


@pytest.mark.asyncio
async def test_start_records_tgr_affiliate_first_touch(isolated_db: str) -> None:
    msg = _make_start_message(1001, text="/start _tgr_partner123")
    cmd = CommandObject(prefix="/", command="start", args="_tgr_partner123")

    await start(msg, command=cmd)

    assert await get_user_ref_source(1001) == "_tgr_partner123"
    assert await get_user_source(1001) == SOURCE_TG_AFFILIATE
    msg.answer.assert_awaited_once()
    reply_text = str(msg.answer.call_args.args[0])
    assert "_tgr_partner123" not in reply_text

    legacy_msg = _make_start_message(1011, text="/start _tgr_fallback_arg")
    await start(legacy_msg)
    assert await get_user_ref_source(1011) == "_tgr_fallback_arg"
    assert await get_user_source(1011) == SOURCE_TG_AFFILIATE


@pytest.mark.asyncio
async def test_start_records_miniapp_first_touch(isolated_db: str) -> None:
    msg = _make_start_message(1002, text="/start miniapp")
    cmd = CommandObject(prefix="/", command="start", args="miniapp")

    await start(msg, command=cmd)

    assert await get_user_ref_source(1002) == "miniapp"
    assert await get_user_source(1002) == SOURCE_MINIAPP
    msg.answer.assert_awaited_once()
    reply_text = str(msg.answer.call_args.args[0])
    assert "miniapp" not in reply_text.lower()


@pytest.mark.asyncio
async def test_start_empty_sets_ref_source_none_and_same_welcome(isolated_db: str) -> None:
    msg_empty = _make_start_message(1003, text="/start")
    cmd_empty = CommandObject(prefix="/", command="start", args=None)

    await start(msg_empty, command=cmd_empty)

    assert await get_user_ref_source(1003) is None
    assert await get_user_source(1003) == SOURCE_ORGANIC

    msg_tagged = _make_start_message(1004, text="/start _tgr_secret777")
    cmd_tagged = CommandObject(prefix="/", command="start", args="_tgr_secret777")
    await start(msg_tagged, command=cmd_tagged)

    assert msg_empty.answer.call_args.args[0] == msg_tagged.answer.call_args.args[0]


@pytest.mark.asyncio
async def test_start_sanitizes_and_truncates_dirty_payload(isolated_db: str) -> None:
    dirty_long = "  bad!@#_Payload_" + "X" * 80
    expected = ("bad_Payload_" + "X" * 80)[:64]

    msg = _make_start_message(1005, text=f"/start {dirty_long}")
    cmd = CommandObject(prefix="/", command="start", args=dirty_long)

    await start(msg, command=cmd)

    stored = await get_user_ref_source(1005)
    assert stored == expected
    assert stored is not None and len(stored) == 64
    assert await get_user_source(1005) == SOURCE_ORGANIC
    assert "bad_Payload_" not in str(msg.answer.call_args.args[0])

    msg_garbage = _make_start_message(1006, text="/start !@#$%^&*()")
    await start(msg_garbage, command=CommandObject(prefix="/", command="start", args="!@#$%^&*()"))
    assert await get_user_ref_source(1006) is None
    assert await get_user_source(1006) == SOURCE_ORGANIC


@pytest.mark.asyncio
async def test_existing_user_repeat_start_never_overwrites_ref_source(isolated_db: str) -> None:
    first_msg = _make_start_message(2001, text="/start _tgr_initial")
    await start(first_msg, command=CommandObject(prefix="/", command="start", args="_tgr_initial"))
    assert await get_user_ref_source(2001) == "_tgr_initial"
    assert await get_user_source(2001) == SOURCE_TG_AFFILIATE

    repeat_msg = _make_start_message(2001, text="/start another_ref")
    await start(repeat_msg, command=CommandObject(prefix="/", command="start", args="another_ref"))
    assert await get_user_ref_source(2001) == "_tgr_initial"
    assert await get_user_source(2001) == SOURCE_TG_AFFILIATE
    assert "another_ref" not in str(repeat_msg.answer.call_args.args[0])

    organic_first = _make_start_message(2002, text="/start")
    await start(organic_first, command=CommandObject(prefix="/", command="start", args=None))
    assert await get_user_ref_source(2002) is None

    organic_repeat = _make_start_message(2002, text="/start another_ref")
    await start(
        organic_repeat, command=CommandObject(prefix="/", command="start", args="another_ref")
    )
    assert await get_user_ref_source(2002) is None
    assert await get_user_source(2002) == SOURCE_ORGANIC


@pytest.mark.asyncio
async def test_init_db_migration_adds_ref_source_idempotently(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = str(tmp_path / "legacy.db")
    monkeypatch.setattr(db_module, "DB_PATH", db_file)

    async with aiosqlite.connect(db_file) as db:
        await db.execute(
            """
            CREATE TABLE users(
                user_id      INTEGER PRIMARY KEY,
                username     TEXT,
                referrer_id  INTEGER,
                free_spreads INTEGER DEFAULT 1
            )
            """
        )
        await db.execute(
            "INSERT INTO users(user_id, username, referrer_id, free_spreads) VALUES(42, 'old', NULL, 2)"
        )
        await db.commit()

    await init_db()
    await init_db()

    async with aiosqlite.connect(db_file) as db:
        cursor = await db.execute("PRAGMA table_info(users)")
        cols = {row[1] for row in await cursor.fetchall()}

    assert "ref_source" in cols
    assert await get_user_ref_source(42) is None

    created = await add_user(43, "fresh", ref_source="_tgr_after_mig")
    assert created is True
    assert await get_user_ref_source(43) == "_tgr_after_mig"

    legacy_repeat = _make_start_message(42, text="/start another_ref", username="old")
    await start(
        legacy_repeat, command=CommandObject(prefix="/", command="start", args="another_ref")
    )
    assert await get_user_ref_source(42) is None
