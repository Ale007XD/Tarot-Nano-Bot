from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import aiosqlite
import pytest

import bot.database as db
from bot.handlers import payment
from bot.services import terms
from bot.services.payment_recovery import recover_stuck_payments
from bot.services.payment_service import create_reading_invoice

pytestmark = pytest.mark.real_terms


def _pre_checkout(user_id: int) -> Any:
    payload = f'{{"user_id": {user_id}, "execution_id": "e", "amount": 69, "sku": "full_reading"}}'
    return SimpleNamespace(
        invoice_payload=payload,
        from_user=SimpleNamespace(id=user_id, language_code="ru"),
        total_amount=69,
        currency="XTR",
        answer=AsyncMock(),
    )


async def test_invoice_waits_for_acceptance_and_is_sent_after_it(isolated_db: str) -> None:
    bot = AsyncMock()
    await create_reading_invoice(bot, 1, "exec", lang="ru")
    bot.send_invoice.assert_not_awaited()
    bot.send_message.assert_awaited_once()

    callback: Any = SimpleNamespace(
        from_user=SimpleNamespace(id=1, language_code="ru"), answer=AsyncMock(), bot=bot
    )
    await payment.accept_terms(callback)
    assert await terms.has_accepted_terms(1)
    bot.send_invoice.assert_awaited_once()


async def test_pre_checkout_rejects_until_terms_are_accepted(isolated_db: str) -> None:
    query = _pre_checkout(2)
    await payment.process_pre_checkout_query(query)
    assert query.answer.await_args.kwargs["ok"] is False

    await db.record_terms_acceptance(2, terms.TERMS_VERSION)
    query = _pre_checkout(2)
    await payment.process_pre_checkout_query(query)
    assert query.answer.await_args.kwargs["ok"] is True


async def test_recovery_refunds_recent_and_only_reports_old(isolated_db: str) -> None:
    for charge in ("fresh", "old", "done"):
        status = "completed" if charge == "done" else "processing"
        await db.record_payment_if_new(charge, 3, 199, sku="year_2027", status=status)
    async with aiosqlite.connect(isolated_db) as conn:
        await conn.execute(
            "UPDATE payments SET created_at = 0 WHERE telegram_payment_charge_id = 'old'"
        )
        await conn.commit()

    bot = AsyncMock()
    bot.refund_star_payment.return_value = True
    await recover_stuck_payments(bot, admin_id=99)

    bot.refund_star_payment.assert_awaited_once_with(user_id=3, telegram_payment_charge_id="fresh")
    fresh = await db.get_payment_by_charge_id("fresh")
    old = await db.get_payment_by_charge_id("old")
    assert fresh is not None and fresh["status"] == "refunded"
    assert old is not None and old["status"] == "processing"
    admin_text = bot.send_message.await_args_list[-1].args[1]
    assert "old" in admin_text and "fresh" in admin_text


@pytest.mark.parametrize(
    ("amount", "refund_result", "status"),
    [(199, True, "refunded"), (199, False, "compensated"), (69, True, "compensated")],
)
async def test_failed_delivery_refunds_only_pricier_skus(
    isolated_db: str, amount: int, refund_result: bool, status: str
) -> None:
    await db.record_payment_if_new("c", 4, amount, status="processing")
    message: Any = SimpleNamespace(bot=AsyncMock(), answer=AsyncMock())
    message.bot.refund_star_payment.return_value = refund_result
    await payment._handle_failed_delivery(message, 4, None, "c", amount, "ru")
    row = await db.get_payment_by_charge_id("c")
    assert row is not None and row["status"] == status
