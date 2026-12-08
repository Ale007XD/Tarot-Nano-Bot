"""Tests for Sprint 10: Stars bundle packs (/packs), promo codes (/promo), and admin promos."""

from __future__ import annotations

import json
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.filters import CommandObject

import bot.config as bot_config
import bot.main as bot_main
from bot.database import (
    add_user,
    create_promo_code,
    deactivate_promo_code,
    get_payment_by_charge_id,
    get_user,
    list_promo_codes,
    redeem_promo_code,
)
from bot.handlers.admin import (
    admin_delpromo,
    admin_newpromo,
    admin_price,
    admin_promos,
    admin_setprice,
)
from bot.handlers.payment import OrderPayload, process_successful_payment
from bot.handlers.shop import cmd_packs, cmd_promo, handle_buy_pack, handle_packs_menu
from bot.i18n import _TEXTS
from bot.keyboards import packs_kb, spread_picker_kb
from bot.services.bundles import BUNDLE_ORDER, get_bundle, is_bundle_sku, savings_percent
from bot.services.payment_service import create_bundle_invoice
from bot.services.pricing import clear_price_cache, get_price_stars
from bot.services.promos import normalize_promo_code


@pytest.fixture(autouse=True)
def _reset_pricing_cache() -> Iterator[None]:
    clear_price_cache()
    yield
    clear_price_cache()


def _make_user_msg(
    user_id: int,
    text: str = "",
    *,
    lang: str = "ru",
    username: str = "seeker",
) -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(id=user_id, username=username, language_code=lang)
    msg.text = text
    msg.bot = MagicMock()
    msg.bot.send_invoice = AsyncMock()
    msg.answer = AsyncMock()
    return msg


def _make_user_cb(
    user_id: int,
    data: str,
    *,
    lang: str = "ru",
    username: str = "seeker",
) -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(id=user_id, username=username, language_code=lang)
    cb.data = data
    cb.bot = MagicMock()
    cb.bot.send_invoice = AsyncMock()
    cb.message = _make_user_msg(user_id, lang=lang, username=username)
    cb.answer = AsyncMock()
    return cb


@pytest.mark.asyncio
async def test_bundle_catalog_pricing_and_invoices(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert BUNDLE_ORDER == ("pack_3", "pack_10")
    assert is_bundle_sku("pack_3") is True
    assert is_bundle_sku("pack_10") is True
    assert is_bundle_sku("full_reading") is False
    assert get_bundle("unknown") is None

    assert savings_percent(169, 3, 69) == 18
    assert savings_percent(490, 10, 69) == 29

    monkeypatch.setattr(bot_config, "READING_PRICE_STARS", 69)
    monkeypatch.setattr(bot_config, "PACK_3_PRICE_STARS", 169)
    monkeypatch.setattr(bot_config, "PACK_10_PRICE_STARS", 490)
    assert get_price_stars("pack_3") == 169
    assert get_price_stars("pack_10") == 490

    msg_price = MagicMock()
    msg_price.answer = AsyncMock()
    await admin_price(msg_price)
    price_text = msg_price.answer.call_args.args[0]
    assert "pack_3" in price_text and "pack_10" in price_text

    msg_set = MagicMock()
    msg_set.answer = AsyncMock()
    await admin_setprice(msg_set, CommandObject(prefix="/", command="setprice", args="pack_3 149"))
    assert get_price_stars("pack_3") == 149

    msg_reset = MagicMock()
    msg_reset.answer = AsyncMock()
    await admin_setprice(
        msg_reset, CommandObject(prefix="/", command="setprice", args="pack_3 reset")
    )
    assert get_price_stars("pack_3") == 169

    bot = MagicMock()
    bot.send_invoice = AsyncMock()
    for sku, expected_price in [("pack_3", 169), ("pack_10", 490)]:
        for lang_code in ("ru", "en"):
            bot.send_invoice.reset_mock()
            await create_bundle_invoice(bot, user_id=1000, sku=sku, lang=lang_code)
            kw = bot.send_invoice.call_args.kwargs
            title = kw["title"]
            assert 1 <= len(title) <= 32
            assert len(title.encode("utf-16-le")) // 2 <= 32
            assert kw["currency"] == "XTR"
            assert kw["prices"][0].amount == expected_price
            assert json.loads(kw["payload"])["sku"] == sku

    with pytest.raises(ValueError):
        await create_bundle_invoice(bot, user_id=1000, sku="not_a_bundle")


@pytest.mark.asyncio
async def test_bundle_payment_credits_balance_and_is_idempotent(isolated_db: str) -> None:
    await add_user(1001, "pack_buyer", language="ru")  # default free_spreads == 1

    pay_3 = _make_user_msg(1001, lang="ru")
    pay_3.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=1001,
            execution_id="bundle:pack_3:100",
            amount=169,
            sku="pack_3",
        ).model_dump_json(),
        telegram_payment_charge_id="chg_pack3_001",
        total_amount=169,
        currency="XTR",
    )

    with patch("bot.handlers.payment.run_full_reading", new=AsyncMock()) as mock_run:
        await process_successful_payment(pay_3)
        mock_run.assert_not_awaited()

    u_after_3 = await get_user(1001)
    assert u_after_3 is not None and u_after_3[3] == 4  # 1 + 3
    p_row = await get_payment_by_charge_id("chg_pack3_001")
    assert p_row is not None
    assert p_row["sku"] == "pack_3" and p_row["status"] == "completed"
    reply_text = pay_3.answer.call_args.args[0]
    assert "+3" in reply_text and "4" in reply_text

    # Replay with duplicate charge_id must NOT credit twice
    await process_successful_payment(pay_3)
    u_after_dup = await get_user(1001)
    assert u_after_dup is not None and u_after_dup[3] == 4

    # Purchase pack_10 -> +10 credits
    pay_10 = _make_user_msg(1001, lang="en")
    pay_10.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=1001,
            execution_id="bundle:pack_10:200",
            amount=490,
            sku="pack_10",
        ).model_dump_json(),
        telegram_payment_charge_id="chg_pack10_001",
        total_amount=490,
        currency="XTR",
    )
    await process_successful_payment(pay_10)
    u_after_10 = await get_user(1001)
    assert u_after_10 is not None and u_after_10[3] == 14


@pytest.mark.asyncio
async def test_promo_code_lifecycle_and_atomic_redemption(isolated_db: str) -> None:
    assert normalize_promo_code(" #spring_26 ") == "SPRING_26"
    assert normalize_promo_code("ab") is None
    assert normalize_promo_code(None) is None

    base_ts = 1_700_000_000
    created = await create_promo_code(
        "tarot_vip",
        credits=2,
        max_uses=2,
        expires_days=7,
        now_ts=base_ts,
    )
    assert created["ok"] is True and created["code"] == "TAROT_VIP"

    dup = await create_promo_code("TAROT_VIP", credits=2, max_uses=5, now_ts=base_ts)
    assert dup["ok"] is False and dup["reason"] == "exists"

    await add_user(1002, "promo_u1")
    await add_user(1003, "promo_u2")
    await add_user(1004, "promo_u3")

    r1 = await redeem_promo_code(1002, "#Tarot_Vip", now_ts=base_ts + 60)
    assert r1 == {"ok": True, "code": "TAROT_VIP", "credits": 2, "balance": 3}

    r_again = await redeem_promo_code(1002, "TAROT_VIP", now_ts=base_ts + 120)
    assert r_again == {"ok": False, "reason": "already_used"}

    r2 = await redeem_promo_code(1003, "tarot_vip", now_ts=base_ts + 180)
    assert r2 == {"ok": True, "code": "TAROT_VIP", "credits": 2, "balance": 3}

    r_exhausted = await redeem_promo_code(1004, "TAROT_VIP", now_ts=base_ts + 240)
    assert r_exhausted == {"ok": False, "reason": "exhausted"}

    # Expired code
    await create_promo_code("FLASH1", credits=1, max_uses=10, expires_days=1, now_ts=base_ts)
    r_exp = await redeem_promo_code(1004, "FLASH1", now_ts=base_ts + 86401)
    assert r_exp == {"ok": False, "reason": "expired"}

    # Deactivated code
    await create_promo_code("PARTNER", credits=3, max_uses=10, now_ts=base_ts)
    assert await deactivate_promo_code("partner") is True
    assert await deactivate_promo_code("partner") is False
    r_inact = await redeem_promo_code(1004, "PARTNER", now_ts=base_ts + 10)
    assert r_inact == {"ok": False, "reason": "inactive"}

    assert await redeem_promo_code(1004, "UNKNOWN99", now_ts=base_ts) == {
        "ok": False,
        "reason": "not_found",
    }
    assert await redeem_promo_code(1004, "x", now_ts=base_ts) == {
        "ok": False,
        "reason": "invalid_format",
    }

    rows = await list_promo_codes(limit=10)
    assert {r["code"] for r in rows} == {"TAROT_VIP", "FLASH1", "PARTNER"}


@pytest.mark.asyncio
async def test_shop_promo_admin_handlers_and_menus(isolated_db: str) -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    ru_cmds = [c.command for c in bot_main._USER_COMMANDS_RU]
    en_cmds = [c.command for c in bot_main._USER_COMMANDS_EN]
    for cmds in (ru_cmds, en_cmds):
        assert "packs" in cmds and "promo" in cmds

    picker = spread_picker_kb("ru", free_spreads=0)
    assert picker.inline_keyboard[-1][0].callback_data == "shop:packs"

    pkb = packs_kb("ru")
    pack_cbs = [row[0].callback_data for row in pkb.inline_keyboard]
    assert "buy_pack:pack_3" in pack_cbs and "buy_pack:pack_10" in pack_cbs

    await add_user(1005, "shop_user", language="ru")

    msg_packs = _make_user_msg(1005, "/packs", lang="ru")
    await cmd_packs(msg_packs)
    assert "1 раскл." in msg_packs.answer.call_args.args[0]

    cb_menu = _make_user_cb(1005, "shop:packs", lang="ru")
    await handle_packs_menu(cb_menu)
    cb_menu.message.answer.assert_awaited_once()

    cb_buy = _make_user_cb(1005, "buy_pack:pack_3", lang="ru")
    await handle_buy_pack(cb_buy)
    cb_buy.bot.send_invoice.assert_awaited_once()
    assert json.loads(cb_buy.bot.send_invoice.call_args.kwargs["payload"])["sku"] == "pack_3"

    # Admin creates & lists promo, user redeems, admin deactivates
    msg_newp = _make_user_msg(1, "/newpromo WELCOME3 3 50 14")
    await admin_newpromo(
        msg_newp, CommandObject(prefix="/", command="newpromo", args="WELCOME3 3 50 14")
    )
    assert "WELCOME3" in msg_newp.answer.call_args.args[0]

    msg_listp = _make_user_msg(1, "/promos")
    await admin_promos(msg_listp)
    assert "WELCOME3" in msg_listp.answer.call_args.args[0]

    msg_empty_promo = _make_user_msg(1005, "/promo", lang="ru")
    await cmd_promo(msg_empty_promo, CommandObject(prefix="/", command="promo", args=None))
    assert "/promo" in msg_empty_promo.answer.call_args.args[0]

    msg_redeem = _make_user_msg(1005, "/promo welcome3", lang="ru")
    await cmd_promo(msg_redeem, CommandObject(prefix="/", command="promo", args="welcome3"))
    assert "WELCOME3" in msg_redeem.answer.call_args.args[0]
    u1005 = await get_user(1005)
    assert u1005 is not None and u1005[3] == 4  # 1 + 3

    msg_bad = _make_user_msg(1005, "/promo BAD!", lang="ru")
    await cmd_promo(msg_bad, CommandObject(prefix="/", command="promo", args="BAD!"))
    assert "формат" in msg_bad.answer.call_args.args[0].lower()

    msg_del = _make_user_msg(1, "/delpromo WELCOME3")
    await admin_delpromo(msg_del, CommandObject(prefix="/", command="delpromo", args="WELCOME3"))
    assert "отключён" in msg_del.answer.call_args.args[0]

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name, meta FROM analytics_events WHERE user_id = 1005 ORDER BY id ASC"
        )
        evs = [(str(r[0]), str(r[1])) for r in await cur.fetchall()]
    assert ("promo_redeemed", "WELCOME3:3") in evs
