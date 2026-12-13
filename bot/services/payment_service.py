from __future__ import annotations

import json
import time

from aiogram import Bot
from aiogram.types import LabeledPrice

from bot.i18n import t
from bot.services.bundles import get_bundle
from bot.services.followup import FOLLOWUP_SKU
from bot.services.pricing import get_price_stars
from bot.services.spreads import SPREAD_CLASSIC, get_spread_by_sku
from bot.services.terms import requires_terms

_READING_AMOUNT = 69


@requires_terms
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


@requires_terms
async def create_bundle_invoice(
    bot: Bot,
    user_id: int,
    sku: str,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    """Create a Stars invoice for a reading credit bundle pack (pack_3 / pack_10)."""
    spec = get_bundle(sku)
    if spec is None:
        raise ValueError(f"Unknown bundle SKU: {sku}")

    price = amount if (amount is not None and amount > 0) else get_price_stars(spec.sku)
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": f"bundle:{spec.sku}:{int(time.time())}",
            "amount": price,
            "sku": spec.sku,
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    title = spec.invoice_title_ru if is_ru else spec.invoice_title_en
    description = spec.desc_ru if is_ru else spec.desc_en
    price_label = spec.title_ru if is_ru else spec.title_en
    prices = [LabeledPrice(label=price_label, amount=price)]

    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter=f"tarot-{spec.sku}",
    )


@requires_terms
async def create_followup_invoice(
    bot: Bot,
    user_id: int,
    reading_id: int,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    """Create a Stars invoice for a 1-card clarifying follow-up reading."""
    price = amount if (amount is not None and amount > 0) else get_price_stars(FOLLOWUP_SKU)
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": f"followup:{reading_id}:{int(time.time())}",
            "amount": price,
            "sku": FOLLOWUP_SKU,
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    title = "✨ Доп. карта-уточнение" if is_ru else "✨ Clarifying Tarot Card"
    description = (
        "1 дополнительная карта из оставшейся колоды с разбором в контексте вашего расклада и вопроса"
        if is_ru
        else "1 extra clarifying card drawn from the remaining deck in context of your spread and question"
    )
    price_label = "Доп. карта-уточнение (1 карта)" if is_ru else "Clarifying Card (1 card)"
    prices = [LabeledPrice(label=price_label, amount=price)]

    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-followup",
    )


@requires_terms
async def create_year_2027_invoice(
    bot: Bot,
    user_id: int,
    dob_mmdd: str,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    """Create a Stars invoice for the full 4-sphere 2027 personal Tarot forecast."""
    price = amount if (amount is not None and amount > 0) else get_price_stars("year_2027")
    clean_dob = (dob_mmdd or "").strip()[:10] or "01.01"
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": f"year2027:{clean_dob}:{int(time.time())}",
            "amount": price,
            "sku": "year_2027",
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    title = "✨ Прогноз на 2027 год" if is_ru else "✨ 2027 Personal Forecast"
    description = (
        f"Персональный разбор 4 сфер на 2027 год ({clean_dob}): "
        "Любовь, Карьера, Рост и Главный поворот"
        if is_ru
        else (
            f"Personal 4-sphere 2027 Tarot forecast ({clean_dob}): "
            "Love, Career, Growth & Turning Point"
        )
    )
    price_label = "Прогноз 2027 (4 карты)" if is_ru else "2027 Forecast (4 cards)"
    prices = [LabeledPrice(label=price_label, amount=price)]

    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-2027",
    )


@requires_terms
async def create_pair_deep_invoice(
    bot: Bot,
    user_id: int,
    token: str,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    """Create a Stars invoice for the deep 99-Star Dual-Player Pair Reading unlock."""
    price = amount if (amount is not None and amount > 0) else get_price_stars("pair_deep")
    clean_token = (token or "").strip().lower()
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": f"pairdeep:{clean_token}:{int(time.time())}",
            "amount": price,
            "sku": "pair_deep",
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    title = "💞 Разбор пары (глубокий)" if is_ru else "💞 Deep Pair Reading"
    description = (
        "Скрытые ожидания, риски на 3 месяца и план сближения — откроется обоим участникам"
        if is_ru
        else "Hidden expectations, 3-month friction risks & alignment plan — unlocked for both"
    )
    price_label = "Глубокий парный разбор" if is_ru else "Deep Pair Analysis"
    prices = [LabeledPrice(label=price_label, amount=price)]

    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-pair-deep",
    )


@requires_terms
async def create_gift_spread_invoice(
    bot: Bot,
    user_id: int,
    recipient_name: str,
    occasion: str,
    lang: str = "en",
    amount: int | None = None,
) -> None:
    """Create a Stars invoice to gift a friend a card + 1 full 3-card reading certificate."""
    price = amount if (amount is not None and amount > 0) else get_price_stars("gift_spread")
    payload = json.dumps(
        {
            "user_id": user_id,
            "execution_id": f"giftspread:{int(time.time())}",
            "amount": price,
            "sku": "gift_spread",
        }
    )

    is_ru = (lang or "").strip().lower().startswith("ru")
    safe_name = (recipient_name or "").strip()[:30] or ("другу" if is_ru else "a friend")
    title = "🎁 Подарочный расклад Таро" if is_ru else "🎁 Gift Tarot Reading"
    description = (
        f"Подарочная карта и +1 полный расклад на вопрос для {safe_name} (повод: {occasion})"
        if is_ru
        else f"Warm Tarot support card +1 full 3-card reading certificate for {safe_name}"
    )
    price_label = "Подарочный расклад (3 карты)" if is_ru else "Gift 3-Card Reading"
    prices = [LabeledPrice(label=price_label, amount=price)]

    await bot.send_invoice(
        chat_id=user_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=prices,
        start_parameter="tarot-gift",
    )
