"""Tests for Sprint 18: 30-sec Stars guide, post-purchase pack upsell & extended /funnel analytics."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.filters import CommandObject
from aiogram.types import InlineKeyboardMarkup

from bot.database import (
    add_user,
    claim_gift_card,
    complete_pair_reading,
    create_gift_card,
    create_pair_reading,
    get_growth_and_monetization_stats,
    log_analytics_event,
    record_payment_if_new,
    save_card_checkin,
    save_reading,
)
from bot.handlers.admin import admin_funnel
from bot.handlers.payment import OrderPayload, process_successful_payment
from bot.handlers.shop import cmd_stars_guide, handle_stars_guide
from bot.i18n import _TEXTS
from bot.keyboards import (
    packs_kb,
    post_purchase_upsell_kb,
    set_bot_username,
    stars_guide_kb,
    teaser_paywall_kb,
)


def _make_user_msg(user_id: int, text: str = "", *, lang: str = "ru") -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(
        id=user_id,
        first_name=f"User{user_id}",
        username=f"user_{user_id}",
        language_code=lang,
    )
    msg.text = text
    msg.bot = MagicMock()
    msg.bot.send_invoice = AsyncMock()
    msg.bot.send_message = AsyncMock()
    msg.answer = AsyncMock()
    msg.answer_photo = AsyncMock()
    msg.answer_media_group = AsyncMock()
    return msg


def _make_user_cb(user_id: int, data: str, *, lang: str = "ru") -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(
        id=user_id,
        first_name=f"User{user_id}",
        username=f"user_{user_id}",
        language_code=lang,
    )
    cb.data = data
    cb.message = _make_user_msg(user_id, lang=lang)
    cb.bot = cb.message.bot
    cb.answer = AsyncMock()
    return cb


def _make_done_reading_trace() -> MagicMock:
    trace = MagicMock()
    trace.trace_id = "exec-s18-paid"
    trace.status = "SUCCESS"
    s1 = MagicMock(
        step_id="draw_spread",
        id="draw_spread",
        output={
            "cards_text": "Past: The Fool\nPresent: The Sun\nFuture: The World",
            "card_files": [],
        },
    )
    s2 = MagicMock(
        step_id="llm_interpret",
        id="llm_interpret",
        output="Ясный, спокойный разбор ситуации без воды.",
    )
    trace.steps = [s1, s2]
    return trace


def test_sprint18_i18n_and_keyboards() -> None:
    set_bot_username("destiny_test_bot")
    assert set(_TEXTS["en"].keys()) == set(_TEXTS["ru"].keys())
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    t_kb = teaser_paywall_kb("ru", ref_user_id=1801)
    assert "t.me/share/url" in (t_kb.inline_keyboard[0][0].url or "")
    assert t_kb.inline_keyboard[1][0].callback_data == "shop:stars_guide"

    p_kb = packs_kb("ru")
    p_cbs = [row[0].callback_data for row in p_kb.inline_keyboard]
    assert "buy_pack:pack_3" in p_cbs
    assert "buy_pack:pack_10" in p_cbs
    assert "shop:stars_guide" in p_cbs

    g_kb = stars_guide_kb("en")
    g_cbs = [row[0].callback_data for row in g_kb.inline_keyboard]
    assert g_cbs == ["shop:packs", "spread:menu"]

    u_kb = post_purchase_upsell_kb("ru")
    assert u_kb.inline_keyboard[0][0].callback_data == "buy_pack:pack_3"
    assert u_kb.inline_keyboard[1][0].callback_data == "buy_pack:pack_10"
    assert "169★" in u_kb.inline_keyboard[0][0].text
    assert "490★" in u_kb.inline_keyboard[1][0].text


@pytest.mark.asyncio
async def test_stars_guide_command_and_callback(isolated_db: str) -> None:
    await add_user(1801, "stars_u", language="ru")

    msg = _make_user_msg(1801, "/stars", lang="ru")
    await cmd_stars_guide(msg)
    msg.answer.assert_awaited_once()
    assert "@PremiumBot" in msg.answer.call_args.args[0]
    assert isinstance(msg.answer.call_args.kwargs["reply_markup"], InlineKeyboardMarkup)

    cb = _make_user_cb(1801, "shop:stars_guide", lang="en")
    await handle_stars_guide(cb)
    cb.message.answer.assert_awaited_once()
    assert "30 Seconds" in cb.message.answer.call_args.args[0]
    cb.answer.assert_awaited_once()

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT meta FROM analytics_events WHERE user_id = 1801 AND event_name = 'stars_guide_opened' ORDER BY id ASC"
        )
        metas = [str(r[0]) for r in await cur.fetchall()]
    assert metas == ["cmd", "button"]


@pytest.mark.asyncio
async def test_post_purchase_bundle_upsell_only_when_balance_zero(isolated_db: str) -> None:
    # User 1810 has 0 free_spreads -> receives reading + post-purchase pack upsell
    await add_user(1810, "zero_bal", language="ru")
    async with aiosqlite.connect(isolated_db) as db:
        await db.execute("UPDATE users SET free_spreads = 0 WHERE user_id = 1810")
        await db.commit()

    pay_zero = _make_user_msg(1810, lang="ru")
    pay_zero.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=1810, execution_id="exec-s18-zero", amount=69, sku="full_reading"
        ).model_dump_json(),
        telegram_payment_charge_id="chg_s18_zero_1",
        total_amount=69,
        currency="XTR",
    )

    done_trace = _make_done_reading_trace()
    with (
        patch("bot.handlers.payment.run_full_reading", new=AsyncMock(return_value=done_trace)),
        patch("bot.handlers.payment.get_trace_hash", return_value="hash-s18-zero"),
    ):
        await process_successful_payment(pay_zero)

    assert pay_zero.answer.await_count == 2
    upsell_call = pay_zero.answer.call_args_list[1]
    assert "169★" in upsell_call.args[0]
    upsell_kb = upsell_call.kwargs["reply_markup"]
    assert upsell_kb.inline_keyboard[0][0].callback_data == "buy_pack:pack_3"
    assert upsell_kb.inline_keyboard[1][0].callback_data == "buy_pack:pack_10"

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT meta FROM analytics_events WHERE user_id = 1810 AND event_name = 'post_purchase_upsell_shown'"
        )
        row = await cur.fetchone()
    assert row is not None and row[0] == "full_reading"

    # User 1811 still has free_spreads = 1 -> receives reading WITHOUT upsell spam
    await add_user(1811, "has_bal", language="ru")
    pay_bal = _make_user_msg(1811, lang="ru")
    pay_bal.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=1811, execution_id="exec-s18-bal", amount=119, sku="love_deep"
        ).model_dump_json(),
        telegram_payment_charge_id="chg_s18_bal_1",
        total_amount=119,
        currency="XTR",
    )
    with (
        patch("bot.handlers.payment.run_full_reading", new=AsyncMock(return_value=done_trace)),
        patch("bot.handlers.payment.get_trace_hash", return_value="hash-s18-bal"),
    ):
        await process_successful_payment(pay_bal)

    assert pay_bal.answer.await_count == 1


@pytest.mark.asyncio
async def test_growth_and_monetization_stats_and_admin_funnel_report(isolated_db: str) -> None:
    await add_user(1820, "payer_repeat", language="ru")
    await add_user(1821, "payer_single", language="ru")

    await record_payment_if_new(
        telegram_payment_charge_id="chg_g1",
        user_id=1820,
        amount_stars=69,
        sku="full_reading",
        status="completed",
    )
    await record_payment_if_new(
        telegram_payment_charge_id="chg_g2",
        user_id=1820,
        amount_stars=169,
        sku="pack_3",
        status="completed",
    )
    await record_payment_if_new(
        telegram_payment_charge_id="chg_g3",
        user_id=1821,
        amount_stars=99,
        sku="pair_deep",
        status="completed",
    )

    await log_analytics_event(1820, "paywall_teaser_shown", meta="past_present_future")
    await log_analytics_event(1820, "stars_guide_opened", meta="button")
    await log_analytics_event(1820, "post_purchase_upsell_shown", meta="full_reading")
    await log_analytics_event(1821, "inline_card_chosen", meta="1")
    await log_analytics_event(1821, "weekly_wrapped_generated", meta="2026-W50:7")

    await save_reading(
        user_id=1820,
        spread="year_2027",
        cards="The Star",
        interpretation="2027 forecast",
        paid=1,
    )
    await create_pair_reading(
        token="ab12cd34ef56",
        creator_id=1820,
        creator_name="Alice",
        mode="love",
        topic=None,
        language="ru",
        cards_a="Card 1: The Sun\nCard 2: The Star",
        card_files_a=["the_sun.jpg", "the_star.jpg"],
    )
    await complete_pair_reading(
        token="ab12cd34ef56",
        partner_id=1821,
        partner_name="Bob",
        cards_b="Card 1: The Moon\nCard 2: The Fool",
        card_files_b=["the_moon.jpg", "the_fool.jpg"],
        basic_result="Sync",
    )
    await create_gift_card(
        token="112233445566",
        sender_id=1820,
        sender_name="Alice",
        recipient_name="Bob",
        occasion="support",
        language="ru",
        card_name="The Sun",
        card_file="the_sun.jpg",
        message_text="Warmth",
        bonus_spreads=0,
        paid=0,
    )
    await claim_gift_card("112233445566", 1821)

    await save_card_checkin(1820, "2026-12-13", "The Star", "hit")
    await save_card_checkin(1821, "2026-12-13", "The Moon", "partial")

    growth = await get_growth_and_monetization_stats(days=None)
    assert growth["total_payments"] == 3
    assert growth["unique_payers"] == 2
    assert growth["repeat_payers"] == 1
    assert growth["stars_total"] == 337
    assert round(growth["aov_stars"], 1) == 112.3
    assert round(growth["arppu_stars"], 1) == 168.5
    assert growth["sku_breakdown"][0] == {"sku": "pack_3", "count": 1, "stars": 169}
    assert growth["teasers_shown"] == 1
    assert growth["stars_guide_views"] == 1
    assert growth["upsell_shown"] == 1
    assert growth["arcana2027_readings"] == 1
    assert growth["pair_created"] == 1 and growth["pair_completed"] == 1
    assert growth["gift_created"] == 1 and growth["gift_claimed"] == 1
    assert growth["inline_chosen"] == 1
    assert growth["weekly_generated"] == 1
    assert growth["checkin_total"] == 2 and growth["checkin_hits"] == 1
    assert growth["checkin_hit_rate"] == 0.5

    msg_fun = _make_user_msg(1, "/funnel all")
    await admin_funnel(msg_fun, CommandObject(prefix="/", command="funnel", args="all"))
    fun_text = msg_fun.answer.call_args.args[0]
    assert "💳 Монетизация и LTV:" in fun_text
    assert "AOV: 112.3★ · ARPPU: 168.5★" in fun_text
    assert "Повторных: 1 (50.0%)" in fun_text
    assert "pack_3: 1 шт. · 169★" in fun_text
    assert "🚀 Новые сценарии (вирал и удержание):" in fun_text
    assert "Парные: 1/1 завершено" in fun_text
    assert "Подарки: 1/1 открыто" in fun_text
    assert "Вечерний чек-ин (в точку): 1/2 (50.0%)" in fun_text
