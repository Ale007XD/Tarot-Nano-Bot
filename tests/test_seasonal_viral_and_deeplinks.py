"""Tests for Sprint 14: /arcana2027, pick_1..3 channel links, view_<hash8>, Story seal & Affiliate."""

from __future__ import annotations

import datetime
import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from PIL import Image

import bot.handlers as handlers_pkg
import bot.main as bot_main
from bot.database import (
    add_user,
    get_cached_pick_card,
    get_payment_by_charge_id,
    get_pending_arcana_2027,
    get_public_reading_by_hash_prefix,
    get_user,
    get_user_payments,
    save_reading,
)
from bot.handlers.admin import admin_link, admin_setprice
from bot.handlers.payment import process_pre_checkout_query, process_successful_payment
from bot.handlers.referral import invite
from bot.handlers.seasonal import (
    Arcana2027States,
    cmd_arcana_2027,
    handle_arcana_2027_buy,
    handle_arcana_2027_cancel,
    handle_arcana_2027_dob_input,
    handle_arcana_2027_start,
)
from bot.handlers.start import start
from bot.i18n import _TEXTS
from bot.keyboards import (
    pick_result_kb,
    public_view_kb,
    set_bot_username,
    share_after_payment_kb,
    share_kb,
    spread_picker_kb,
)
from bot.services.attribution import build_pick_links, build_view_link, parse_start_args
from bot.services.llm_client import llm_client
from bot.services.pricing import SUPPORTED_SKUS, get_price_stars
from bot.services.seasonal_viral import (
    YEAR_2027_SKU,
    draw_arcana_2027,
    draw_pick_card,
    draw_year_2027_spread,
    parse_birth_day_month,
    parse_year_2027_dob,
)
from bot.services.spreads import SPREAD_CLASSIC, SPREAD_YEAR_2027, spread_card_count
from bot.services.story_card import (
    STORY_HEIGHT,
    STORY_WIDTH,
    build_arcana_2027_story_async,
    render_card_of_day_story,
)
from bot.tools.tarot_tools import CARD_FILES, CARDS_DIR, FULL_DECK


def _make_fsm_state(storage: MemoryStorage, user_id: int) -> FSMContext:
    return FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=user_id, user_id=user_id),
    )


def _make_user_msg(
    user_id: int,
    text: str,
    *,
    username: str = "s14_user",
    lang: str = "ru",
) -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(id=user_id, username=username, language_code=lang)
    msg.text = text
    msg.bot = MagicMock()
    msg.bot.get_me = AsyncMock(return_value=MagicMock(username="tarot_test_bot"))
    msg.bot.send_invoice = AsyncMock()
    msg.answer = AsyncMock()
    msg.answer_photo = AsyncMock()
    msg.answer_media_group = AsyncMock()
    return msg


def _make_user_cb(
    user_id: int,
    data: str,
    *,
    username: str = "s14_cb",
    lang: str = "ru",
) -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(id=user_id, username=username, language_code=lang)
    cb.data = data
    cb.answer = AsyncMock()
    cb.bot = MagicMock()
    cb.bot.send_invoice = AsyncMock()
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    return cb


def test_sprint14_i18n_commands_pricing_and_keyboards() -> None:
    set_bot_username("destiny_test_bot")
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    assert "arcana2027" in [c.command for c in bot_main._USER_COMMANDS_RU]
    assert "arcana2027" in [c.command for c in bot_main._USER_COMMANDS_EN]
    assert "seasonal" in handlers_pkg.__all__

    assert YEAR_2027_SKU in SUPPORTED_SKUS
    assert get_price_stars(YEAR_2027_SKU) == 199
    assert spread_card_count(SPREAD_YEAR_2027) == 4

    picker = spread_picker_kb("ru", free_spreads=0)
    assert picker.inline_keyboard[0][0].callback_data == "spread:yes_no"
    assert picker.inline_keyboard[-1][0].callback_data == "shop:packs"
    picker_cbs = [btn.callback_data for row in picker.inline_keyboard for btn in row]
    assert "arcana2027:start" in picker_cbs

    # Share keyboards preserve exact backward compatibility when view_hash is omitted
    assert len(share_kb("ru", ref_user_id=101).inline_keyboard) == 1
    assert len(share_after_payment_kb("ru", ref_user_id=101).inline_keyboard) == 1

    sealed_kb = share_kb("ru", ref_user_id=101, view_hash="a7f3c912deadbeef")
    assert len(sealed_kb.inline_keyboard) == 2
    assert "view_a7f3c912" in (sealed_kb.inline_keyboard[1][0].url or "")

    assert len(pick_result_kb("ru", free_spreads=1).inline_keyboard) == 3
    assert len(public_view_kb("en").inline_keyboard) == 3

    built_pick = build_pick_links("@destiny_test_bot", "Taro Ch 1!")
    assert built_pick is not None
    camp, links = built_pick
    assert camp == "taro_ch_1"
    assert [slot for slot, _ in links] == [1, 2, 3]
    assert links[1][1] == "https://t.me/destiny_test_bot?start=pick_2_taro_ch_1"

    assert (
        build_view_link("@destiny_test_bot", "A7F3C912FFEE0011")
        == "https://t.me/destiny_test_bot?start=view_a7f3c912"
    )
    assert build_view_link("@destiny_test_bot", "short") is None


@pytest.mark.asyncio
async def test_seasonal_pure_functions_and_story_pngs(tmp_path: Path) -> None:
    assert parse_birth_day_month("14.03") == (14, 3)
    assert parse_birth_day_month("29/02") == (29, 2)
    assert parse_birth_day_month("05-11-1993") == (5, 11)
    assert parse_birth_day_month("31.02") is None
    assert parse_birth_day_month("not-a-date") is None
    assert parse_year_2027_dob("year2027:14.03:1700000000") == "14.03"
    assert parse_year_2027_dob("invalid:payload") is None

    arc1 = draw_arcana_2027("14.03", salt="TEST_SALT", lang="ru")
    arc2 = draw_arcana_2027("14.03", salt="TEST_SALT", lang="ru")
    assert arc1 == arc2
    assert 0 <= int(arc1["arcana_index"]) < 22
    assert (CARDS_DIR / str(arc1["card_file"])).exists()

    p1 = draw_pick_card(1, "ch_alpha", execution_date="2026-12-08", salt="S")
    p2 = draw_pick_card(2, "ch_alpha", execution_date="2026-12-08", salt="S")
    assert p1["seal_code"] != p2["seal_code"]
    assert 0 <= int(p1["card_index"]) < len(FULL_DECK)
    with pytest.raises(ValueError):
        draw_pick_card(4, "ch_alpha")

    spread_2027 = draw_year_2027_spread(int(arc1["arcana_index"]))
    indices = list(spread_2027["card_indices"])
    assert len(indices) == 4 and len(set(indices)) == 4
    assert int(arc1["arcana_index"]) not in indices
    assert all((CARDS_DIR / str(f)).exists() for f in spread_2027["card_files"])

    plain_cotd = render_card_of_day_story(
        card_name="Туз Кубков",
        interpretation="День открытого сердца.",
        card_file="cups01.jpg",
        lang="ru",
        execution_date="2026-12-08",
    )
    sealed_cotd = render_card_of_day_story(
        card_name="Туз Кубков",
        interpretation="День открытого сердца.",
        card_file="cups01.jpg",
        lang="ru",
        execution_date="2026-12-08",
        seal_code=str(arc1["seal_code"]),
    )
    assert sealed_cotd != plain_cotd
    with Image.open(io.BytesIO(sealed_cotd)) as im_seal:
        assert im_seal.size == (STORY_WIDTH, STORY_HEIGHT)
        assert im_seal.mode == "RGB"

    arcana_png = await build_arcana_2027_story_async(
        card_name=str(arc1["card_name"]),
        teaser="Время чётких решений и обновления целей.",
        card_file=str(arc1["card_file"]),
        dob_mmdd="14.03",
        seal_code=str(arc1["seal_code"]),
        lang="ru",
        bot_username="@destiny_test_bot",
    )
    assert arcana_png.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(arcana_png)) as im_arc:
        assert im_arc.size == (STORY_WIDTH, STORY_HEIGHT)

    # Fallback on missing asset directory still renders cleanly
    fallback_png = await build_arcana_2027_story_async(
        card_name="The Star",
        teaser=None,
        card_file=CARD_FILES[17],
        dob_mmdd="01.01",
        lang="en",
        cards_dir=tmp_path,
    )
    with Image.open(io.BytesIO(fallback_png)) as im_fb:
        assert im_fb.size == (STORY_WIDTH, STORY_HEIGHT)


@pytest.mark.asyncio
async def test_arcana_2027_fsm_caching_and_year_forecast_payment_lifecycle(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_bot_username("tarot_test_bot")

    # Dynamic pricing works for year_2027 too
    msg_set = _make_user_msg(1, "/setprice year_2027 149")
    await admin_setprice(
        msg_set, CommandObject(prefix="/", command="setprice", args="year_2027 149")
    )
    assert get_price_stars(YEAR_2027_SKU) == 149
    msg_reset = _make_user_msg(1, "/setprice year_2027 reset")
    await admin_setprice(
        msg_reset, CommandObject(prefix="/", command="setprice", args="year_2027 reset")
    )
    assert get_price_stars(YEAR_2027_SKU) == 199

    llm_calls = 0

    async def fake_chat(*args: Any, **kwargs: Any) -> Any:
        nonlocal llm_calls
        llm_calls += 1
        prompt = kwargs["messages"][-1].content
        if "4-Sphere Spread Cards" in prompt:
            return MagicMock(
                content=(
                    "✨ Ключевой Аркан года ведёт к смелой ясности.\n\n"
                    "❤️ Любовь и отношения: честный диалог укрепит доверие.\n\n"
                    "💼 Карьера и деньги: новый проект окупится к лету.\n\n"
                    "🌱 Внутренний рост: спокойная дисциплина.\n\n"
                    "🧭 Главный поворот 2027 года: выберите главное."
                )
            )
        return MagicMock(content="2027 год открывает окно осознанного роста и смелых шагов вперёд.")

    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_chat)

    storage = MemoryStorage()
    user_id = 1401
    state = _make_fsm_state(storage, user_id)

    # Cancel button flow works
    await handle_arcana_2027_start(_make_user_cb(user_id, "arcana2027:start"), state=state)
    assert await state.get_state() == Arcana2027States.waiting_for_dob.state
    await handle_arcana_2027_cancel(_make_user_cb(user_id, "arcana2027:cancel"), state=state)
    assert await state.get_state() is None

    # /arcana2027 prompts -> invalid date rejected -> valid DD.MM draws & caches poster
    await cmd_arcana_2027(
        _make_user_msg(user_id, "/arcana2027"),
        CommandObject(prefix="/", command="arcana2027", args=None),
        state=state,
    )
    assert await state.get_state() == Arcana2027States.waiting_for_dob.state

    bad_msg = _make_user_msg(user_id, "31.02")
    await handle_arcana_2027_dob_input(bad_msg, state=state)
    assert await state.get_state() == Arcana2027States.waiting_for_dob.state
    assert "ДД.ММ" in bad_msg.answer.call_args.args[0]

    ok_msg = _make_user_msg(user_id, "14.03.1995")
    await handle_arcana_2027_dob_input(ok_msg, state=state)
    assert await state.get_state() is None
    assert llm_calls == 1
    ok_msg.answer_photo.assert_awaited_once()
    photo_kwargs = ok_msg.answer_photo.call_args.kwargs
    assert isinstance(photo_kwargs["photo"], BufferedInputFile)
    reply_kb = photo_kwargs["reply_markup"]
    assert isinstance(reply_kb, InlineKeyboardMarkup)
    assert reply_kb.inline_keyboard[0][0].callback_data == "arcana2027:buy:14.03"
    assert await get_pending_arcana_2027(user_id) is not None

    # Repeated /arcana2027 14.03 hits SQLite cache with 0 extra LLM calls
    repeat_msg = _make_user_msg(user_id, "/arcana2027 14.03")
    await cmd_arcana_2027(
        repeat_msg,
        CommandObject(prefix="/", command="arcana2027", args="14.03"),
        state=state,
    )
    assert llm_calls == 1
    repeat_msg.answer_photo.assert_awaited_once()

    # Clicking buy opens Telegram Stars invoice for year_2027
    cb_buy = _make_user_cb(user_id, "arcana2027:buy:14.03")
    await handle_arcana_2027_buy(cb_buy)
    cb_buy.bot.send_invoice.assert_awaited_once()
    inv_kwargs = cb_buy.bot.send_invoice.call_args.kwargs
    assert inv_kwargs["currency"] == "XTR"
    assert inv_kwargs["prices"][0].amount == 199
    inv_payload = json.loads(inv_kwargs["payload"])
    assert inv_payload["sku"] == YEAR_2027_SKU

    pq = MagicMock()
    pq.invoice_payload = inv_kwargs["payload"]
    pq.from_user = MagicMock(id=user_id)
    pq.total_amount = 199
    pq.currency = "XTR"
    pq.answer = AsyncMock()
    await process_pre_checkout_query(pq)
    pq.answer.assert_awaited_once_with(ok=True)

    # Payment fulfillment: LLM error triggers auto-compensation (+1 free spread)
    async def failing_chat(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("transient upstream outage")

    monkeypatch.setattr(llm_client, "chat_with_fallback", failing_chat)
    fail_pay_msg = _make_user_msg(user_id, "")
    fail_pay_msg.successful_payment = MagicMock(
        invoice_payload=inv_kwargs["payload"],
        telegram_payment_charge_id="tg_2027_fail_1",
        total_amount=199,
        currency="XTR",
    )
    await process_successful_payment(fail_pay_msg)
    u_after_fail = await get_user(user_id)
    assert u_after_fail is not None and u_after_fail[3] == 2  # 1 initial + 1 compensated
    payments_list = await get_user_payments(user_id, limit=5)
    assert payments_list[0]["status"] == "compensated"

    # Successful payment fulfillment delivers 5-card media group + forecast + Deck Seal
    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_chat)
    ok_pay_msg = _make_user_msg(user_id, "")
    ok_pay_msg.successful_payment = MagicMock(
        invoice_payload=inv_kwargs["payload"],
        telegram_payment_charge_id="tg_2027_ok_1",
        total_amount=199,
        currency="XTR",
    )
    await process_successful_payment(ok_pay_msg)
    ok_pay_msg.answer_media_group.assert_awaited_once()
    media_items = ok_pay_msg.answer_media_group.call_args.kwargs["media"]
    assert len(media_items) == 5  # Anchor Major Arcana + 4 spheres
    ok_pay_msg.answer.assert_awaited_once()
    delivered_text = ok_pay_msg.answer.call_args.args[0]
    assert "Печать честной колоды:" in delivered_text
    delivered_kb = ok_pay_msg.answer.call_args.kwargs["reply_markup"]
    assert isinstance(delivered_kb, InlineKeyboardMarkup)
    assert "view_" in (delivered_kb.inline_keyboard[-1][0].url or "")
    assert await get_pending_arcana_2027(user_id) is None

    completed_p = await get_payment_by_charge_id("tg_2027_ok_1")
    assert completed_p is not None
    assert completed_p["status"] == "completed"
    assert completed_p["amount_stars"] == 199
    assert completed_p["sku"] == YEAR_2027_SKU

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name FROM analytics_events WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        )
        events = [str(r[0]) for r in await cur.fetchall()]
    assert "arcana_2027_drawn" in events
    assert "year_2027_completed" in events


@pytest.mark.asyncio
async def test_start_pick_cards_public_view_admin_pick_links_and_invite(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_bot_username("tarot_test_bot")

    # /link pick <tag> generates 3 channel interactive links
    link_msg = _make_user_msg(1, "/link pick channel_dec")
    await admin_link(link_msg, CommandObject(prefix="/", command="link", args="pick channel_dec"))
    link_out = link_msg.answer.call_args.args[0]
    assert "start=pick_1_channel_dec" in link_out
    assert "start=pick_2_channel_dec" in link_out
    assert "start=pick_3_channel_dec" in link_out

    # Attribution parser handles pick_ and view_ cleanly
    parsed_pick = parse_start_args("pick_2_channel_dec", 1402)
    assert parsed_pick.pick_slot == 2
    assert parsed_pick.pick_campaign == "channel_dec"
    assert parsed_pick.source == "pick_channel_dec"

    parsed_view = parse_start_args("view_DeadBeef", 1404)
    assert parsed_view.view_hash == "deadbeef"
    assert parsed_view.source == "share_view"

    llm_calls = 0

    async def fake_pick_chat(*args: Any, **kwargs: Any) -> Any:
        nonlocal llm_calls
        llm_calls += 1
        return MagicMock(content="✨ Сигнал карты ясен.\n\n🧭 Шаг: доведите важное дело до конца.")

    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_pick_chat)

    # First user hits pick_2 -> calls LLM & populates cache
    msg_u1 = _make_user_msg(1402, "/start pick_2_channel_dec", lang="ru")
    await start(msg_u1, CommandObject(prefix="/", command="start", args="pick_2_channel_dec"))
    assert llm_calls == 1
    msg_u1.answer_photo.assert_awaited_once()
    today = datetime.date.today().isoformat()
    assert await get_cached_pick_card("channel_dec", 2, today, "ru") is not None

    # Second user hits same pick_2 -> served from cache without LLM call
    msg_u2 = _make_user_msg(1403, "/start pick_2_channel_dec", lang="ru")
    await start(msg_u2, CommandObject(prefix="/", command="start", args="pick_2_channel_dec"))
    assert llm_calls == 1
    msg_u2.answer_photo.assert_awaited_once()

    # Privacy-safe public verified reading view (?start=view_<hash8>)
    await add_user(1400, "author", language="ru")
    secret_hash = "deadbeef99887766554433221100aabbccddeeff0011223344556677889900aa"
    await save_reading(
        user_id=1400,
        spread=SPREAD_CLASSIC,
        cards="Past: The Fool\nPresent: The Star\nFuture: The Sun",
        interpretation="PRIVATE_SECRET_TEXT about personal breakup should never leak.",
        paid=1,
        trace_hash=secret_hash,
    )
    pub_rec = await get_public_reading_by_hash_prefix("deadbeef")
    assert pub_rec is not None and "user_id" not in pub_rec and "interpretation" not in pub_rec
    assert await get_public_reading_by_hash_prefix("'; DROP TABLE readings;--") is None

    viewer_msg = _make_user_msg(1404, "/start view_deadbeef", lang="ru")
    await start(viewer_msg, CommandObject(prefix="/", command="start", args="view_deadbeef"))
    viewer_out = viewer_msg.answer.call_args.args[0]
    assert "#DEADBEEF" in viewer_out
    assert "Present: The Star" in viewer_out
    assert "PRIVATE_SECRET_TEXT" not in viewer_out

    miss_view_msg = _make_user_msg(1405, "/start view_cafebabe", lang="ru")
    await start(miss_view_msg, CommandObject(prefix="/", command="start", args="view_cafebabe"))
    assert "не найден" in miss_view_msg.answer.call_args.args[0]

    # /invite includes existing referral stats + Ambassador Telegram Affiliate reminder
    inv_msg = _make_user_msg(1402, "/invite", lang="ru")
    await invite(inv_msg)
    inv_out = inv_msg.answer.call_args.args[0]
    assert "приглашено 0" in inv_out
    assert "активировано 0" in inv_out
    assert "Telegram Affiliate" in inv_out

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name FROM analytics_events WHERE user_id IN (1402, 1404) ORDER BY id ASC"
        )
        ev_names = [str(r[0]) for r in await cur.fetchall()]
    assert "pick_card_opened" in ev_names
    assert "public_view_opened" in ev_names
