from __future__ import annotations

import json

from aiogram import Bot
from aiogram.types import LabeledPrice

from bot.i18n import t
from bot.services.pricing import get_price_stars
from bot.services.spreads import SPREAD_CLASSIC, get_spread_by_sku

_READING_AMOUNT = 69


async def create_reading_invoice(
    bot: Bot,
    user_id: int,
    execution_id: str,
    lang: str = "en",
    amount: int | None = None,
    sku: str = "full_reading",
) -> None:
    spec = get_spread_by_sku(sku)
    price = amount if (amount is not None and amount > 0) else get_price_stars(spec.sku)
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": execution_id,
            "amount": price,
            "sku": spec.sku,
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    if spec.key == SPREAD_CLASSIC:
        title = t("invoice_title", lang)
        description = t("invoice_description", lang)
        price_label = t("invoice_price_label", lang)
    else:
        spread_title = spec.title_ru if is_ru else spec.title_en
        raw_title = f"{spec.emoji} {spread_title}"
        title = raw_title if len(raw_title) <= 32 else spread_title[:32]
        description = spec.short_desc_ru if is_ru else spec.short_desc_en
        price_label = spread_title

    prices = [LabeledPrice(label=price_label, amount=price)]
    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-reading",
    )
