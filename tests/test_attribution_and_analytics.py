"""Tests for Point 7: traffic attribution, funnel events, /sources, /funnel, /link & retention."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from aiogram.filters import CommandObject

import bot.database as db_mod
import bot.handlers.admin as admin_mod
from bot.database import (
    add_user,
    decrement_free_spreads,
    get_daily_sales_series,
    get_funnel_and_retention_stats,
    get_referral_stats,
    get_source_attribution_stats,
    get_user_source,
    init_db,
    record_payment_if_new,
)
from bot.handlers.admin import admin_funnel, admin_link, admin_sources, admin_stats
from bot.handlers.payment import OrderPayload, process_successful_payment
from bot.handlers.referral import invite
from bot.handlers.start import start
from bot.handlers.tarot import draw, handle_topic_selection
from bot.i18n import _TEXTS
from bot.keyboards import set_bot_username
from bot.services.attribution import (
    MAX_SOURCE_LEN,
    SOURCE_ORGANIC,
    SOURCE_REFERRAL,
    build_source_link,
    normalize_source_tag,
    parse_start_payload,
)


def _make_card_trace(card_name: str = "The Sun") -> MagicMock:
    draw_step = MagicMock()
    draw_step.step_id = "draw_card"
    draw_step.id = "draw_card"
    draw_step.output = {"card_name": card_name, "card_file": "the_sun.jpg"}

    llm_step = MagicMock()
    llm_step.step_id = "llm_interpret"
    llm_step.id = "llm_interpret"
    llm_step.output = "Ясный день."

    trace = MagicMock()
    trace.trace_id = "tid-p7-card"
    status = MagicMock()
    status.__str__ = lambda s: "SUCCESS"
    trace.status = status
    trace.steps = [draw_step, llm_step]
    return trace


def test_parse_start_payload_and_link_builder() -> None:
    assert parse_start_payload(None, 1).source == SOURCE_ORGANIC
    assert parse_start_payload("/start", 1).referrer_id is None

    assert normalize_source_tag("src_TG Ads 01!") == "tg_ads_01"

    p_src = parse_start_payload("/start src_TG_Ads_01!", 1)
    assert p_src.source == "tg_ads_01"
    assert p_src.referrer_id is None

    p_utm = parse_start_payload("/start@tarotnanovmbot utm_yandex-direct_tarot", 1)
    assert p_utm.source == "yandex-direct_tarot"
    assert p_utm.referrer_id is None

    p_ref = parse_start_payload("/start ref_777", 1)
    assert p_ref.source == SOURCE_REFERRAL
    assert p_ref.referrer_id == 777

    p_self = parse_start_payload("/start ref_1", 1)
    assert p_self.source == SOURCE_ORGANIC
    assert p_self.referrer_id is None

    p_bad_ref = parse_start_payload("/start ref_abc", 1)
    assert p_bad_ref.source == SOURCE_ORGANIC
    assert p_bad_ref.referrer_id is None

    p_unknown = parse_start_payload("/start random_payload", 1)
    assert p_unknown.source == SOURCE_ORGANIC

    long_tag = normalize_source_tag("A" * 80)
    assert long_tag is not None
    assert len(long_tag) == MAX_SOURCE_LEN

    built = build_source_link("@tarotnanovmbot", "src_tg_ads_01")
    assert built == ("tg_ads_01", "https://t.me/tarotnanovmbot?start=src_tg_ads_01")
    assert build_source_link("tarotnanovmbot", "organic") is None
    assert build_source_link("tarotnanovmbot", "referral") is None
    assert build_source_link("tarotnanovmbot", "!!!") is None


@pytest.mark.asyncio
async def test_legacy_users_migration_and_first_touch_immutability(
    tmp_path: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = f"{tmp_path}/legacy_users.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)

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
            """
            CREATE TABLE readings(
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id        INTEGER NOT NULL,
                spread         TEXT NOT NULL,
                cards          TEXT NOT NULL,
                interpretation TEXT NOT NULL,
                paid           INTEGER NOT NULL DEFAULT 0,
                created_at     INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await db.execute("INSERT INTO users VALUES(1, 'legacy_org', NULL, 1)")
        await db.execute("INSERT INTO users VALUES(2, 'legacy_ref', 1, 1)")
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(1, 'card_of_the_day', 'The Fool', 'Text', 0, 1700000000)"
        )
        await db.commit()

    await init_db()

    async with aiosqlite.connect(db_file) as db:
        cur = await db.execute(
            "SELECT user_id, source, language, created_at FROM users ORDER BY user_id"
        )
        rows = await cur.fetchall()
    assert rows[0] == (1, "organic", None, 1700000000)
    assert rows[1] == (2, "referral", None, 0)

    msg_first = MagicMock()
    msg_first.from_user = MagicMock(id=3, username="newbie", language_code="ru")
    msg_first.text = "/start src_tg_ads_01"
    msg_first.answer = AsyncMock()
    await start(msg_first)

    msg_second = MagicMock()
    msg_second.from_user = MagicMock(id=3, username="newbie_updated", language_code="en")
    msg_second.text = "/start src_other_channel"
    msg_second.answer = AsyncMock()
    await start(msg_second)

    assert await get_user_source(3) == "tg_ads_01"
    async with aiosqlite.connect(db_file) as db:
        cur = await db.execute("SELECT username, source, language FROM users WHERE user_id = 3")
        row3 = await cur.fetchone()
    assert row3 == ("newbie_updated", "tg_ads_01", "en")


@pytest.mark.asyncio
async def test_funnel_events_and_invite_stats(isolated_db: str) -> None:
    msg_ref = MagicMock()
    msg_ref.from_user = MagicMock(id=10, username="referrer", language_code="ru")
    msg_ref.text = "/start src_tg_ads"
    msg_ref.answer = AsyncMock()
    await start(msg_ref)

    msg_friend = MagicMock()
    msg_friend.from_user = MagicMock(id=11, username="friend", language_code="ru")
    msg_friend.text = "/start ref_10"
    msg_friend.answer = AsyncMock()
    await start(msg_friend)

    assert await get_referral_stats(10) == (1, 0)

    cb = MagicMock()
    cb.from_user = MagicMock(id=11, language_code="ru")
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    cb.message.bot = MagicMock(send_message=AsyncMock())
    cb.answer = AsyncMock()

    with (
        patch("bot.handlers.tarot.run_card_of_day", new=AsyncMock(return_value=_make_card_trace())),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-p7-1"),
    ):
        await draw(cb)
        await draw(cb)  # cache hit

    assert await get_referral_stats(10) == (1, 1)

    inv_msg = MagicMock()
    inv_msg.from_user = MagicMock(id=10, language_code="ru")
    inv_msg.bot = MagicMock()
    inv_msg.bot.get_me = AsyncMock(return_value=MagicMock(username="tarotnanovmbot"))
    inv_msg.answer = AsyncMock()
    await invite(inv_msg)
    inv_text = inv_msg.answer.call_args.args[0]
    assert "приглашено 1" in inv_text
    assert "активировано 1" in inv_text

    # Trigger topic -> invoice -> successful payment for user 10 (deplete free_spreads first)
    await decrement_free_spreads(10)
    await decrement_free_spreads(10)  # now 0 (1 default + 1 ref)

    susp_trace = MagicMock()
    susp_trace.trace_id = "exec-p7-susp"
    susp_trace.status = "SUSPENDED"
    susp_trace.steps = []
    susp_trace.model_dump_json = MagicMock(return_value="{}")

    cb_topic = MagicMock()
    cb_topic.from_user = MagicMock(id=10, username="referrer", language_code="ru")
    cb_topic.data = "topic:love"
    cb_topic.message = MagicMock()
    cb_topic.message.answer = AsyncMock()
    cb_topic.bot = MagicMock()
    cb_topic.answer = AsyncMock()

    with (
        patch("bot.handlers.tarot.run_full_reading", new=AsyncMock(return_value=susp_trace)),
        patch("bot.services.payment_service.create_reading_invoice", new=AsyncMock()),
    ):
        await handle_topic_selection(cb_topic)

    done_trace = MagicMock()
    done_trace.trace_id = "exec-p7-done"
    done_trace.status = "SUCCESS"
    s1 = MagicMock(
        step_id="draw_spread",
        id="draw_spread",
        output={"cards_text": "Past: A\nPresent: B\nFuture: C", "card_files": []},
    )
    s2 = MagicMock(step_id="llm_interpret", id="llm_interpret", output="Полный ответ.")
    done_trace.steps = [s1, s2]

    pay_msg = MagicMock()
    pay_msg.from_user = MagicMock(id=10, username="referrer", language_code="ru")
    pay_msg.answer = AsyncMock()
    pay_msg.answer_media_group = AsyncMock()
    pay_msg.successful_payment = MagicMock(
        invoice_payload=OrderPayload(
            user_id=10, execution_id="exec-p7-susp", amount=69
        ).model_dump_json(),
        telegram_payment_charge_id="chg_p7_001",
        total_amount=69,
        currency="XTR",
    )

    with (
        patch("bot.handlers.payment.run_full_reading", new=AsyncMock(return_value=done_trace)),
        patch("bot.handlers.payment.get_trace_hash", return_value="hash-p7-paid"),
    ):
        await process_successful_payment(pay_msg)

    async with aiosqlite.connect(isolated_db) as db:
        cur = await db.execute("SELECT event_name, source FROM analytics_events ORDER BY id")
        events = await cur.fetchall()
    event_names = [row[0] for row in events]
    assert "start" in event_names
    assert "card_of_day" in event_names
    assert "referral_activated" in event_names
    assert "topic_selected" in event_names
    assert "invoice_sent" in event_names
    assert "payment_success" in event_names


@pytest.mark.asyncio
async def test_admin_sources_funnel_retention_link_and_stats(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_mod, "DB_PATH", isolated_db)

    for key, text in _TEXTS["ru"].items():
        assert "**" not in text, f"Unexpected ** markdown in _TEXTS['ru'][{key!r}]"
    for key, text in _TEXTS["en"].items():
        assert "**" not in text, f"Unexpected ** markdown in _TEXTS['en'][{key!r}]"

    today_noon = (
        int(datetime.combine(datetime.now(UTC).date(), datetime.min.time(), tzinfo=UTC).timestamp())
        + 12 * 3600
    )
    t_10d = today_noon - 10 * 86400
    t_2d = today_noon - 2 * 86400

    await add_user(101, "ads1", source="tg_ads")
    await add_user(102, "ads2", source="tg_ads")
    await add_user(103, "org1", source="organic")

    async with aiosqlite.connect(isolated_db) as db:
        await db.execute("UPDATE users SET created_at = ? WHERE user_id IN (101, 102)", (t_10d,))
        await db.execute("UPDATE users SET created_at = ? WHERE user_id = 103", (t_2d,))
        # u1: D1 (+1d) and D8 (+8d -> within D7-D13); u2: same day; u3: D1 (+1d)
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(101, 'card_of_the_day', 'The Sun', 'A', 0, ?)",
            (t_10d + 86400,),
        )
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(101, 'past_present_future', 'A/B/C', 'B', 1, ?)",
            (t_10d + 8 * 86400,),
        )
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(102, 'card_of_the_day', 'The Moon', 'C', 0, ?)",
            (t_10d + 3600,),
        )
        await db.execute(
            "INSERT INTO readings(user_id, spread, cards, interpretation, paid, created_at) "
            "VALUES(103, 'card_of_the_day', 'The Star', 'D', 0, ?)",
            (t_2d + 86400,),
        )
        await db.commit()

    await record_payment_if_new(
        "chg_stats_1",
        user_id=101,
        amount_stars=69,
        status="completed",
    )

    rows_all = await get_source_attribution_stats(days=None)
    assert len(rows_all) == 2
    assert rows_all[0]["source"] == "tg_ads"
    assert rows_all[0]["users"] == 2
    assert rows_all[0]["paying_users"] == 1
    assert rows_all[0]["stars"] == 69

    funnel_all = await get_funnel_and_retention_stats(days=None)
    assert funnel_all["d1_cohort"] == 3
    assert funnel_all["d1_retained"] == 2
    assert funnel_all["d7_cohort"] == 2
    assert funnel_all["d7_retained"] == 1
    assert funnel_all["stars_total"] == 69

    msg_src = MagicMock()
    msg_src.answer = AsyncMock()
    await admin_sources(msg_src, CommandObject(prefix="/", command="sources", args=""))
    src_text = msg_src.answer.call_args.args[0]
    assert "tg_ads" in src_text
    assert "69★" in src_text

    msg_src_5d = MagicMock()
    msg_src_5d.answer = AsyncMock()
    await admin_sources(msg_src_5d, CommandObject(prefix="/", command="sources", args="5"))
    src_5d_text = msg_src_5d.answer.call_args.args[0]
    assert "organic" in src_5d_text
    assert "tg_ads" not in src_5d_text

    msg_fun = MagicMock()
    msg_fun.answer = AsyncMock()
    await admin_funnel(msg_fun, CommandObject(prefix="/", command="funnel", args="all"))
    fun_text = msg_fun.answer.call_args.args[0]
    assert "D1 Retention: 2/3 (66.7%)" in fun_text
    assert "D7 Retention (D7–D13): 1/2 (50.0%)" in fun_text
    assert "69 Stars" in fun_text

    set_bot_username("tarotnanovmbot")
    msg_link = MagicMock()
    msg_link.bot = None
    msg_link.answer = AsyncMock()
    await admin_link(msg_link, CommandObject(prefix="/", command="link", args="Yandex Direct 01"))
    assert (
        "https://t.me/tarotnanovmbot?start=src_yandex_direct_01"
        in msg_link.answer.call_args.args[0]
    )

    msg_bad_link = MagicMock()
    msg_bad_link.bot = None
    msg_bad_link.answer = AsyncMock()
    await admin_link(msg_bad_link, CommandObject(prefix="/", command="link", args="organic"))
    assert "зарезервированы" in msg_bad_link.answer.call_args.args[0]

    series = await get_daily_sales_series(7)
    assert len(series) == 7
    today_label = datetime.now(UTC).strftime("%m-%d")
    assert series[-1] == (today_label, 1)

    msg_stats = MagicMock()
    msg_stats.answer_photo = AsyncMock()
    msg_stats.answer = AsyncMock()
    await admin_stats(msg_stats)
    chart_url = msg_stats.answer_photo.call_args.kwargs["photo"]
    assert "data:[0, 0, 0, 0, 0, 0, 1]" in chart_url
