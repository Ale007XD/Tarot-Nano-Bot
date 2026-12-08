from __future__ import annotations

import json

from aiogram import Bot
from aiogram.types import LabeledPrice

from bot.i18n import t
from bot.services.pricing import get_price_stars

_READING_AMOUNT = 69


async def create_reading_invoice(
    bot: Bot,
    user_id: int,
    execution_id: str,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    price = amount if (amount is not None and amount > 0) else get_price_stars()
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": execution_id,
            "amount": price,
            "sku": "full_reading",
        }
    )
    prices = [LabeledPrice(label=t("invoice_price_label", lang), amount=price)]
    await bot.send_invoice(
        chat_id=user_id,
        title=t("invoice_title", lang),
        description=t("invoice_description", lang),
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-reading",
    )
