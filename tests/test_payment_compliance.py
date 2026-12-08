"""Regression tests for Stars payment ledger, /paysupport, auto-compensation, /refund & healthcheck."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.filters import CommandObject
from aiogram.types import PreCheckoutQuery, User

import bot.config as bot_config
import healthcheck
from bot.database import (
    add_user,
    get_payment_by_charge_id,
    get_recent_payments,
    get_user,
    get_user_payments,
    get_user_readings,
    record_payment_if_new,
    update_payment_status,
)
from bot.handlers.admin import admin_payments, admin_refund
from bot.handlers.payment import (
    OrderPayload,
    cmd_paysupport,
    process_pre_checkout_query,
    process_successful_payment,
)


def _make_full_reading_trace(status_str: str = "SUCCESS", trace_id: str = "tid-p4-1") -> MagicMock:
    draw_step = MagicMock()
    draw_step.step_id = "draw_spread"
    draw_step.id = "draw_spread"
    draw_step.output = {
        "cards_text": "Past: The Fool\nPresent: The Star\nFuture: The Sun",
        "card_files": [],
    }

    llm_step = MagicMock()
    llm_step.step_id = "llm_interpret"
    llm_step.id = "llm_interpret"
    llm_step.output = "Синтез: гармония и ясность пути."

    trace = MagicMock()
    trace.trace_id = trace_id
    status = MagicMock()
    status.__str__ = lambda s: status_str
    trace.status = status
    trace.steps = [draw_step, llm_step] if status_str == "SUCCESS" else []
    return trace


def _make_paid_message(
    *,
    user_id: int,
    charge_id: str,
    amount: int = 69,
    currency: str = "XTR",
    lang: str = "ru",
    payload_user_id: int | None = None,
) -> MagicMock:
    payload = OrderPayload(
        user_id=user_id if payload_user_id is None else payload_user_id,
        execution_id="exec-p4-001",
        amount=amount,
    ).model_dump_json()

    msg = MagicMock()
    msg.from_user = MagicMock(id=user_id, username=f"user_{user_id}", language_code=lang)
    msg.answer = AsyncMock()
    msg.answer_media_group = AsyncMock()
    msg.successful_payment = MagicMock(
        invoice_payload=payload,
        telegram_payment_charge_id=charge_id,
        total_amount=amount,
        currency=currency,
    )
    return msg


@pytest.mark.asyncio
async def test_payments_ledger_idempotency_and_status_updates(isolated_db: str) -> None:
    assert await record_payment_if_new("", user_id=501, amount_stars=69) is False
    assert (
        await record_payment_if_new(
            "chg_001",
            user_id=501,
            amount_stars=69,
            execution_id="exec-1",
            status="pending",
        )
        is True
    )
    # Duplicate charge_id must be ignored
    assert await record_payment_if_new("chg_001", user_id=501, amount_stars=69) is False

    saved = await get_payment_by_charge_id("chg_001")
    assert saved is not None
    assert saved["status"] == "pending"
    assert saved["amount_stars"] == 69
    assert saved["currency"] == "XTR"

    assert await update_payment_status("chg_001", "completed", execution_id="exec-2") is True
    assert await update_payment_status("nonexistent_chg", "refunded") is False

    updated = await get_payment_by_charge_id("chg_001")
    assert updated is not None
    assert updated["status"] == "completed"
    assert updated["execution_id"] == "exec-2"

    assert len(await get_user_payments(501)) == 1
    assert len(await get_recent_payments()) == 1


@pytest.mark.asyncio
async def test_pre_checkout_validates_user_amount_and_currency() -> None:
    payload_json = OrderPayload(user_id=12345, execution_id="tid-001", amount=69).model_dump_json()

    valid_q = PreCheckoutQuery(
        id="q-ok",
        from_user=User(id=12345, is_bot=False, first_name="Alice"),
        currency="XTR",
        total_amount=69,
        invoice_payload=payload_json,
    )
    with patch.object(PreCheckoutQuery, "answer", new_callable=AsyncMock) as mock_ans:
        await process_pre_checkout_query(valid_q)
        mock_ans.assert_awaited_once_with(ok=True)

    wrong_user_q = PreCheckoutQuery(
        id="q-user",
        from_user=User(id=99999, is_bot=False, first_name="Eve"),
        currency="XTR",
        total_amount=69,
        invoice_payload=payload_json,
    )
    with patch.object(PreCheckoutQuery, "answer", new_callable=AsyncMock) as mock_ans:
        await process_pre_checkout_query(wrong_user_q)
        assert mock_ans.call_args is not None
        assert mock_ans.call_args.kwargs["ok"] is False

    wrong_amount_q = PreCheckoutQuery(
        id="q-amt",
        from_user=User(id=12345, is_bot=False, first_name="Alice"),
        currency="XTR",
        total_amount=25,
        invoice_payload=payload_json,
    )
    with patch.object(PreCheckoutQuery, "answer", new_callable=AsyncMock) as mock_ans:
        await process_pre_checkout_query(wrong_amount_q)
        assert mock_ans.call_args is not None
        assert mock_ans.call_args.kwargs["ok"] is False

    wrong_currency_q = PreCheckoutQuery(
        id="q-cur",
        from_user=User(id=12345, is_bot=False, first_name="Alice"),
        currency="USD",
        total_amount=69,
        invoice_payload=payload_json,
    )
    with patch.object(PreCheckoutQuery, "answer", new_callable=AsyncMock) as mock_ans:
        await process_pre_checkout_query(wrong_currency_q)
        assert mock_ans.call_args is not None
        assert mock_ans.call_args.kwargs["ok"] is False


@pytest.mark.asyncio
async def test_successful_payment_records_ledger_and_ignores_duplicate_charge(
    isolated_db: str,
) -> None:
    await add_user(502, "buyer")
    msg1 = _make_paid_message(user_id=502, charge_id="tg_charge_dup_1")
    msg2 = _make_paid_message(user_id=502, charge_id="tg_charge_dup_1")
    trace = _make_full_reading_trace("SUCCESS", trace_id="tid-ok-1")
    mock_run = AsyncMock(return_value=trace)

    with (
        patch("bot.handlers.payment.run_full_reading", new=mock_run),
        patch("bot.handlers.payment.get_trace_hash", return_value="hash-pay-1"),
    ):
        await process_successful_payment(msg1)
        await process_successful_payment(msg2)

    assert mock_run.await_count == 1
    readings = await get_user_readings(502)
    assert len(readings) == 1

    payment = await get_payment_by_charge_id("tg_charge_dup_1")
    assert payment is not None
    assert payment["status"] == "completed"
    assert payment["amount_stars"] == 69
    assert payment["sku"] == "full_reading"


@pytest.mark.asyncio
async def test_successful_payment_failure_auto_compensates_user(isolated_db: str) -> None:
    # 1) Runtime exception from run_full_reading -> +1 free_spreads, status=compensated, no dup credit
    await add_user(503, "unlucky1")
    msg_err1 = _make_paid_message(user_id=503, charge_id="tg_charge_err_1", lang="ru")
    msg_err2 = _make_paid_message(user_id=503, charge_id="tg_charge_err_1", lang="ru")

    with patch(
        "bot.handlers.payment.run_full_reading",
        new=AsyncMock(side_effect=RuntimeError("LLM provider timeout")),
    ):
        await process_successful_payment(msg_err1)
        await process_successful_payment(msg_err2)

    user_503 = await get_user(503)
    assert user_503 is not None and user_503[3] == 2
    pay_err = await get_payment_by_charge_id("tg_charge_err_1")
    assert pay_err is not None and pay_err["status"] == "compensated"

    assert msg_err1.answer.await_count == 1
    assert msg_err2.answer.await_count == 0
    err_reply = msg_err1.answer.call_args.args[0]
    assert "/full_reading" in err_reply
    assert "/paysupport" in err_reply
    assert "tg_charge_err_1" in err_reply

    # 2) Non-SUCCESS trace status -> +1 free_spreads, status=compensated
    await add_user(504, "unlucky2")
    msg_fail = _make_paid_message(user_id=504, charge_id="tg_charge_fail_1", lang="en")
    failed_trace = _make_full_reading_trace("FAILED", trace_id="tid-fail-1")

    with patch("bot.handlers.payment.run_full_reading", new=AsyncMock(return_value=failed_trace)):
        await process_successful_payment(msg_fail)

    user_504 = await get_user(504)
    assert user_504 is not None and user_504[3] == 2
    pay_fail = await get_payment_by_charge_id("tg_charge_fail_1")
    assert pay_fail is not None and pay_fail["status"] == "compensated"
    fail_reply = msg_fail.answer.call_args.args[0]
    assert "/full_reading" in fail_reply
    assert "/paysupport" in fail_reply
    assert "tg_charge_fail_1" in fail_reply


@pytest.mark.asyncio
async def test_paysupport_lists_user_id_contact_and_recent_payments(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_user(505, "payer_sup")
    await record_payment_if_new(
        "tg_charge_sup_1",
        user_id=505,
        amount_stars=69,
        status="completed",
    )
    monkeypatch.setattr(bot_config, "SUPPORT_CONTACT", "@destiny_support")

    for lang_code in ("ru", "en"):
        msg = MagicMock()
        msg.from_user = MagicMock(id=505, language_code=lang_code)
        msg.answer = AsyncMock()
        await cmd_paysupport(msg)

        msg.answer.assert_awaited_once()
        text = msg.answer.call_args.args[0]
        assert msg.answer.call_args.kwargs.get("parse_mode") is None
        assert "User ID: 505" in text
        assert "@destiny_support" in text
        assert "tg_charge_sup_1" in text
        assert "69★" in text
        assert "completed" in text

    monkeypatch.setattr(bot_config, "SUPPORT_CONTACT", "")
    msg_fallback = MagicMock()
    msg_fallback.from_user = MagicMock(id=505, language_code="en")
    msg_fallback.answer = AsyncMock()
    await cmd_paysupport(msg_fallback)
    assert "User ID: 505" in msg_fallback.answer.call_args.args[0]


@pytest.mark.asyncio
async def test_admin_payments_and_refund_commands(isolated_db: str) -> None:
    await record_payment_if_new(
        "tg_charge_ref_1",
        user_id=506,
        amount_stars=69,
        sku="full_reading",
        status="completed",
    )

    msg_list = MagicMock()
    msg_list.answer = AsyncMock()
    await admin_payments(msg_list)
    list_text = msg_list.answer.call_args.args[0]
    assert "uid:506" in list_text
    assert "69★" in list_text
    assert "completed" in list_text
    assert "tg_charge_ref_1" in list_text

    # Mismatched user_id must block refund call
    msg_bad = MagicMock()
    msg_bad.bot = MagicMock()
    msg_bad.bot.refund_star_payment = AsyncMock(return_value=True)
    msg_bad.answer = AsyncMock()
    await admin_refund(
        msg_bad, CommandObject(prefix="/", command="refund", args="999 tg_charge_ref_1")
    )
    msg_bad.bot.refund_star_payment.assert_not_awaited()
    assert "не совпадает" in msg_bad.answer.call_args.args[0]

    # Valid refund executes API call, updates ledger to refunded, notifies user & admin
    msg_ok = MagicMock()
    msg_ok.bot = MagicMock()
    msg_ok.bot.refund_star_payment = AsyncMock(return_value=True)
    msg_ok.bot.send_message = AsyncMock()
    msg_ok.answer = AsyncMock()
    await admin_refund(
        msg_ok, CommandObject(prefix="/", command="refund", args="506 tg_charge_ref_1")
    )

    msg_ok.bot.refund_star_payment.assert_awaited_once_with(
        user_id=506,
        telegram_payment_charge_id="tg_charge_ref_1",
    )
    msg_ok.bot.send_message.assert_awaited_once()
    ref_row = await get_payment_by_charge_id("tg_charge_ref_1")
    assert ref_row is not None and ref_row["status"] == "refunded"
    assert "Возврат Stars выполнен" in msg_ok.answer.call_args.args[0]

    # Second refund attempt must be rejected because already refunded
    msg_dup = MagicMock()
    msg_dup.bot = MagicMock()
    msg_dup.bot.refund_star_payment = AsyncMock(return_value=True)
    msg_dup.answer = AsyncMock()
    await admin_refund(
        msg_dup, CommandObject(prefix="/", command="refund", args="506 tg_charge_ref_1")
    )
    msg_dup.bot.refund_star_payment.assert_not_awaited()
    assert "уже помечен как refunded" in msg_dup.answer.call_args.args[0]


@pytest.mark.asyncio
async def test_healthcheck_uses_db_path_env(
    isolated_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("DB_PATH", isolated_db)
    assert healthcheck.main() == 0

    missing_db = tmp_path / "missing_tarot.db"
    monkeypatch.setenv("DB_PATH", str(missing_db))
    assert healthcheck.main() == 1
    assert not missing_db.exists()
