"""Migration notice kit: tombstone handlers, localized notice, deep link and announce job."""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import bot.config as bot_config
import bot.services.migration as migration_service
from bot.handlers import migration as migration_handlers
from bot.i18n import _TEXTS, t
from bot.services.migration import (
    _run_announce,
    announce_state,
    bilingual_notice,
    migration_deep_link,
    migration_keyboard,
    migration_notice,
)

NEW_BOT = "@destiny_oracle_bot"
DEEP_LINK = "https://t.me/destiny_oracle_bot?start=src_migration"


def test_i18n_keys_exist_in_both_languages() -> None:
    for lang in ("ru", "en"):
        assert "migration_notice" in _TEXTS[lang]
        assert "btn_migration_open" in _TEXTS[lang]


def test_notice_is_localized_and_mentions_new_bot() -> None:
    ru = migration_notice("ru")
    en = migration_notice("en")
    assert NEW_BOT in ru and NEW_BOT in en
    assert ru != en
    assert "destiny_oracle_bot" in ru


def test_deep_link_uses_attribution_tag() -> None:
    assert migration_deep_link() == DEEP_LINK
    assert migration_deep_link().startswith("https://t.me/destiny_oracle_bot?start=src_")


def test_keyboard_button_is_localized_deep_link() -> None:
    for lang in ("ru", "en"):
        kb = migration_keyboard(lang)
        button = kb.inline_keyboard[0][0]
        assert button.url == DEEP_LINK
        assert button.text == t("btn_migration_open", lang)


def test_bilingual_notice_contains_both_blocks() -> None:
    both = bilingual_notice()
    assert both.count(NEW_BOT) == 2
    assert both.count("———") == 1


def test_should_notify_respects_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    migration_handlers.reset_notice_cache()
    monkeypatch.setattr(bot_config, "MIGRATION_NOTICE_COOLDOWN_HOURS", 12.0)
    fake_now = {"v": 1000.0}
    monkeypatch.setattr(migration_handlers.time, "monotonic", lambda: fake_now["v"])

    assert migration_handlers.should_notify(1) is True
    assert migration_handlers.should_notify(1) is False
    fake_now["v"] += 11 * 3600.0
    assert migration_handlers.should_notify(1) is False
    fake_now["v"] += 3600.0  # 12h window passed
    assert migration_handlers.should_notify(1) is True
    migration_handlers.reset_notice_cache()


def test_migration_guard_skips_disabled_and_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    user = SimpleNamespace(id=42)
    monkeypatch.setattr(bot_config, "MIGRATION_ENABLED", False)
    assert migration_handlers._migration_active(user) is False
    assert migration_handlers._migration_active(None) is False
    assert migration_handlers._migration_active(SimpleNamespace(id=None)) is False

    monkeypatch.setattr(bot_config, "MIGRATION_ENABLED", True)
    monkeypatch.setattr(bot_config, "ADMIN_ID", 42)
    assert migration_handlers._migration_active(user) is False
    assert migration_handlers._migration_active(SimpleNamespace(id=43)) is True


async def test_tombstone_message_sends_notice_with_button(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot_config, "MIGRATION_NOTICE_COOLDOWN_HOURS", 12.0)
    migration_handlers.reset_notice_cache()
    message = MagicMock()
    message.from_user = SimpleNamespace(id=777, language_code="ru")
    message.answer = AsyncMock()

    await migration_handlers.migration_notice_message(message)

    message.answer.assert_awaited_once()
    args, kwargs = message.answer.await_args
    assert NEW_BOT in args[0]
    assert kwargs["reply_markup"].inline_keyboard[0][0].url == DEEP_LINK

    # Second message within the cooldown window stays silent.
    message2 = MagicMock()
    message2.from_user = SimpleNamespace(id=777, language_code="ru")
    message2.answer = AsyncMock()
    await migration_handlers.migration_notice_message(message2)
    message2.answer.assert_not_awaited()
    migration_handlers.reset_notice_cache()


async def test_tombstone_callback_shows_notice_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot_config, "MIGRATION_NOTICE_COOLDOWN_HOURS", 12.0)
    migration_handlers.reset_notice_cache()
    callback = MagicMock()
    callback.from_user = SimpleNamespace(id=778, language_code="en")
    callback.message = MagicMock()
    callback.message.answer = AsyncMock()
    callback.answer = AsyncMock()

    await migration_handlers.migration_notice_callback(callback)
    callback.message.answer.assert_awaited_once()
    callback.answer.assert_awaited_once()

    callback2 = MagicMock()
    callback2.from_user = SimpleNamespace(id=778, language_code="en")
    callback2.message = MagicMock()
    callback2.message.answer = AsyncMock()
    callback2.answer = AsyncMock()
    await migration_handlers.migration_notice_callback(callback2)
    callback2.message.answer.assert_not_awaited()
    callback2.answer.assert_awaited_once()
    migration_handlers.reset_notice_cache()


def _patch_recipients(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, list[int]]) -> None:
    async def fake_recipients(segment: str = "all") -> list[int]:
        return list(mapping.get(segment, []))

    monkeypatch.setattr(migration_service, "get_broadcast_recipients", fake_recipients)


async def test_announce_targets_split_by_language(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_recipients(
        monkeypatch,
        {"all": [1, 2, 3, 4], "ru": [1, 2], "en": [3]},
    )
    targets = await migration_service._announce_targets()
    assert targets == [(1, "ru"), (2, "ru"), (3, "en"), (4, "bi")]


async def test_run_announce_localizes_and_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_recipients(monkeypatch, {"all": [1, 2, 3], "ru": [1], "en": [2]})
    monkeypatch.setattr(migration_service, "_ANNOUNCE_SEND_DELAY_SECONDS", 0.0)

    announce_state.running = True
    announce_state.cancel_requested = False
    announce_state.cancelled = False
    announce_state.total = 0
    announce_state.sent = 0
    announce_state.blocked = 0
    announce_state.failed = 0
    announce_state.started_at = time.monotonic()

    bot = MagicMock()
    bot.send_message = AsyncMock()

    await _run_announce(bot, 999)

    assert announce_state.running is False
    assert announce_state.sent == 3
    assert announce_state.blocked == 0
    assert announce_state.failed == 0
    assert announce_state.total == 3

    calls = bot.send_message.await_args_list
    assert len(calls) == 4  # 3 users + 1 admin report

    assert calls[0].args == (1, migration_notice("ru"))
    assert calls[0].kwargs["reply_markup"].inline_keyboard[0][0].url == DEEP_LINK
    assert calls[1].args == (2, migration_notice("en"))
    assert calls[2].args == (3, bilingual_notice())
    report_call = calls[3]
    assert report_call.args[0] == 999
    assert "Рассылка уведомления о переезде завершена" in report_call.args[1]


async def test_run_announce_cancel_stops_early(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_recipients(monkeypatch, {"all": [1, 2, 3], "ru": [1], "en": [2]})
    monkeypatch.setattr(migration_service, "_ANNOUNCE_SEND_DELAY_SECONDS", 0.0)

    announce_state.running = True
    announce_state.cancel_requested = True
    announce_state.cancelled = False
    announce_state.total = 0
    announce_state.sent = 0
    announce_state.blocked = 0
    announce_state.failed = 0
    announce_state.started_at = time.monotonic()

    bot = MagicMock()
    bot.send_message = AsyncMock()

    await _run_announce(bot, 999)

    assert announce_state.cancelled is True
    assert announce_state.sent == 0
    assert "остановлена админом" in bot.send_message.await_args_list[-1].args[1]
    assert announce_state.running is False


@pytest.mark.asyncio
async def test_migration_lets_paid_message_through_and_rejects_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bot_config, "MIGRATION_ENABLED", True)
    monkeypatch.setattr(bot_config, "ADMIN_ID", 1)
    user = SimpleNamespace(id=42, language_code="ru")

    paid = MagicMock(from_user=user, successful_payment=object())
    assert await migration_handlers._guard_message(paid) is False
    plain = MagicMock(from_user=user, successful_payment=None)
    assert await migration_handlers._guard_message(plain) is True

    query = MagicMock(from_user=user, answer=AsyncMock())
    assert await migration_handlers._guard_pre_checkout(query) is True
    await migration_handlers.migration_reject_checkout(query)
    assert query.answer.await_args.kwargs["ok"] is False
