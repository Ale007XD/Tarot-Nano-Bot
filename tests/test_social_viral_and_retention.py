"""Tests for Sprint 15: Pair Reading, Gift Cards, Two-Sided Referral, Day-3 Clarifier,
Evening Check-in, 48h Re-engagement, 7-Day Weekly Tarot Wrapped, and Value-First Teaser."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup
from PIL import Image

import bot.config as bot_config
import bot.database as db_module
import bot.handlers as handlers_pkg
import bot.main as bot_main
from bot.database import (
    add_user,
    get_card_checkin,
    get_gift_card,
    get_pair_reading,
    get_payment_by_charge_id,
    get_user,
    get_user_free_followups,
    get_user_reminder,
    increment_free_followups,
    init_db,
    record_daily_draw_streak,
    save_card_of_day_cache,
    save_reading,
    upsert_user_reminder,
)
from bot.handlers.followup import (
    FollowupStates,
    handle_followup_ask,
    handle_followup_go,
    handle_followup_question_input,
)
from bot.handlers.payment import OrderPayload, process_successful_payment
from bot.handlers.reminder import handle_evening_checkin
from bot.handlers.social import (
    PairStates,
    cmd_gift,
    cmd_pair,
    cmd_weekly,
    handle_gift_buy_cert,
    handle_gift_occasion,
    handle_gift_recipient_input,
    handle_pair_deep_buy,
    handle_pair_join,
    handle_pair_mode,
    handle_pair_topic_input,
    handle_weekly_open,
)
from bot.handlers.start import start as cmd_start
from bot.handlers.tarot import draw, full_reading, handle_topic_selection
from bot.i18n import _TEXTS, t
from bot.keyboards import (
    followup_question_kb,
    paywall_kb,
    set_bot_username,
    spread_picker_kb,
)
from bot.services.attribution import build_gift_link, build_pair_link, parse_start_args
from bot.services.llm_client import llm_client
from bot.services.pricing import SUPPORTED_SKUS, get_price_stars
from bot.services.reminder_scheduler import run_evening_checkin_tick, run_reengagement_tick
from bot.services.social_viral import GIFT_SPREAD_SKU, PAIR_DEEP_SKU
from bot.services.story_card import STORY_HEIGHT, STORY_WIDTH


def _make_fsm_state(storage: MemoryStorage, user_id: int) -> FSMContext:
    return FSMContext(
        storage=storage,
        key=StorageKey(bot_id=999, chat_id=user_id, user_id=user_id),
    )


def _make_user_msg(
    user_id: int,
    text: str = "",
    *,
    lang: str = "ru",
    first_name: str | None = None,
    username: str | None = None,
) -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(
        id=user_id,
        first_name=first_name or f"User{user_id}",
        username=username or f"user_{user_id}",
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


def _make_user_cb(
    user_id: int,
    data: str,
    *,
    lang: str = "ru",
    first_name: str | None = None,
    username: str | None = None,
) -> MagicMock:
    cb = MagicMock()
    cb.from_user = MagicMock(
        id=user_id,
        first_name=first_name or f"User{user_id}",
        username=username or f"user_{user_id}",
        language_code=lang,
    )
    cb.data = data
    cb.message = _make_user_msg(user_id, lang=lang, first_name=first_name, username=username)
    cb.bot = cb.message.bot
    cb.answer = AsyncMock()
    return cb


def _make_card_trace(
    card_name: str = "The Sun",
    card_file: str = "the_sun.jpg",
    interpretation: str = "Ясный знак для спокойного шага вперёд.",
) -> MagicMock:
    draw_step = MagicMock()
    draw_step.step_id = "draw_card"
    draw_step.id = "draw_card"
    draw_step.output = {"card_name": card_name, "card_file": card_file}

    llm_step = MagicMock()
    llm_step.step_id = "llm_interpret"
    llm_step.id = "llm_interpret"
    llm_step.output = interpretation

    trace = MagicMock()
    trace.trace_id = f"tid-{card_name.lower().replace(' ', '-')}"
    trace.status = "SUCCESS"
    trace.steps = [draw_step, llm_step]
    return trace


def _extract_delivered_payload(message_mock: MagicMock) -> tuple[str, Any]:
    if message_mock.answer_photo.await_args is not None:
        kwargs = message_mock.answer_photo.await_args.kwargs
        caption = kwargs.get("caption")
        markup = kwargs.get("reply_markup")
        if caption is not None and markup is not None:
            return str(caption), markup
    if message_mock.answer.await_args is not None:
        args = message_mock.answer.await_args.args
        kwargs = message_mock.answer.await_args.kwargs
        return str(args[0]), kwargs.get("reply_markup")
    raise AssertionError("Neither answer_photo nor answer recorded a markup response")


# ---------------------------------------------------------------------------
# 1. Static / Config / i18n / Keyboards / Commands
# ---------------------------------------------------------------------------


def test_sprint15_i18n_commands_pricing_and_keyboards() -> None:
    set_bot_username("destiny_test_bot")
    assert set(_TEXTS["en"].keys()) == set(_TEXTS["ru"].keys())
    for lang_code in ("en", "ru"):
        for key, text in _TEXTS[lang_code].items():
            assert "**" not in text, f"Broken ** markdown in _TEXTS[{lang_code!r}][{key!r}]"

    ru_cmds = [c.command for c in bot_main._USER_COMMANDS_RU]
    en_cmds = [c.command for c in bot_main._USER_COMMANDS_EN]
    for cmd in ("pair", "gift", "weekly"):
        assert cmd in ru_cmds
        assert cmd in en_cmds
    assert "social" in handlers_pkg.__all__

    assert PAIR_DEEP_SKU in SUPPORTED_SKUS
    assert GIFT_SPREAD_SKU in SUPPORTED_SKUS
    assert get_price_stars(PAIR_DEEP_SKU) == 99
    assert get_price_stars(GIFT_SPREAD_SKU) == 69

    picker = spread_picker_kb("ru", free_spreads=0)
    assert picker.inline_keyboard[0][0].callback_data == "spread:yes_no"
    assert picker.inline_keyboard[-1][0].callback_data == "shop:packs"
    picker_cbs = [btn.callback_data for row in picker.inline_keyboard for btn in row]
    assert "pair:start" in picker_cbs
    assert "gift:start" in picker_cbs

    # Backward-compatible keyboard row counts when optional kwargs are omitted
    assert len(paywall_kb("ru", free_spreads=0).inline_keyboard) == 2
    weekly_pw = paywall_kb("ru", free_spreads=0, show_weekly_cta=True)
    weekly_cbs = [btn.callback_data for row in weekly_pw.inline_keyboard for btn in row]
    assert "weekly:open" in weekly_cbs

    fu_paid_kb = followup_question_kb(42, "ru", price_stars=25)
    assert "25" in fu_paid_kb.inline_keyboard[0][0].text
    fu_free_kb = followup_question_kb(42, "ru", price_stars=25, free_followups=1)
    assert "бесплат" in fu_free_kb.inline_keyboard[0][0].text.lower()


# ---------------------------------------------------------------------------
# 2. Deep-Link Parser + Idempotent Legacy DB Migration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sprint15_deeplink_parser_and_legacy_db_migration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p_pair = parse_start_args("pair_A1B2C3D4E5F6", 55)
    assert p_pair.pair_token == "a1b2c3d4e5f6"
    assert p_pair.source == "pair"
    assert p_pair.gift_token is None

    p_gift = parse_start_args("gift_001122334455", 55)
    assert p_gift.gift_token == "001122334455"
    assert p_gift.source == "gift"
    assert p_gift.pair_token is None

    assert parse_start_args("pair_bad!", 55).pair_token is None
    assert parse_start_args("gift_short", 55).gift_token is None
    assert build_pair_link("@destiny_test_bot", "a1b2c3d4") == (
        "https://t.me/destiny_test_bot?start=pair_a1b2c3d4"
    )
    assert build_gift_link("@destiny_test_bot", "00112233") == (
        "https://t.me/destiny_test_bot?start=gift_00112233"
    )

    legacy_db = str(tmp_path / "legacy_v1.db")
    async with aiosqlite.connect(legacy_db) as db:
        await db.execute(
            """
            CREATE TABLE users(
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                referrer_id INTEGER,
                free_spreads INTEGER DEFAULT 1
            )
            """
        )
        await db.execute(
            "INSERT INTO users(user_id, username, free_spreads) VALUES(501, 'legacy_u', 1)"
        )
        await db.commit()

    monkeypatch.setattr(db_module, "DB_PATH", legacy_db)
    await init_db()
    await init_db()

    async with aiosqlite.connect(legacy_db) as db:
        cur_u = await db.execute("PRAGMA table_info(users)")
        user_cols = {str(r[1]) for r in await cur_u.fetchall()}
        cur_r = await db.execute("PRAGMA table_info(user_reminders)")
        rem_cols = {str(r[1]) for r in await cur_r.fetchall()}
        cur_t = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {str(r[0]) for r in await cur_t.fetchall()}

    assert "free_followups" in user_cols
    assert {"last_checkin_date", "last_reengage_ts"}.issubset(rem_cols)
    for tbl in (
        "pair_readings",
        "gift_cards",
        "pending_gifts",
        "card_checkins",
        "weekly_wrapped_cache",
    ):
        assert tbl in tables


# ---------------------------------------------------------------------------
# 3. Dual-Player Pair Reading ("Mirror of Bond") + 99★ Deep Unlock
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dual_player_pair_reading_and_deep_stars_unlock(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_bot_username("destiny_test_bot")
    storage = MemoryStorage()

    async def fake_chat(*args: Any, **kwargs: Any) -> Any:
        prompt = kwargs["messages"][-1].content
        if "Participant 1" in prompt:
            return MagicMock(content="Ваши первые две карты отражают открытый запрос на диалог.")
        if "PREMIUM" in prompt:
            if getattr(fake_chat, "fail_deep", False):
                raise RuntimeError("transient deep pair error")
            return MagicMock(
                content=(
                    "💭 Алиса — чёткие границы.\n\n"
                    "💞 Борис — искренний интерес.\n\n"
                    "⚠️ Риски 3 месяцев — спешка.\n\n"
                    "🌱 План — говорить прямо."
                )
            )
        return MagicMock(
            content=(
                "✨ Сильная сторона — честный интерес.\n\n"
                "🪞 Слепая зона — догадки.\n\n"
                "🧭 Общий совет — задайте вопрос прямо."
            )
        )

    fake_chat.fail_deep = False  # type: ignore[attr-defined]
    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_chat)

    creator_id = 1501
    partner_id = 1502
    await add_user(creator_id, "alice", language="ru")
    await add_user(partner_id, "boris", language="ru")

    state_a = _make_fsm_state(storage, creator_id)
    msg_pair = _make_user_msg(creator_id, "/pair", first_name="Алиса")
    await cmd_pair(msg_pair, state=state_a)
    assert msg_pair.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == (
        "pair:mode:love"
    )

    cb_mode = _make_user_cb(creator_id, "pair:mode:love", first_name="Алиса")
    await handle_pair_mode(cb_mode, state=state_a)
    assert await state_a.get_state() == PairStates.waiting_for_topic

    msg_topic = _make_user_msg(creator_id, "Куда движется наше общение?", first_name="Алиса")
    await handle_pair_topic_input(msg_topic, state=state_a)
    assert await state_a.get_state() is None
    msg_topic.answer_media_group.assert_awaited_once()

    share_kb_a = msg_topic.answer.call_args.kwargs["reply_markup"]
    share_url = share_kb_a.inline_keyboard[0][0].url or ""
    assert "pair_" in share_url
    token = share_url.split("pair_", 1)[1].split("&", 1)[0]

    pair_row = await get_pair_reading(token)
    assert pair_row is not None and pair_row["status"] == "waiting"

    # Creator opening own invite link cannot join as Partner 2
    msg_self = _make_user_msg(creator_id, f"/start pair_{token}", first_name="Алиса")
    await cmd_start(msg_self, CommandObject(prefix="/", command="start", args=f"pair_{token}"))
    assert "ждёт второго участника" in msg_self.answer.call_args.args[0]

    # Partner 2 opens deep link & draws 2 non-overlapping cards -> synthesis sent to BOTH
    msg_join_link = _make_user_msg(partner_id, f"/start pair_{token}", first_name="Борис")
    await cmd_start(msg_join_link, CommandObject(prefix="/", command="start", args=f"pair_{token}"))
    join_kb = msg_join_link.answer.call_args.kwargs["reply_markup"]
    assert join_kb.inline_keyboard[0][0].callback_data == f"pair:join:{token}"

    cb_join = _make_user_cb(partner_id, f"pair:join:{token}", first_name="Борис")
    await handle_pair_join(cb_join)
    cb_join.message.answer_media_group.assert_awaited_once()
    cb_join.message.answer.assert_awaited_once()
    cb_join.bot.send_message.assert_awaited_once()
    assert cb_join.bot.send_message.call_args.args[0] == creator_id

    completed_row = await get_pair_reading(token)
    assert completed_row is not None and completed_row["status"] == "completed"
    cards_a_set = {
        line.split(": ", 1)[1].removesuffix(" (Reversed)")
        for line in str(completed_row["cards_a"]).splitlines()
    }
    cards_b_set = {
        line.split(": ", 1)[1].removesuffix(" (Reversed)")
        for line in str(completed_row["cards_b"]).splitlines()
    }
    assert cards_a_set.isdisjoint(cards_b_set)

    # Partner taps 99★ deep unlock -> invoice sent
    cb_deep = _make_user_cb(partner_id, f"pair:deep:{token}", first_name="Борис")
    await handle_pair_deep_buy(cb_deep)
    cb_deep.bot.send_invoice.assert_awaited_once()
    inv_payload = json.loads(cb_deep.bot.send_invoice.call_args.kwargs["payload"])
    assert inv_payload["sku"] == PAIR_DEEP_SKU and inv_payload["amount"] == 99

    # LLM failure on paid deep pair -> auto-compensates +1 free_spreads
    fake_chat.fail_deep = True  # type: ignore[attr-defined]
    pay_fail = _make_user_msg(partner_id, first_name="Борис")
    pay_fail.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=partner_id,
            execution_id=inv_payload["execution_id"],
            amount=99,
            sku=PAIR_DEEP_SKU,
        ).model_dump_json(),
        telegram_payment_charge_id="chg_pair_fail",
        total_amount=99,
        currency="XTR",
    )
    await process_successful_payment(pay_fail)
    p_fail_row = await get_payment_by_charge_id("chg_pair_fail")
    assert p_fail_row is not None and p_fail_row["status"] == "compensated"
    partner_after_fail = await get_user(partner_id)
    assert partner_after_fail is not None and partner_after_fail[3] == 2

    # Successful 99★ deep pair payment -> saved + unlocked + creator notified
    fake_chat.fail_deep = False  # type: ignore[attr-defined]
    pay_ok = _make_user_msg(partner_id, first_name="Борис")
    pay_ok.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=partner_id,
            execution_id=inv_payload["execution_id"],
            amount=99,
            sku=PAIR_DEEP_SKU,
        ).model_dump_json(),
        telegram_payment_charge_id="chg_pair_ok",
        total_amount=99,
        currency="XTR",
    )
    await process_successful_payment(pay_ok)
    p_ok_row = await get_payment_by_charge_id("chg_pair_ok")
    assert p_ok_row is not None and p_ok_row["status"] == "completed"
    pay_ok.bot.send_message.assert_awaited_once()
    assert pay_ok.bot.send_message.call_args.args[0] == creator_id
    unlocked_row = await get_pair_reading(token)
    assert unlocked_row is not None and unlocked_row["deep_paid_by"] == partner_id


# ---------------------------------------------------------------------------
# 4. Gift Cards & Paid 69★ Gift Certificates
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gift_card_free_flow_sender_preview_and_paid_certificate(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_bot_username("destiny_test_bot")
    storage = MemoryStorage()

    async def fake_gift_chat(*args: Any, **kwargs: Any) -> Any:
        return MagicMock(content="Аня, пусть эта карта принесёт тепло и спокойную уверенность ✨")

    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_gift_chat)

    sender_id = 1503
    friend_id = 1504
    late_id = 1505
    await add_user(sender_id, "sender_u", language="ru")
    await add_user(friend_id, "friend_u", language="ru")
    await add_user(late_id, "late_u", language="ru")

    state_s = _make_fsm_state(storage, sender_id)
    msg_cmd = _make_user_msg(sender_id, "/gift", first_name="Маша")
    await cmd_gift(msg_cmd, state=state_s)
    cb_occ = _make_user_cb(sender_id, "gift:occ:support", first_name="Маша")
    await handle_gift_occasion(cb_occ, state=state_s)

    msg_name = _make_user_msg(sender_id, "Аня", first_name="Маша")
    await handle_gift_recipient_input(msg_name, state=state_s)
    _, free_kb = _extract_delivered_payload(msg_name)
    free_url = free_kb.inline_keyboard[0][0].url or ""
    assert "gift_" in free_url
    free_token = free_url.split("gift_", 1)[1].split("&", 1)[0]

    # Sender opening preview does NOT mark gift claimed
    msg_preview = _make_user_msg(sender_id, f"/start gift_{free_token}", first_name="Маша")
    await cmd_start(
        msg_preview, CommandObject(prefix="/", command="start", args=f"gift_{free_token}")
    )
    free_row = await get_gift_card(free_token)
    assert free_row is not None and free_row["claimed_by"] is None

    # Friend opens link -> claimed cleanly; second user sees gift_already_claimed
    msg_friend = _make_user_msg(friend_id, f"/start gift_{free_token}", first_name="Аня")
    await cmd_start(
        msg_friend, CommandObject(prefix="/", command="start", args=f"gift_{free_token}")
    )
    claimed_row = await get_gift_card(free_token)
    assert claimed_row is not None and claimed_row["claimed_by"] == friend_id

    msg_late = _make_user_msg(late_id, f"/start gift_{free_token}", first_name="Олег")
    await cmd_start(msg_late, CommandObject(prefix="/", command="start", args=f"gift_{free_token}"))
    assert "уже был открыт" in msg_late.answer.call_args.args[0]

    # Sender upgrades to 69★ gift certificate -> friend gets +1 free_spreads on claim
    cb_buy = _make_user_cb(sender_id, "gift:buy:support", first_name="Маша")
    await handle_gift_buy_cert(cb_buy)
    cb_buy.bot.send_invoice.assert_awaited_once()
    inv_payload = json.loads(cb_buy.bot.send_invoice.call_args.kwargs["payload"])
    assert inv_payload["sku"] == GIFT_SPREAD_SKU and inv_payload["amount"] == 69

    pay_gift = _make_user_msg(sender_id, first_name="Маша")
    pay_gift.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=sender_id,
            execution_id=inv_payload["execution_id"],
            amount=69,
            sku=GIFT_SPREAD_SKU,
        ).model_dump_json(),
        telegram_payment_charge_id="chg_gift_001",
        total_amount=69,
        currency="XTR",
    )
    await process_successful_payment(pay_gift)
    paid_kb = pay_gift.answer.call_args.kwargs["reply_markup"]
    paid_url = paid_kb.inline_keyboard[0][0].url or ""
    paid_token = paid_url.split("gift_", 1)[1].split("&", 1)[0]

    paid_gift_row = await get_gift_card(paid_token)
    assert paid_gift_row is not None
    assert paid_gift_row["paid"] is True and paid_gift_row["bonus_spreads"] == 1

    friend_before = await get_user(friend_id)
    assert friend_before is not None and friend_before[3] == 1
    msg_claim_paid = _make_user_msg(friend_id, f"/start gift_{paid_token}", first_name="Аня")
    await cmd_start(
        msg_claim_paid, CommandObject(prefix="/", command="start", args=f"gift_{paid_token}")
    )
    friend_after = await get_user(friend_id)
    assert friend_after is not None and friend_after[3] == 2


# ---------------------------------------------------------------------------
# 5. Two-Sided Referral + Day-3 Streak Clarifier + Free Redemption & Rollback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_sided_referral_day3_streak_and_free_clarifier_redemption(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    referrer_id = 1510
    friend_id = 1511
    await add_user(referrer_id, "ref_owner", language="ru")

    msg_ref_start = _make_user_msg(friend_id, f"/start ref_{referrer_id}", lang="ru")
    await cmd_start(
        msg_ref_start, CommandObject(prefix="/", command="start", args=f"ref_{referrer_id}")
    )

    trace = _make_card_trace("The Empress", "the_empress.jpg", "Время мягкого роста.")
    cb_friend_draw = _make_user_cb(friend_id, "draw", lang="ru")
    with (
        patch("bot.handlers.tarot.run_card_of_day", new=AsyncMock(return_value=trace)),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-ref-15"),
    ):
        await draw(cb_friend_draw)

    ref_row = await get_user(referrer_id)
    assert ref_row is not None and ref_row[3] == 2  # +1 free_spreads for referrer
    assert await get_user_free_followups(friend_id) == 1  # +1 free_followups for invited friend
    caption_text, _ = _extract_delivered_payload(cb_friend_draw.message)
    assert t("referral_invited_bonus_note", "ru") in caption_text

    # 3 consecutive daily draws earn Day-3 +1 free clarifier
    streak_user = 1512
    await add_user(streak_user, "streak3", language="ru")
    base_day = datetime.now().date()
    r1 = await record_daily_draw_streak(streak_user, (base_day - timedelta(days=2)).isoformat())
    r2 = await record_daily_draw_streak(streak_user, (base_day - timedelta(days=1)).isoformat())
    r3 = await record_daily_draw_streak(streak_user, base_day.isoformat())
    assert not r1["day3_bonus_granted"] and not r2["day3_bonus_granted"]
    assert r3["day3_bonus_granted"] is True and r3["current_streak"] == 3
    assert await get_user_free_followups(streak_user) == 1

    # Free clarifier redemption via fu:ask -> fu:go skips Stars invoice
    parent_id = await save_reading(
        user_id=friend_id,
        spread="past_present_future",
        cards="Past: The Fool\nPresent: The Sun\nFuture: The World",
        interpretation="Сильный расклад.",
        paid=1,
    )

    async def fake_fu_chat(*args: Any, **kwargs: Any) -> Any:
        if getattr(fake_fu_chat, "fail", False):
            raise RuntimeError("clarifier outage")
        return MagicMock(content="Уточняющая карта подтверждает уверенный курс.")

    fake_fu_chat.fail = False  # type: ignore[attr-defined]
    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_fu_chat)

    storage = MemoryStorage()
    state_f = _make_fsm_state(storage, friend_id)
    cb_ask = _make_user_cb(friend_id, f"fu:ask:{parent_id}", lang="ru")
    await handle_followup_ask(cb_ask, state=state_f)
    prompt_kb = cb_ask.message.answer.call_args.kwargs["reply_markup"]
    assert "бесплат" in prompt_kb.inline_keyboard[0][0].text.lower()

    cb_go = _make_user_cb(friend_id, f"fu:go:{parent_id}", lang="ru")
    await handle_followup_go(cb_go, state=state_f)
    cb_go.bot.send_invoice.assert_not_awaited()
    assert await get_user_free_followups(friend_id) == 0

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name FROM analytics_events WHERE user_id = ? AND event_name = 'followup_free_used'",
            (friend_id,),
        )
        assert await cur.fetchone() is not None

    # Failed free clarifier must restore the free_followups credit
    await increment_free_followups(friend_id, 1)
    assert await get_user_free_followups(friend_id) == 1
    fake_fu_chat.fail = True  # type: ignore[attr-defined]
    await state_f.set_state(FollowupStates.waiting_for_question)
    await state_f.update_data(followup_reading_id=parent_id)
    msg_fu_q = _make_user_msg(friend_id, "На что опереться?", lang="ru")
    await handle_followup_question_input(msg_fu_q, state=state_f)
    assert await get_user_free_followups(friend_id) == 1


# ---------------------------------------------------------------------------
# 6. Evening Check-In (21:00) + 48h Re-engagement Scheduler
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evening_checkin_and_48h_reengagement_scheduler(isolated_db: str) -> None:
    u_drew = 1521
    u_nodraw = 1522
    u_reengage = 1523
    u_recent = 1524
    u_blocked = 1525
    today_iso = "2026-12-08"

    for uid in (u_drew, u_nodraw, u_reengage, u_recent, u_blocked):
        await add_user(uid, f"ret_{uid}", language="ru")
        await upsert_user_reminder(uid, enabled=True, hour_local=9, minute_local=0, tz_offset_min=0)

    await save_card_of_day_cache(
        user_id=u_drew,
        execution_date=today_iso,
        language="ru",
        card_name="The Star",
        interpretation="Ясный свет.",
        card_file="the_star.jpg",
    )

    now_evening = datetime(2026, 12, 8, 21, 10, tzinfo=UTC)
    now_ts = int(now_evening.timestamp())
    await save_reading(
        user_id=u_drew, spread="card_of_the_day", cards="The Star", interpretation="ok", paid=0
    )
    async with aiosqlite.connect(isolated_db) as db:
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(?, 'card_of_the_day', 'The Fool', 'old', 0, ?)",
            (u_reengage, now_ts - 72 * 3600),
        )
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(?, 'card_of_the_day', 'The Sun', 'fresh', 0, ?)",
            (u_recent, now_ts - 4 * 3600),
        )
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(?, 'card_of_the_day', 'The Moon', 'blocked', 0, ?)",
            (u_blocked, now_ts - 72 * 3600),
        )
        await db.commit()

    checkin_sent: list[tuple[int, str, Any]] = []

    async def fake_checkin_send(chat_id: int, text: str, **kwargs: Any) -> None:
        checkin_sent.append((chat_id, text, kwargs.get("reply_markup")))

    bot_ev = MagicMock()
    bot_ev.send_message = AsyncMock(side_effect=fake_checkin_send)
    ev_res = await run_evening_checkin_tick(bot_ev, now_utc=now_evening, send_delay=0.0)
    assert ev_res.sent == 1 and checkin_sent[0][0] == u_drew

    # Same-day second evening tick must skip u_drew
    ev_res2 = await run_evening_checkin_tick(bot_ev, now_utc=now_evening, send_delay=0.0)
    assert ev_res2.sent == 0

    # User taps "🎯 В точку" -> saved in card_checkins + Story CTA shown
    cb_hit = _make_user_cb(u_drew, f"checkin:{today_iso}:hit", lang="ru")
    cb_hit.message.edit_text = AsyncMock()
    await handle_evening_checkin(cb_hit)
    saved_chk = await get_card_checkin(u_drew, today_iso)
    assert saved_chk is not None and saved_chk["score"] == "hit"
    edit_kb = cb_hit.message.edit_text.call_args.kwargs["reply_markup"]
    assert edit_kb.inline_keyboard[0][0].callback_data == "story:cotd"

    # 48h re-engagement tick pushes u_reengage, skips u_recent, auto-disables u_blocked
    re_sent: list[int] = []

    async def fake_re_send(chat_id: int, text: str, **kwargs: Any) -> None:
        if chat_id == u_blocked:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=u_blocked, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        re_sent.append(chat_id)

    bot_re = MagicMock()
    bot_re.send_message = AsyncMock(side_effect=fake_re_send)
    re_res = await run_reengagement_tick(bot_re, now_utc=now_evening, send_delay=0.0)
    assert re_res.sent == 1 and re_sent == [u_reengage]
    assert re_res.auto_disabled == 1
    rem_blocked = await get_user_reminder(u_blocked)
    assert rem_blocked is not None and rem_blocked["enabled"] is False

    # 14-day cooldown blocks repeated nudge next day
    re_res2 = await run_reengagement_tick(
        bot_re, now_utc=now_evening + timedelta(days=1), send_delay=0.0
    )
    assert re_res2.sent == 0


# ---------------------------------------------------------------------------
# 7. 7-Day Weekly Tarot Wrapped (/weekly + Cache + 1080x1920 RGB Poster)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_weekly_tarot_wrapped_threshold_cache_and_pillow_poster(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_bot_username("destiny_test_bot")
    uid = 1530
    await add_user(uid, "weekly_u", language="ru")
    base = datetime.now().date()

    # Only 2 cards -> threshold message (< 3)
    for idx, cname, cfile in (
        (2, "The Star", "the_star.jpg"),
        (1, "The Moon", "the_moon.jpg"),
    ):
        await save_card_of_day_cache(
            user_id=uid,
            execution_date=(base - timedelta(days=idx)).isoformat(),
            language="ru",
            card_name=cname,
            interpretation="...",
            card_file=cfile,
        )

    llm_calls = 0

    async def fake_weekly_chat(*args: Any, **kwargs: Any) -> Any:
        nonlocal llm_calls
        llm_calls += 1
        return MagicMock(
            content=(
                "✨ Главный вектор — возвращение ясности.\n\n"
                "🪞 Скрытый паттерн — бережное внимание к фактам.\n\n"
                "🧭 Фокус — держите выбранный курс."
            )
        )

    monkeypatch.setattr(llm_client, "chat_with_fallback", fake_weekly_chat)

    msg_short = _make_user_msg(uid, "/weekly", lang="ru")
    await cmd_weekly(msg_short)
    assert "2/3" in msg_short.answer.call_args.args[0]
    msg_short.answer_photo.assert_not_awaited()

    # Add 3rd card -> unlocks poster + LLM cache
    await save_card_of_day_cache(
        user_id=uid,
        execution_date=base.isoformat(),
        language="ru",
        card_name="The Star",
        interpretation="...",
        card_file="the_star.jpg",
    )

    msg_ok = _make_user_msg(uid, "/weekly", lang="ru")
    await cmd_weekly(msg_ok)
    assert llm_calls == 1
    msg_ok.answer_photo.assert_awaited_once()
    photo_obj = msg_ok.answer_photo.call_args.kwargs["photo"]
    assert isinstance(photo_obj, BufferedInputFile)
    with Image.open(io.BytesIO(photo_obj.data)) as poster:
        assert poster.size == (STORY_WIDTH, STORY_HEIGHT)
        assert poster.mode == "RGB"
    markup = msg_ok.answer_photo.call_args.kwargs["reply_markup"]
    assert isinstance(markup, InlineKeyboardMarkup)
    assert "t.me/share/url" in (markup.inline_keyboard[0][0].url or "")

    # Second request via inline callback reuses cache with 0 new LLM calls
    cb_open = _make_user_cb(uid, "weekly:open", lang="ru")
    await handle_weekly_open(cb_open)
    assert llm_calls == 1
    cb_open.message.answer_photo.assert_awaited_once()


# ---------------------------------------------------------------------------
# 8. Value-First 3-Card Teaser Before Stars Invoice + Feature Toggle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_value_first_teaser_before_invoice_and_toggle(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = 1540
    await add_user(uid, "teaser_u", language="ru")
    async with aiosqlite.connect(isolated_db) as db:
        await db.execute("UPDATE users SET free_spreads = 0 WHERE user_id = ?", (uid,))
        await db.commit()

    susp_trace = MagicMock()
    susp_trace.trace_id = "exec-s15-teaser"
    susp_trace.status = "SUSPENDED"
    step_req = MagicMock(output={"action": "REQUIRES_ACTION"})
    susp_trace.steps = [step_req]
    susp_trace.model_dump_json = MagicMock(return_value='{"trace_id": "exec-s15-teaser"}')

    storage = MemoryStorage()
    state_t = _make_fsm_state(storage, uid)
    cb_topic = _make_user_cb(uid, "topic:love", lang="ru")

    with (
        patch("bot.handlers.tarot.run_full_reading", new=AsyncMock(return_value=susp_trace)),
        patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()) as mock_inv,
    ):
        await handle_topic_selection(cb_topic, state=state_t)
        mock_inv.assert_awaited_once()

    cb_topic.message.answer_media_group.assert_awaited_once()
    cb_topic.message.answer.assert_awaited_once()
    teaser_kb = cb_topic.message.answer.call_args.kwargs["reply_markup"]
    assert "t.me/share/url" in (teaser_kb.inline_keyboard[0][0].url or "")

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute(
            "SELECT event_name, meta FROM analytics_events WHERE user_id = ? AND event_name = 'paywall_teaser_shown'",
            (uid,),
        )
        row = await cur.fetchone()
    assert row is not None and row[1] == "past_present_future"

    # Toggle VALUE_FIRST_TEASER_ENABLED=False OR headless callback suppresses teaser
    monkeypatch.setattr(bot_config, "VALUE_FIRST_TEASER_ENABLED", False)
    cb_off = _make_user_cb(uid, "topic:career", lang="ru")
    with (
        patch("bot.handlers.tarot.run_full_reading", new=AsyncMock(return_value=susp_trace)),
        patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()) as mock_inv2,
    ):
        await handle_topic_selection(cb_off, state=state_t)
        mock_inv2.assert_awaited_once()
    cb_off.message.answer_media_group.assert_not_awaited()
    cb_off.message.answer.assert_not_awaited()

    monkeypatch.setattr(bot_config, "VALUE_FIRST_TEASER_ENABLED", True)
    cb_headless = _make_user_cb(uid, "buy", lang="ru")
    with (
        patch("bot.handlers.tarot.run_full_reading", new=AsyncMock(return_value=susp_trace)),
        patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()) as mock_inv3,
    ):
        await full_reading(cb_headless, state=None)
        mock_inv3.assert_awaited_once()
    cb_headless.message.answer_media_group.assert_not_awaited()
