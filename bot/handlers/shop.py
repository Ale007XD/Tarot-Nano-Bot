"""Reading credit bundle packs (/packs) and promo code redemption (/promo) handler."""

from __future__ import annotations

import logging
from typing import cast

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from bot.database import add_user, get_user, log_analytics_event, redeem_promo_code
from bot.i18n import lang_from_user, t
from bot.keyboards import bundle_after_purchase_kb, packs_kb, stars_guide_kb
from bot.services.bundles import is_bundle_sku
from bot.services.payment_service import create_bundle_invoice
from bot.services.pricing import get_price_stars

router = Router(name="shop_router")

_PROMO_ERROR_KEYS: dict[str, str] = {
    "invalid_format": "promo_err_invalid",
    "not_found": "promo_err_not_found",
    "inactive": "promo_err_inactive",
    "expired": "promo_err_expired",
    "already_used": "promo_err_already_used",
    "exhausted": "promo_err_exhausted",
}


async def _safe_get_balance(user_id: int) -> int:
    try:
        row = await get_user(user_id)
        if row is None:
            return 0
        return max(0, int(row[3]))
    except Exception as e:
        logging.debug(f"[shop] balance lookup skipped: {e}")
        return 0


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[shop] log_analytics_event({event_name}) skipped: {e}")


async def _safe_callback_answer(callback: CallbackQuery) -> None:
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[shop] callback.answer ignored: {e}")


@router.message(Command("packs"))
async def cmd_packs(message: Message) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[shop] cmd_packs add_user skipped: {e}")

    balance = await _safe_get_balance(user_id)
    await message.answer(
        t("packs_menu_title", lang, balance=str(balance)),
        reply_markup=packs_kb(lang),
        parse_mode=None,
    )


@router.callback_query(lambda c: c.data == "shop:packs")
async def handle_packs_menu(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message:
        return

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[shop] handle_packs_menu add_user skipped: {e}")

    balance = await _safe_get_balance(user_id)
    await target_msg.answer(
        t("packs_menu_title", lang, balance=str(balance)),
        reply_markup=packs_kb(lang),
        parse_mode=None,
    )
    await _safe_callback_answer(callback)


@router.message(Command("stars"))
async def cmd_stars_guide(message: Message) -> None:
    """Show concise 30-second Telegram Stars top-up guide."""
    if not message.from_user:
        return
    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    await _safe_log_event(user_id, "stars_guide_opened", meta="cmd")
    await message.answer(
        t("stars_guide_text", lang),
        reply_markup=stars_guide_kb(lang),
    )


@router.callback_query(lambda c: c.data == "shop:stars_guide")
async def handle_stars_guide(callback: CallbackQuery) -> None:
    """Show concise 30-second Telegram Stars top-up guide from teaser or packs menu."""
    if not callback.from_user or not callback.message:
        return
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    await _safe_log_event(user_id, "stars_guide_opened", meta="button")
    await target_msg.answer(
        t("stars_guide_text", lang),
        reply_markup=stars_guide_kb(lang),
    )
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("buy_pack:")))
async def handle_buy_pack(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.bot or not callback.data:
        return

    sku = callback.data.split(":", 1)[1]
    if not is_bundle_sku(sku):
        await _safe_callback_answer(callback)
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_uname = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[shop] handle_buy_pack add_user skipped: {e}")

    await create_bundle_invoice(callback.bot, user_id, sku=sku, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{get_price_stars(sku)}:{sku}")
    await _safe_callback_answer(callback)


@router.message(Command("promo"))
async def cmd_promo(message: Message, command: CommandObject | None = None) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[shop] cmd_promo add_user skipped: {e}")

    raw_args = command.args if (command is not None and command.args is not None) else ""
    if not raw_args and isinstance(message.text, str):
        parts = message.text.strip().split(maxsplit=1)
        raw_args = parts[1] if len(parts) > 1 else ""
    code_input = raw_args.strip()

    if not code_input:
        await message.answer(t("promo_usage", lang), parse_mode=None)
        return

    res = await redeem_promo_code(user_id, code_input)
    if res.get("ok"):
        code = str(res["code"])
        credits = int(res["credits"])
        balance = int(res["balance"])
        await _safe_log_event(user_id, "promo_redeemed", meta=f"{code}:{credits}")
        await message.answer(
            t(
                "promo_redeemed",
                lang,
                code=code,
                credits=str(credits),
                balance=str(balance),
            ),
            reply_markup=bundle_after_purchase_kb(lang),
            parse_mode=None,
        )
        return

    reason = str(res.get("reason", "not_found"))
    err_key = _PROMO_ERROR_KEYS.get(reason, "promo_err_not_found")
    await message.answer(t(err_key, lang), parse_mode=None)
