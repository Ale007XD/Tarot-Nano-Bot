"""Regression tests for Point 6: dynamic pricing, honest paywall CTA, markdown, menu & /fairness."""

from __future__ import annotations

import json
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.filters import CommandObject

import bot.config as bot_config
import bot.main as bot_main
from bot.database import add_user, decrement_free_spreads, save_reading
from bot.handlers.admin import admin_price, admin_setprice
from bot.handlers.showcase import cmd_fairness, cmd_trace
from bot.handlers.tarot import draw
from bot.i18n import _TEXTS
from bot.keyboards import paywall_kb
from bot.services.payment_service import create_reading_invoice
from bot.services.pricing import (
    clear_price_cache,
    get_default_price,
    get_price_stars,
    has_price_override,
    load_prices_from_db,
    reset_price_stars,
    set_price_stars,
)


@pytest.fixture(autouse=True)
def _reset_pricing_cache() -> Iterator[None]:
    clear_price_cache()
    yield
    clear_price_cache()


def _make_card_trace(card_name: str = "The Sun", interpretation: str = "Ясный день.") -> MagicMock:
    draw_step = MagicMock()
    draw_step.step_id = "draw_card"
    draw_step.id = "draw_card"
    draw_step.output = {"card_name": card_name, "card_file": "the_sun.jpg"}

    llm_step = MagicMock()
    llm_step.step_id = "llm_interpret"
    llm_step.id = "llm_interpret"
    llm_step.output = interpretation

    trace = MagicMock()
    trace.trace_id = "tid-ux-001"
    status = MagicMock()
    status.__str__ = lambda s: "SUCCESS"
    trace.status = status
    trace.steps = [draw_step, llm_step]
    return trace


@pytest.mark.asyncio
async def test_dynamic_pricing_env_override_and_reset(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bot_config, "READING_PRICE_STARS", 79)
    assert get_default_price() == 79
    assert get_price_stars() == 79
    assert has_price_override() is False

    assert await set_price_stars(49) == 49
    assert get_price_stars() == 49
    assert has_price_override() is True

    # Reload from SQLite after wiping in-memory cache
    clear_price_cache()
    loaded = await load_prices_from_db()
    assert loaded["full_reading"] == 49
    assert get_price_stars() == 49
    assert has_price_override() is True

    for invalid in (0, -5, 10001):
        with pytest.raises(ValueError):
            await set_price_stars(invalid)

    restored = await reset_price_stars()
    assert restored == 79
    assert get_price_stars() == 79
    assert has_price_override() is False


@pytest.mark.asyncio
async def test_admin_price_and_setprice_commands(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bot_config, "READING_PRICE_STARS", 69)

    msg = MagicMock()
    msg.answer = AsyncMock()
    await admin_price(msg)
    assert "69 Stars" in msg.answer.call_args.args[0]
    assert ".env" in msg.answer.call_args.args[0]

    msg_set = MagicMock()
    msg_set.answer = AsyncMock()
    await admin_setprice(msg_set, CommandObject(prefix="/", command="setprice", args="55"))
    assert get_price_stars() == 55
    assert "55 Stars" in msg_set.answer.call_args.args[0]

    msg_show_override = MagicMock()
    msg_show_override.answer = AsyncMock()
    await admin_price(msg_show_override)
    assert "55 Stars" in msg_show_override.answer.call_args.args[0]
    assert "SQLite" in msg_show_override.answer.call_args.args[0]

    msg_sku = MagicMock()
    msg_sku.answer = AsyncMock()
    await admin_setprice(
        msg_sku, CommandObject(prefix="/", command="setprice", args="full_reading 45")
    )
    assert get_price_stars() == 45
    assert "45 Stars" in msg_sku.answer.call_args.args[0]

    for bad_args in ("0", "abc", "unknown 50"):
        msg_bad = MagicMock()
        msg_bad.answer = AsyncMock()
        await admin_setprice(msg_bad, CommandObject(prefix="/", command="setprice", args=bad_args))
        assert get_price_stars() == 45

    msg_reset = MagicMock()
    msg_reset.answer = AsyncMock()
    await admin_setprice(msg_reset, CommandObject(prefix="/", command="setprice", args="reset"))
    assert get_price_stars() == 69
    assert "69 Stars" in msg_reset.answer.call_args.args[0]


@pytest.mark.asyncio
async def test_honest_paywall_kb_and_card_of_day_balance_aware(isolated_db: str) -> None:
    kb_free = paywall_kb("ru", free_spreads=2)
    free_btn = kb_free.inline_keyboard[0][0]
    assert free_btn.callback_data == "buy"
    assert "Бесплатный" in free_btn.text
    assert "2" in free_btn.text
    assert "Stars" not in free_btn.text

    await set_price_stars(49)
    kb_paid = paywall_kb("ru", free_spreads=0)
    paid_btn = kb_paid.inline_keyboard[0][0]
    assert paid_btn.callback_data == "buy"
    assert "49 Stars" in paid_btn.text

    await add_user(601, "ux_seeker")  # default free_spreads == 1
    trace = _make_card_trace()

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
        patch("bot.handlers.tarot.run_card_of_day", new=AsyncMock(return_value=trace)),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-ux-1"),
    ):
        cb1 = _make_cb(601)
        await draw(cb1)

        sent1 = (
            cb1.message.answer_photo.call_args.kwargs
            if cb1.message.answer_photo.await_count
            else cb1.message.answer.call_args.kwargs
        )
        btn1_text = sent1["reply_markup"].inline_keyboard[0][0].text
        assert "Бесплатный" in btn1_text
        assert "Stars" not in btn1_text

        # Consume free reading -> cached Card of the Day must now show live 49 Stars CTA
        await decrement_free_spreads(601)
        cb2 = _make_cb(601)
        await draw(cb2)

        sent2 = (
            cb2.message.answer_photo.call_args.kwargs
            if cb2.message.answer_photo.await_count
            else cb2.message.answer.call_args.kwargs
        )
        btn2_text = sent2["reply_markup"].inline_keyboard[0][0].text
        assert "49 Stars" in btn2_text


@pytest.mark.asyncio
async def test_localized_invoice_uses_dynamic_price(isolated_db: str) -> None:
    await set_price_stars(39)
    bot = MagicMock()
    bot.send_invoice = AsyncMock()

    await create_reading_invoice(bot, user_id=602, execution_id="exec-inv-ru", lang="ru")
    kwargs_ru = bot.send_invoice.call_args.kwargs
    assert kwargs_ru["title"] == "🔮 Destiny Oracle — Полный расклад"
    assert "3 карт" in kwargs_ru["description"]
    assert kwargs_ru["currency"] == "XTR"
    assert kwargs_ru["prices"][0].amount == 39
    assert kwargs_ru["prices"][0].label == "Полный расклад (3 карты)"
    assert json.loads(kwargs_ru["payload"]) == {
        "user_id": 602,
        "execution_id": "exec-inv-ru",
        "amount": 39,
        "sku": "full_reading",
    }

    bot.send_invoice.reset_mock()
    await create_reading_invoice(bot, user_id=602, execution_id="exec-inv-en", lang="en", amount=25)
    kwargs_en = bot.send_invoice.call_args.kwargs
    assert kwargs_en["title"] == "🔮 Destiny Oracle — Full Reading"
    assert "3-card spread" in kwargs_en["description"]
    assert kwargs_en["prices"][0].amount == 25
    assert kwargs_en["prices"][0].label == "Full Reading (3 cards)"


@pytest.mark.asyncio
async def test_clean_markdown_consumer_menu_and_honest_showcase(isolated_db: str) -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    ru_cmds = [c.command for c in bot_main._USER_COMMANDS_RU]
    en_cmds = [c.command for c in bot_main._USER_COMMANDS_EN]
    for cmds in (ru_cmds, en_cmds):
        assert "fairness" in cmds
        assert "paysupport" in cmds
        assert "my_traces" not in cmds
        assert "verify" not in cmds
        assert "trace" not in cmds

    await add_user(603, "fair_user")
    await save_reading(
        user_id=603,
        spread="card_of_the_day",
        cards="The Star",
        interpretation="Ясный ориентир.",
        paid=0,
        execution_id="exec-fair-1",
        trace_hash="abc123def4567890",
    )

    for lang_code in ("ru", "en"):
        msg = MagicMock()
        msg.from_user = MagicMock(id=603, language_code=lang_code)
        msg.answer = AsyncMock()
        await cmd_fairness(msg)
        fair_text = msg.answer.call_args.args[0]
        assert "SHA-256" in fair_text
        assert "HMAC-SHA256" not in fair_text
        assert "abc123def4567890" in fair_text

    msg_trace = MagicMock()
    msg_trace.from_user = MagicMock(id=603, language_code="ru")
    msg_trace.answer = AsyncMock()
    await cmd_trace(msg_trace, CommandObject(prefix="/", command="trace", args="abc123def4567890"))
    trace_text = msg_trace.answer.call_args.args[0]
    assert "SHA-256(user_id:date:salt)" in trace_text
    assert "HMAC-SHA256" not in trace_text
