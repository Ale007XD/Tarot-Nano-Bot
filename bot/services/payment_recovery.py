"""Startup recovery of payments interrupted by a restart or crash.

Run before polling starts: every row still `processing` then has no handler working on it.
"""

from __future__ import annotations

import logging
import time

from aiogram import Bot

from bot.database import get_processing_payments, get_user_language, update_payment_status
from bot.i18n import t

# Older rows predate this recovery and may have been delivered: a human decides.
AUTO_REFUND_MAX_AGE_SEC = 24 * 60 * 60


async def recover_stuck_payments(bot: Bot, admin_id: int) -> None:
    rows = await get_processing_payments()
    report: list[str] = []
    for charge_id, user_id, amount, sku, created_at in rows:
        line = f"uid:{user_id} | {amount}★ | {sku} | {charge_id}"
        if time.time() - created_at > AUTO_REFUND_MAX_AGE_SEC:
            report.append(f"проверить вручную: {line}")
            continue
        try:
            if not await bot.refund_star_payment(
                user_id=user_id, telegram_payment_charge_id=charge_id
            ):
                raise RuntimeError("Telegram declined the refund")
            await update_payment_status(charge_id, "refunded")
        except Exception as e:
            logging.error(f"[Recovery] refund failed for charge={charge_id}: {e}")
            report.append(f"возврат не прошёл: {line}")
            continue
        report.append(f"возвращено: {line}")
        try:
            stored_lang, _ = await get_user_language(user_id)
            lang = stored_lang or "en"
            await bot.send_message(
                user_id, t("err_payment_refunded", lang, charge_id=charge_id), parse_mode=None
            )
        except Exception as e:
            logging.warning(f"[Recovery] could not notify user={user_id}: {e}")

    if report and admin_id:
        text = "⚠️ Незавершённые платежи после перезапуска\\n\\n" + "\\n".join(report)
        try:
            await bot.send_message(admin_id, text[:4000], parse_mode=None)
        except Exception as e:
            logging.warning(f"[Recovery] admin alert failed: {e}")
