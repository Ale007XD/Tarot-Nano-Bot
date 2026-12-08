"""Tests for Point 8: additional spread formats, multi-SKU pricing, UI flows & VM execution."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from nano_vm.validator import IssueSeverity, ProgramValidator

import bot.config as bot_config
import bot.main as bot_main
import bot.services.llm_client as llm_module
from bot.database import (
    add_user,
    get_pending_reading_context,
    get_user,
    get_user_readings,
    save_pending_question,
    save_reading,
)
from bot.handlers.admin import admin_price, admin_setprice
from bot.handlers.history import cmd_history
from bot.handlers.payment import OrderPayload, process_successful_payment
from bot.handlers.showcase import cmd_trace
from bot.handlers.tarot import (
    TarotReadingStates,
    cmd_spreads,
    handle_custom_question_input,
    handle_spread_selection,
    handle_spread_skip_question,
)
from bot.i18n import _TEXTS
from bot.keyboards import paywall_kb, spread_picker_kb, topic_picker_kb
from bot.programs.spread_reading import SPREAD_READING
from bot.services.llm_client import MultiProviderLLMClient
from bot.services.payment_service import create_reading_invoice
from bot.services.pricing import clear_price_cache, get_price_stars
from bot.services.spreads import (
    SPREAD_CHOICE,
    SPREAD_CLASSIC,
    SPREAD_LOVE_DEEP,
    SPREAD_YES_NO,
    spread_card_count,
    spread_display_name,
)
from bot.tools.tarot_tools import CARD_FILES, draw_custom_spread
from tests.conftest import make_litellm_response


@pytest.fixture(autouse=True)
def _reset_pricing() -> Iterator[None]:
    clear_price_cache()
    yield
    clear_price_cache()


def _make_fsm_state(storage: MemoryStorage, user_id: int) -> FSMContext:
    return FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=user_id, user_id=user_id),
    )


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
    msg.bot = AsyncMock()
    msg.answer = AsyncMock()
    msg.answer_photo = AsyncMock()
    msg.answer_media_group = AsyncMock()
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
    cb.bot = AsyncMock()
    cb.message = _make_user_msg(user_id, lang=lang, username=username)
    cb.answer = AsyncMock()
    return cb


def test_spread_reading_program_and_draw_custom_spread() -> None:
    result = ProgramValidator(SPREAD_READING).validate()
    errors = [i for i in result.issues if i.severity == IssueSeverity.ERROR]
    assert errors == []
    assert result.is_valid()

    yn = draw_custom_spread(SPREAD_YES_NO)
    assert yn["card_count"] == 1
    assert "Direct Answer:" in str(yn["cards_text"])
    yn_files = yn["card_files"]
    assert isinstance(yn_files, list)
    assert len(yn_files) == 1
    assert str(yn_files[0]) in CARD_FILES

    choice = draw_custom_spread(SPREAD_CHOICE)
    assert choice["card_count"] == 3
    choice_indices = choice["card_indices"]
    assert isinstance(choice_indices, list)
    assert len(set(choice_indices)) == 3
    assert "Option A:" in str(choice["cards_text"])
    assert "Option B:" in str(choice["cards_text"])
    assert "Hidden Factor:" in str(choice["cards_text"])

    love = draw_custom_spread(SPREAD_LOVE_DEEP)
    assert love["card_count"] == 5
    love_indices = love["card_indices"]
    assert isinstance(love_indices, list)
    assert len(set(love_indices)) == 5
    for pos in (
        "Your Feelings:",
        "Their Feelings:",
        "The Bond:",
        "Main Obstacle:",
        "Near Outlook:",
    ):
        assert pos in str(love["cards_text"])

    assert spread_card_count(SPREAD_YES_NO) == 1
    assert spread_card_count(SPREAD_CHOICE) == 3
    assert spread_card_count(SPREAD_LOVE_DEEP) == 5
    assert "Да / Нет" in spread_display_name(SPREAD_YES_NO, "ru")
    assert "Deep Love" in spread_display_name(SPREAD_LOVE_DEEP, "en")


@pytest.mark.asyncio
async def test_multi_sku_pricing_admin_and_localized_invoices(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bot_config, "READING_PRICE_STARS", 69)
    monkeypatch.setattr(bot_config, "YES_NO_PRICE_STARS", 29)
    monkeypatch.setattr(bot_config, "CHOICE_PRICE_STARS", 69)
    monkeypatch.setattr(bot_config, "LOVE_DEEP_PRICE_STARS", 119)

    assert get_price_stars("full_reading") == 69
    assert get_price_stars("yes_no") == 29
    assert get_price_stars("choice_ab") == 69
    assert get_price_stars("love_deep") == 119

    msg_price = MagicMock()
    msg_price.answer = AsyncMock()
    await admin_price(msg_price)
    price_text = msg_price.answer.call_args.args[0]
    for sku in ("full_reading", "yes_no", "choice_ab", "love_deep"):
        assert sku in price_text

    msg_set_yn = MagicMock()
    msg_set_yn.answer = AsyncMock()
    await admin_setprice(
        msg_set_yn, CommandObject(prefix="/", command="setprice", args="yes_no 25")
    )
    assert get_price_stars("yes_no") == 25

    msg_set_love = MagicMock()
    msg_set_love.answer = AsyncMock()
    await admin_setprice(
        msg_set_love, CommandObject(prefix="/", command="setprice", args="love_deep 99")
    )
    assert get_price_stars("love_deep") == 99

    msg_reset_love = MagicMock()
    msg_reset_love.answer = AsyncMock()
    await admin_setprice(
        msg_reset_love, CommandObject(prefix="/", command="setprice", args="love_deep reset")
    )
    assert get_price_stars("love_deep") == 119

    bot = MagicMock()
    bot.send_invoice = AsyncMock()
    for sku_name, expected_price in [("yes_no", 25), ("choice_ab", 69), ("love_deep", 119)]:
        for lang_code in ("ru", "en"):
            bot.send_invoice.reset_mock()
            await create_reading_invoice(
                bot,
                user_id=801,
                execution_id=f"exec-{sku_name}-{lang_code}",
                lang=lang_code,
                sku=sku_name,
            )
            kw = bot.send_invoice.call_args.kwargs
            title = kw["title"]
            assert len(title) <= 32, f"Title too long ({len(title)}): {title!r}"
            assert len(title.encode("utf-16-le")) // 2 <= 32, f"UTF-16 too long: {title!r}"
            assert kw["prices"][0].amount == expected_price
            assert json.loads(kw["payload"])["sku"] == sku_name

    bot.send_invoice.reset_mock()
    await create_reading_invoice(bot, user_id=801, execution_id="exec-yn", lang="ru", sku="yes_no")
    kw_yn = bot.send_invoice.call_args.kwargs
    assert "Да / Нет" in kw_yn["title"]

    bot.send_invoice.reset_mock()
    await create_reading_invoice(
        bot, user_id=801, execution_id="exec-ld", lang="en", sku="love_deep"
    )
    kw_ld = bot.send_invoice.call_args.kwargs
    assert "Deep Love" in kw_ld["title"]


@pytest.mark.asyncio
async def test_spreads_menu_yes_no_free_and_choice_skip_flows(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-p8-key-1111", persist=False, check_health=False
    )
    captured_prompts: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured_prompts.append(kwargs["messages"][-1]["content"])
        return make_litellm_response(content="⚡ Чёткий ответ карт.", model=kwargs["model"])

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    # Keyboards expose spread catalog
    paywall = paywall_kb("ru", free_spreads=0)
    assert paywall.inline_keyboard[1][0].callback_data == "spread:menu"
    topics = topic_picker_kb("ru")
    assert topics.inline_keyboard[-1][0].callback_data == "spread:menu"

    picker = spread_picker_kb("ru", free_spreads=2)
    btn_map = {row[0].callback_data: row[0].text for row in picker.inline_keyboard}
    assert "Бесплатно" in btn_map["spread:yes_no"]
    assert "Бесплатно" in btn_map["spread:choice_ab"]
    assert "119★" in btn_map["spread:love_deep"]  # love_deep never consumes free_spreads

    storage = MemoryStorage()

    # 1) /spreads -> spread:yes_no -> custom question -> runs 1-card YES_NO using 1 free spread
    await add_user(802, "yesno_user")  # default free_spreads == 1
    state_802 = _make_fsm_state(storage, 802)

    msg_cmd = _make_user_msg(802, "/spreads")
    await cmd_spreads(msg_cmd, state=state_802)
    assert (
        msg_cmd.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
        == "spread:yes_no"
    )

    cb_yn = _make_user_cb(802, "spread:yes_no")
    await handle_spread_selection(cb_yn, state=state_802)
    assert await state_802.get_state() == TarotReadingStates.waiting_for_question.state
    assert (await state_802.get_data())["spread_type"] == SPREAD_YES_NO

    msg_q = _make_user_msg(802, "Принимать ли это предложение о работе?")
    await handle_custom_question_input(msg_q, state=state_802)
    assert await state_802.get_state() is None
    assert len(captured_prompts) == 1
    assert "Принимать ли это предложение о работе?" in captured_prompts[0]
    assert "Direct Answer:" in captured_prompts[0]

    user_802 = await get_user(802)
    assert user_802 is not None and user_802[3] == 0
    readings_802 = await get_user_readings(802)
    assert len(readings_802) == 1
    assert readings_802[0][1] == SPREAD_YES_NO

    # 2) spread:choice_ab -> spread_go:choice_ab (skip question) runs 3-card CHOICE_AB
    await add_user(803, "choice_user")
    state_803 = _make_fsm_state(storage, 803)
    cb_skip = _make_user_cb(803, "spread_go:choice_ab")
    await handle_spread_skip_question(cb_skip, state=state_803)
    assert len(captured_prompts) == 2
    assert "Option A:" in captured_prompts[1]
    assert "Option B:" in captured_prompts[1]
    assert "Hidden Factor:" in captured_prompts[1]
    readings_803 = await get_user_readings(803)
    assert readings_803[0][1] == SPREAD_CHOICE


@pytest.mark.asyncio
async def test_love_deep_paid_only_and_payment_resume_preserves_spread(
    isolated_db: str,
    clean_global_llm_client: MultiProviderLLMClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await clean_global_llm_client.reload_provider(
        "groq", "gsk-p8-key-2222", persist=False, check_health=False
    )
    captured_prompts: list[str] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured_prompts.append(kwargs["messages"][-1]["content"])
        return make_litellm_response(content="❤️ Глубокий разбор отношений.", model=kwargs["model"])

    monkeypatch.setattr(llm_module, "acompletion", fake_acompletion)

    # Give user 2 free spreads — love_deep MUST STILL trigger 119★ Stars invoice
    await add_user(804, "love_payer")
    from bot.database import increment_free_spreads

    await increment_free_spreads(804, 1)  # free_spreads == 2

    storage = MemoryStorage()
    state_804 = _make_fsm_state(storage, 804)
    cb_love = _make_user_cb(804, "spread:love_deep")
    await handle_spread_selection(cb_love, state=state_804)
    assert (await state_804.get_data())["spread_type"] == SPREAD_LOVE_DEEP

    msg_q = _make_user_msg(804, "Что мешает нашему сближению?")
    with patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()) as mock_inv:
        await handle_custom_question_input(msg_q, state=state_804)
        mock_inv.assert_awaited_once()
        assert mock_inv.call_args.kwargs.get("sku") == "love_deep"

    assert len(captured_prompts) == 0
    assert await get_pending_reading_context(804) == (
        "custom",
        "Что мешает нашему сближению?",
        SPREAD_LOVE_DEEP,
    )

    pay_msg = _make_user_msg(804)
    pay_msg.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=804,
            execution_id="exec-love-paid",
            amount=119,
            sku="love_deep",
        ).model_dump_json(),
        telegram_payment_charge_id="chg_love_001",
        total_amount=119,
        currency="XTR",
    )
    await process_successful_payment(pay_msg)

    assert len(captured_prompts) == 1
    assert "Что мешает нашему сближению?" in captured_prompts[0]
    assert "Your Feelings:" in captured_prompts[0]
    assert "Near Outlook:" in captured_prompts[0]

    readings_804 = await get_user_readings(804)
    assert len(readings_804) == 1
    assert readings_804[0][1] == SPREAD_LOVE_DEEP
    assert readings_804[0][4] == 1  # paid == 1

    # Free balance remained untouched (2)
    user_804 = await get_user(804)
    assert user_804 is not None and user_804[3] == 2

    # Paying a 69★ full_reading invoice while pending_questions holds love_deep must NOT upgrade spread
    await save_pending_question(
        804,
        "custom",
        "Секретный вопрос про любовь",
        spread_type=SPREAD_LOVE_DEEP,
    )
    pay_classic = _make_user_msg(804)
    pay_classic.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=804,
            execution_id="exec-classic-paid",
            amount=69,
            sku="full_reading",
        ).model_dump_json(),
        telegram_payment_charge_id="chg_classic_002",
        total_amount=69,
        currency="XTR",
    )
    await process_successful_payment(pay_classic)

    assert len(captured_prompts) == 2
    assert "Секретный вопрос про любовь" not in captured_prompts[1]
    assert "Your Feelings:" not in captured_prompts[1]
    assert "Past:" in captured_prompts[1]
    readings_after = await get_user_readings(804)
    assert len(readings_after) == 2
    assert {r[1] for r in readings_after} == {SPREAD_LOVE_DEEP, SPREAD_CLASSIC}


@pytest.mark.asyncio
async def test_history_trace_menu_and_clean_markdown(isolated_db: str) -> None:
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    assert "spreads" in [c.command for c in bot_main._USER_COMMANDS_RU]
    assert "spreads" in [c.command for c in bot_main._USER_COMMANDS_EN]

    await add_user(805, "hist_user")
    await save_reading(
        805,
        SPREAD_YES_NO,
        "Direct Answer: The Sun",
        "Yes!",
        paid=0,
        execution_id="e1",
        trace_hash="hashyn1111111111",
    )
    await save_reading(
        805,
        SPREAD_CLASSIC,
        "Past/Present/Future",
        "Classic",
        paid=0,
        execution_id="e2",
        trace_hash="hashcl2222222222",
    )
    await save_reading(
        805,
        SPREAD_LOVE_DEEP,
        "5 cards",
        "Love",
        paid=1,
        execution_id="e3",
        trace_hash="hashld3333333333",
    )

    msg_hist = _make_user_msg(805, "/history", lang="ru")
    await cmd_history(msg_hist)
    hist_text = msg_hist.answer.call_args.args[0]
    assert "Да / Нет (1 карта)" in hist_text
    assert "Глубокий разбор любви (5 карт)" in hist_text

    for trace_hash, expected_ru in [
        ("hashyn1111111111", "1 карта вытянута"),
        ("hashcl2222222222", "3 карты вытянуты"),
        ("hashld3333333333", "5 карт вытянуты"),
    ]:
        msg_tr = _make_user_msg(805, f"/trace {trace_hash}", lang="ru")
        await cmd_trace(msg_tr, CommandObject(prefix="/", command="trace", args=trace_hash))
        assert expected_ru in msg_tr.answer.call_args.args[0]
