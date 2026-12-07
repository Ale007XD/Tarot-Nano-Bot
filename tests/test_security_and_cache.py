"""Regression tests for referral anti-abuse, share removal, and Card of the Day cache."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.database import (
    activate_referral,
    add_referral,
    add_user,
    get_user,
    get_user_readings,
    register_referral,
)
from bot.handlers.share import share_done
from bot.handlers.start import start
from bot.handlers.tarot import draw
from bot.keyboards import set_bot_username, share_after_payment_kb, share_kb


def _make_start_msg(user_id: int, username: str, text: str) -> MagicMock:
    msg = MagicMock()
    msg.from_user = MagicMock(id=user_id, username=username, language_code="ru")
    msg.text = text
    msg.answer = AsyncMock()
    return msg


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
    trace.trace_id = "tid-cache-001"
    status = MagicMock()
    status.__str__ = lambda s: "SUCCESS"
    trace.status = status
    trace.steps = [draw_step, llm_step]
    return trace


@pytest.mark.asyncio
async def test_self_referral_and_invalid_ref_blocked(isolated_db: str) -> None:
    # Self-referral must not credit free_spreads
    await start(_make_start_msg(100, "alice", "/start ref_100"))
    await start(_make_start_msg(100, "alice", "/start ref_100"))
    row = await get_user(100)
    assert row is not None
    assert row[2] is None  # referrer_id not set to self
    assert row[3] == 1  # default 1 only

    # Malformed ref payload must not crash
    await start(_make_start_msg(101, "bob", "/start ref_not_a_number"))
    assert await get_user(101) is not None

    # Direct DB layer also rejects self-referral and duplicate add_referral
    assert await register_referral(100, 100) is False
    assert await add_referral(100, 100) is False
    assert await add_referral(100, 101) is True
    assert await add_referral(100, 101) is False  # dedup
    row_after = await get_user(100)
    assert row_after is not None and row_after[3] == 2


@pytest.mark.asyncio
async def test_referral_rewards_only_once_after_first_draw(isolated_db: str) -> None:
    await add_user(200, "referrer")

    # New friend clicks referral link -> pending (no reward yet!)
    await start(_make_start_msg(201, "friend", "/start ref_200"))
    # Repeated /start ref_200 by existing friend must be a no-op
    await start(_make_start_msg(201, "friend", "/start ref_200"))

    ref_before = await get_user(200)
    assert ref_before is not None and ref_before[3] == 1

    # Existing user clicking another person's ref link must not register referral
    await add_user(202, "existing_user")
    await start(_make_start_msg(202, "existing_user", "/start ref_200"))
    assert await activate_referral(202) is None

    # Friend draws first Card of the Day -> referrer receives +1 and notification
    trace = _make_card_trace()
    cb = MagicMock()
    cb.from_user = MagicMock(id=201, language_code="ru")
    cb.message = MagicMock()
    cb.message.answer = AsyncMock()
    cb.message.answer_photo = AsyncMock()
    cb.message.bot = MagicMock(send_message=AsyncMock())
    cb.answer = AsyncMock()

    with (
        patch("bot.handlers.tarot.run_card_of_day", new=AsyncMock(return_value=trace)),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-ref-1"),
    ):
        await draw(cb)

    ref_after = await get_user(200)
    assert ref_after is not None and ref_after[3] == 2
    cb.message.bot.send_message.assert_awaited_once()

    # Subsequent activation attempts must never double-credit
    assert await activate_referral(201) is None
    ref_final = await get_user(200)
    assert ref_final is not None and ref_final[3] == 2


@pytest.mark.asyncio
async def test_share_done_does_not_grant_free_spreads_and_kb_has_ref_url(
    isolated_db: str,
) -> None:
    await add_user(300, "payer")
    set_bot_username("destiny_oracle_test_bot")

    kb = share_after_payment_kb(lang="ru", trace_hash="abcdef1234567890", ref_user_id=300)
    buttons = [btn for row in kb.inline_keyboard for btn in row]
    assert len(buttons) == 1
    assert buttons[0].callback_data is None
    assert buttons[0].url is not None
    assert "destiny_oracle_test_bot" in buttons[0].url
    assert "ref_300" in buttons[0].url

    kb_free = share_kb(lang="en", ref_user_id=300)
    assert kb_free.inline_keyboard[0][0].url is not None
    assert "ref_300" in kb_free.inline_keyboard[0][0].url

    # Legacy share_done callback must never increment free_spreads
    cb: Any = MagicMock()
    cb.from_user = MagicMock(id=300, language_code="ru")
    cb.data = "share_done:abcdef1234567890"
    cb.answer = AsyncMock()
    cb.message = MagicMock()
    await share_done(cb)

    cb.answer.assert_awaited_once()
    user_row = await get_user(300)
    assert user_row is not None and user_row[3] == 1


@pytest.mark.asyncio
async def test_card_of_the_day_cached_per_user_and_date(isolated_db: str) -> None:
    await add_user(400, "seeker")
    trace = _make_card_trace("The Star", "Кэшированный ответ.")
    mock_run = AsyncMock(return_value=trace)

    def _make_draw_cb(uid: int) -> MagicMock:
        cb = MagicMock()
        cb.from_user = MagicMock(id=uid, language_code="ru")
        cb.message = MagicMock()
        cb.message.answer = AsyncMock()
        cb.message.answer_photo = AsyncMock()
        cb.message.bot = None
        cb.answer = AsyncMock()
        return cb

    with (
        patch("bot.handlers.tarot.run_card_of_day", new=mock_run),
        patch("bot.handlers.tarot.get_trace_hash", return_value="hash-cache-1"),
    ):
        cb1 = _make_draw_cb(400)
        cb2 = _make_draw_cb(400)
        await draw(cb1)
        await draw(cb2)  # same user, same date, same lang -> cache hit!

    assert mock_run.await_count == 1
    readings = await get_user_readings(400)
    assert len(readings) == 1  # no duplicate row in readings!
    # Second call still delivered card response to user
    assert (cb2.message.answer_photo.await_count + cb2.message.answer.await_count) >= 1
