"""Payment handler — Telegram Stars pre-checkout, successful_payment, ledger & /paysupport."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery
from pydantic import BaseModel, Field

from bot import config as bot_config
from bot.config import LLM_MODEL
from bot.database import (
    add_user,
    clear_pending_arcana_2027,
    clear_pending_followup,
    clear_pending_gift,
    clear_pending_question,
    create_gift_card,
    delete_pending_execution,
    get_pair_reading,
    get_pending_arcana_2027,
    get_pending_followup,
    get_pending_gift,
    get_pending_question,
    get_pending_reading_context,
    get_reading_by_id,
    get_user,
    get_user_language,
    get_user_payments,
    increment_free_spreads,
    log_analytics_event,
    mark_pair_deep_unlocked,
    record_payment_if_new,
    record_terms_acceptance,
    save_reading,
    update_payment_status,
)
from bot.handlers.tarot import _send_spread_cards_media
from bot.i18n import lang_from_user, t
from bot.keyboards import (
    bundle_after_purchase_kb,
    gift_share_kb,
    pair_result_kb,
    post_purchase_upsell_kb,
    share_after_payment_kb,
)
from bot.services import terms
from bot.services.bundles import get_bundle, savings_percent
from bot.services.followup import (
    FOLLOWUP_SKU,
    SPREAD_FOLLOWUP,
    draw_clarifier_card,
    generate_followup_reading,
    parse_followup_reading_id,
)
from bot.services.model_tiers import model_for_sku
from bot.services.pricing import get_price_stars
from bot.services.seasonal_viral import (
    YEAR_2027_SKU,
    draw_arcana_2027,
    draw_year_2027_spread,
    generate_year_2027_forecast,
    parse_year_2027_dob,
)
from bot.services.social_viral import (
    GIFT_SPREAD_SKU,
    PAIR_DEEP_SKU,
    draw_gift_card,
    generate_gift_message,
    generate_pair_deep_reading,
    generate_share_token,
    pair_mode_label,
    parse_pair_deep_token,
    sanitize_person_name,
)
from bot.services.spreads import (
    SPREAD_CLASSIC,
    SPREAD_PAIR_DEEP,
    SPREAD_YEAR_2027,
    get_spread_by_sku,
)
from bot.services.tarot_prompts import topic_label
from bot.tools.tarot_tools import CARDS_DIR
from bot.vm_runner import get_trace_hash, run_full_reading

router = Router(name="payment_router")


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer(text, **fallback_kwargs)
        raise


class OrderPayload(BaseModel):
    user_id: int
    execution_id: str
    amount: int = Field(gt=0)
    sku: str = "full_reading"


async def _safe_record_payment(
    *,
    telegram_payment_charge_id: str,
    user_id: int,
    amount_stars: int,
    sku: str,
    currency: str,
    execution_id: str | None,
    status: str,
) -> bool | None:
    try:
        return await record_payment_if_new(
            telegram_payment_charge_id=telegram_payment_charge_id,
            user_id=user_id,
            amount_stars=amount_stars,
            sku=sku,
            currency=currency,
            execution_id=execution_id,
            status=status,
        )
    except Exception as e:
        logging.debug(f"[Payment] ledger insert skipped: {e}")
        return None


async def _safe_update_payment_status(
    charge_id: str,
    status: str,
    execution_id: str | None = None,
) -> None:
    if not charge_id:
        return
    try:
        await update_payment_status(charge_id, status, execution_id=execution_id)
    except Exception as e:
        logging.debug(f"[Payment] ledger update skipped: {e}")


async def _safe_compensate_user(user_id: int, username: str | None) -> bool:
    try:
        await add_user(user_id, username)
        await increment_free_spreads(user_id, 1)
        return True
    except Exception as e:
        logging.error(f"[Payment] auto-compensation failed for user={user_id}: {e}")
        return False


async def _handle_failed_delivery(
    message: Message,
    user_id: int,
    username: str | None,
    charge_id: str,
    amount_stars: int,
    lang: str,
) -> None:
    """Paid but not delivered: refund Stars above the classic price, else credit a reading.

    A credit is one classic reading, so it would short-change pricier SKUs. If the refund
    call fails, the credit is still given.
    """
    if charge_id and message.bot and amount_stars > get_price_stars("full_reading"):
        refunded = False
        try:
            refunded = (
                await message.bot.refund_star_payment(
                    user_id=user_id, telegram_payment_charge_id=charge_id
                )
                is True
            )
        except Exception as e:
            logging.error(f"[Payment] auto-refund failed for charge={charge_id}: {e}")
        if refunded:
            await _safe_update_payment_status(charge_id, "refunded")
            await _safe_answer(
                message, t("err_payment_refunded", lang, charge_id=charge_id), parse_mode=None
            )
            return

    compensated = await _safe_compensate_user(user_id, username)
    await _safe_update_payment_status(charge_id, "compensated" if compensated else "failed")
    err_key = "err_payment_compensated" if compensated else "err_payment_failed_with_id"
    await _safe_answer(message, t(err_key, lang, charge_id=charge_id or "n/a"), parse_mode=None)


@router.message(Command("terms"))
async def cmd_terms(message: Message) -> None:
    if not message.from_user:
        return
    lang = lang_from_user(message.from_user)
    accepted = await terms.has_accepted_terms(message.from_user.id)
    await _safe_answer(
        message,
        t("terms_text", lang),
        reply_markup=None if accepted else terms.terms_keyboard(lang),
        parse_mode=None,
    )


@router.callback_query(F.data == terms.ACCEPT_CALLBACK)
async def accept_terms(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    await record_terms_acceptance(user_id, terms.TERMS_VERSION)
    send_invoice = terms.pop_pending_invoice(user_id)
    await callback.answer(t("terms_accepted", lang))
    if send_invoice is not None:
        await send_invoice()
    elif callback.bot:
        await callback.bot.send_message(user_id, t("terms_accepted_retry", lang), parse_mode=None)


async def _safe_get_pending_reading_context(
    user_id: int,
) -> tuple[str | None, str | None, str] | None:
    try:
        return await get_pending_reading_context(user_id)
    except Exception:
        try:
            q = await get_pending_question(user_id)
            return (q[0], q[1], SPREAD_CLASSIC) if q is not None else None
        except Exception as e:
            logging.debug(f"[Payment] get_pending_question skipped: {e}")
            return None


async def _safe_clear_pending_question(user_id: int) -> None:
    try:
        await clear_pending_question(user_id)
    except Exception as e:
        logging.debug(f"[Payment] clear_pending_question skipped: {e}")


async def _safe_get_pending_followup(user_id: int) -> tuple[int, str | None] | None:
    try:
        return await get_pending_followup(user_id)
    except Exception as e:
        logging.debug(f"[Payment] get_pending_followup skipped: {e}")
        return None


async def _safe_clear_pending_followup(user_id: int) -> None:
    try:
        await clear_pending_followup(user_id)
    except Exception as e:
        logging.debug(f"[Payment] clear_pending_followup skipped: {e}")


async def _safe_get_reading_by_id(reading_id: int) -> dict[str, Any] | None:
    try:
        return await get_reading_by_id(reading_id)
    except Exception as e:
        logging.debug(f"[Payment] get_reading_by_id skipped: {e}")
        return None


async def _safe_log_event(
    user_id: int,
    event_name: str,
    *,
    meta: str | None = None,
) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[Payment] log_analytics_event({event_name}) skipped: {e}")


@router.message(Command("paysupport"))
async def cmd_paysupport(message: Message) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)

    contact = str(getattr(bot_config, "SUPPORT_CONTACT", "") or "").strip()
    contact_line = (
        t("paysupport_contact_line", lang, contact=contact)
        if contact
        else t("paysupport_contact_fallback", lang)
    )

    try:
        payments = await get_user_payments(user_id, limit=3)
    except Exception as e:
        logging.debug(f"[Payment] paysupport ledger lookup skipped: {e}")
        payments = []

    lines = [
        t("paysupport_header", lang),
        "",
        f"User ID: {user_id}",
        contact_line,
        "",
    ]
    if payments:
        lines.append(t("paysupport_recent_title", lang))
        for item in payments:
            lines.append(
                f"• {item['amount_stars']}★ | {item['status']} | "
                f"ID: {item['telegram_payment_charge_id']}"
            )
    else:
        lines.append(t("paysupport_no_payments", lang))

    await _safe_answer(message, "\n".join(lines), parse_mode=None)


@router.pre_checkout_query()
async def process_pre_checkout_query(pre_checkout_query: PreCheckoutQuery) -> None:
    try:
        payload = OrderPayload.model_validate_json(pre_checkout_query.invoice_payload)

        from_user = getattr(pre_checkout_query, "from_user", None)
        pq_user_id = getattr(from_user, "id", None)
        if (
            isinstance(pq_user_id, int)
            and not isinstance(pq_user_id, bool)
            and pq_user_id != payload.user_id
        ):
            raise ValueError(f"user_id mismatch: {pq_user_id} != {payload.user_id}")

        pq_amount = getattr(pre_checkout_query, "total_amount", None)
        if (
            isinstance(pq_amount, int)
            and not isinstance(pq_amount, bool)
            and pq_amount != payload.amount
        ):
            raise ValueError(f"amount mismatch: {pq_amount} != {payload.amount}")

        pq_currency = getattr(pre_checkout_query, "currency", None)
        if isinstance(pq_currency, str) and pq_currency != "XTR":
            raise ValueError(f"unsupported currency: {pq_currency}")

        if not await terms.has_accepted_terms(payload.user_id):
            lang = lang_from_user(from_user) if from_user else "en"
            await pre_checkout_query.answer(
                ok=False, error_message=t("terms_required_precheckout", lang)
            )
            return

        await pre_checkout_query.answer(ok=True)
    except Exception as e:
        logging.error(f"[Payment] PreCheckoutQuery validation failure: {e}")
        await pre_checkout_query.answer(
            ok=False,
            error_message="Payment validation error. Please try again.",
        )


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    successful_payment = message.successful_payment
    if not message.from_user or not successful_payment:
        return

    lang = lang_from_user(message.from_user)
    user_id = message.from_user.id
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None

    try:
        payload = OrderPayload.model_validate_json(successful_payment.invoice_payload)
    except Exception as e:
        logging.error(f"[Payment] Payload parse failure: {e}")
        await _safe_answer(message, t("err_payment_parse", lang), parse_mode=None)
        return

    if payload.user_id != user_id:
        logging.error(
            f"[Payment] Payload user_id mismatch: payload={payload.user_id}, sender={user_id}"
        )
        await _safe_answer(message, t("err_payment_parse", lang), parse_mode=None)
        return

    raw_charge = getattr(successful_payment, "telegram_payment_charge_id", None)
    charge_id = raw_charge.strip() if isinstance(raw_charge, str) else ""

    raw_amount = getattr(successful_payment, "total_amount", None)
    if isinstance(raw_amount, int) and not isinstance(raw_amount, bool) and raw_amount > 0:
        if raw_amount != payload.amount:
            logging.warning(
                f"[Payment] Amount mismatch after charge: paid={raw_amount}, payload={payload.amount}"
            )
        amount_stars = raw_amount
    else:
        amount_stars = payload.amount

    raw_currency = getattr(successful_payment, "currency", None)
    currency = raw_currency if isinstance(raw_currency, str) and raw_currency else "XTR"

    if charge_id:
        recorded = await _safe_record_payment(
            telegram_payment_charge_id=charge_id,
            user_id=user_id,
            amount_stars=amount_stars,
            sku=payload.sku,
            currency=currency,
            execution_id=payload.execution_id,
            status="processing",
        )
        if recorded is False:
            logging.info(f"[Payment] Duplicate charge_id ignored: {charge_id}")
            return

    bundle = get_bundle(payload.sku)
    if bundle is not None:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[Payment] bundle add_user skipped: {e}")
        await increment_free_spreads(user_id, amount=bundle.credits)
        user_row = await get_user(user_id)
        new_balance = int(user_row[3]) if user_row is not None else bundle.credits
        await _safe_update_payment_status(
            charge_id,
            "completed",
            execution_id=payload.execution_id,
        )
        await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{bundle.sku}")
        bundle_title = bundle.title_ru if lang == "ru" else bundle.title_en
        await _safe_answer(
            message,
            t(
                "bundle_paid_success",
                lang,
                title=bundle_title,
                credits=str(bundle.credits),
                balance=str(new_balance),
            ),
            reply_markup=bundle_after_purchase_kb(lang),
            parse_mode=None,
        )
        return

    if payload.sku == FOLLOWUP_SKU:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[Payment] followup add_user skipped: {e}")

        pending_fu = await _safe_get_pending_followup(user_id)
        parent_reading_id = (
            pending_fu[0]
            if pending_fu is not None
            else parse_followup_reading_id(payload.execution_id)
        )
        followup_question = pending_fu[1] if pending_fu is not None else None
        parent_reading = (
            await _safe_get_reading_by_id(parent_reading_id)
            if parent_reading_id is not None
            else None
        )
        if parent_reading is not None and int(parent_reading["user_id"]) != user_id:
            parent_reading = None

        parent_spread = (
            str(parent_reading["spread"]) if parent_reading is not None else SPREAD_CLASSIC
        )
        parent_cards = str(parent_reading["cards"]) if parent_reading is not None else ""
        parent_interp = str(parent_reading["interpretation"]) if parent_reading is not None else ""

        drawn = draw_clarifier_card(parent_cards or None)
        card_name = str(drawn["card_name"])
        card_file = str(drawn["card_file"])

        try:
            interpretation = await generate_followup_reading(
                parent_spread=parent_spread,
                parent_cards=parent_cards,
                parent_interpretation=parent_interp,
                clarifier_card=card_name,
                question=followup_question,
                language=lang,
            )
        except Exception as e:
            logging.error(f"[Payment] generate_followup_reading after payment failed: {e}")
            await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
            return

        raw_fu_id: object = await save_reading(
            user_id=user_id,
            spread=SPREAD_FOLLOWUP,
            cards=f"Clarifier: {card_name}",
            interpretation=interpretation,
            paid=1,
            execution_id=payload.execution_id,
            trace_hash=None,
        )
        followup_reading_id = (
            raw_fu_id
            if isinstance(raw_fu_id, int) and not isinstance(raw_fu_id, bool) and raw_fu_id > 0
            else None
        )
        await _safe_clear_pending_followup(user_id)
        await _safe_update_payment_status(
            charge_id,
            "completed",
            execution_id=payload.execution_id,
        )
        await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{FOLLOWUP_SKU}")
        await _safe_log_event(user_id, "followup_completed", meta=str(parent_reading_id or 0))

        title_line = t("followup_paid_title", lang)
        await _send_spread_cards_media(
            message,
            image_paths=[CARDS_DIR / card_file],
            caption=title_line,
        )

        msg_parts = [title_line]
        if followup_question:
            msg_parts.append(t("reading_question_header", lang, question=followup_question))
        msg_parts.extend([f"🃏 {card_name}", interpretation])
        msg = "\n\n".join(msg_parts)

        kb = share_after_payment_kb(
            lang,
            ref_user_id=user_id,
            reading_id=followup_reading_id,
            allow_followup=False,
        )
        if len(msg) > 4000:
            await _safe_answer(message, msg[:4000])
            await _safe_answer(message, msg[4000:], reply_markup=kb)
        else:
            await _safe_answer(message, msg, reply_markup=kb)
        return

    if payload.sku == YEAR_2027_SKU:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[Payment] year_2027 add_user skipped: {e}")

        pending_dob_row: tuple[str, int] | None = None
        try:
            pending_dob_row = await get_pending_arcana_2027(user_id)
        except Exception as e:
            logging.debug(f"[Payment] get_pending_arcana_2027 skipped: {e}")

        dob_mmdd = (
            pending_dob_row[0]
            if pending_dob_row is not None
            else (parse_year_2027_dob(payload.execution_id) or "01.01")
        )
        anchor = draw_arcana_2027(dob_mmdd, lang=lang)
        anchor_idx = int(anchor["arcana_index"])
        spread_data = draw_year_2027_spread(anchor_idx)
        cards_text = str(spread_data["cards_text"])
        sphere_files = [str(f) for f in spread_data["card_files"]]
        anchor_card_name = str(anchor["card_name"])
        cards_storage = f"2027 Anchor ({dob_mmdd}): {anchor_card_name}\n{cards_text}"

        try:
            interpretation = await generate_year_2027_forecast(
                dob_mmdd=dob_mmdd,
                anchor_card_en=str(anchor["card_name_en"]),
                anchor_card_ru=str(anchor["card_name_ru"]),
                cards_text=cards_text,
                spread_cards=[str(card) for card in spread_data["cards"]],
                language=lang,
            )
        except Exception as e:
            logging.error(f"[Payment] generate_year_2027_forecast failed: {e}")
            await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
            return

        year_trace_hash = hashlib.sha256(
            f"{user_id}:{dob_mmdd}:{cards_storage}:{payload.execution_id}".encode()
        ).hexdigest()
        raw_y_id: object = await save_reading(
            user_id=user_id,
            spread=SPREAD_YEAR_2027,
            cards=cards_storage,
            interpretation=interpretation,
            paid=1,
            execution_id=payload.execution_id,
            trace_hash=year_trace_hash,
        )
        year_reading_id = (
            raw_y_id
            if isinstance(raw_y_id, int) and not isinstance(raw_y_id, bool) and raw_y_id > 0
            else None
        )
        try:
            await clear_pending_arcana_2027(user_id)
        except Exception as e:
            logging.debug(f"[Payment] clear_pending_arcana_2027 skipped: {e}")
        await _safe_update_payment_status(
            charge_id,
            "completed",
            execution_id=payload.execution_id,
        )
        await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{YEAR_2027_SKU}")
        await _safe_log_event(user_id, "year_2027_completed", meta=dob_mmdd)

        title_line = t("year_2027_paid_title", lang, dob=dob_mmdd)
        media_files = [CARDS_DIR / str(anchor["card_file"]), *[CARDS_DIR / f for f in sphere_files]]
        await _send_spread_cards_media(message, image_paths=media_files, caption=title_line)

        msg_parts = [
            title_line,
            t("year_2027_anchor_line", lang, card=anchor_card_name),
            cards_text,
            interpretation,
            t("reading_seal_line", lang, seal=year_trace_hash[:8].upper()),
        ]
        msg = "\n\n".join(msg_parts)
        kb = share_after_payment_kb(
            lang,
            trace_hash=year_trace_hash,
            ref_user_id=user_id,
            reading_id=year_reading_id,
            allow_followup=True,
            view_hash=year_trace_hash[:8],
        )
        if len(msg) > 4000:
            await _safe_answer(message, msg[:4000])
            await _safe_answer(message, msg[4000:], reply_markup=kb)
        else:
            await _safe_answer(message, msg, reply_markup=kb)
        return

    if payload.sku == PAIR_DEEP_SKU:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[Payment] pair_deep add_user skipped: {e}")

        token = parse_pair_deep_token(payload.execution_id)
        pair = await get_pair_reading(token) if token is not None else None
        if token is None or pair is None or str(pair["status"]) != "completed":
            await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
            return

        partner_disp = str(
            pair.get("partner_name") or ("Участник 2" if lang == "ru" else "Person B")
        )
        topic = str(pair["topic"]) if pair.get("topic") else None
        try:
            deep_text = await generate_pair_deep_reading(
                creator_name=str(pair["creator_name"]),
                partner_name=partner_disp,
                mode=str(pair["mode"]),
                cards_a=str(pair["cards_a"]),
                cards_b=str(pair.get("cards_b") or ""),
                topic=topic,
                language=lang,
            )
        except Exception as e:
            logging.error(f"[Payment] generate_pair_deep_reading failed: {e}")
            await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
            return

        await mark_pair_deep_unlocked(token, user_id, deep_text)
        await save_reading(
            user_id=user_id,
            spread=SPREAD_PAIR_DEEP,
            cards=f"{pair['cards_a']}\n---\n{pair.get('cards_b') or ''}",
            interpretation=deep_text,
            paid=1,
            execution_id=payload.execution_id,
            trace_hash=None,
        )
        await _safe_update_payment_status(
            charge_id,
            "completed",
            execution_id=payload.execution_id,
        )
        await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{PAIR_DEEP_SKU}")
        await _safe_log_event(user_id, "pair_deep_completed", meta=token)

        header = t(
            "pair_deep_header",
            lang,
            mode=pair_mode_label(str(pair["mode"]), lang),
            creator_name=str(pair["creator_name"]),
            partner_name=partner_disp,
        )
        msg = f"{header}\n\n{deep_text}"
        kb = pair_result_kb(lang, token, deep_unlocked=True)
        if len(msg) > 4000:
            await _safe_answer(message, msg[:4000])
            await _safe_answer(message, msg[4000:], reply_markup=kb)
        else:
            await _safe_answer(message, msg, reply_markup=kb)

        creator_id = int(pair["creator_id"])
        raw_partner_id = pair.get("partner_id")
        partner_id = int(raw_partner_id) if raw_partner_id is not None else None
        other_id = partner_id if user_id == creator_id else creator_id
        if other_id is not None and other_id != user_id and message.bot is not None:
            other_lang = str(pair.get("language") or lang)
            try:
                other_pref_lang, _ = await get_user_language(other_id)
                if other_pref_lang:
                    other_lang = other_pref_lang
            except Exception as e:
                logging.debug(f"[Payment] get_user_language(other_id={other_id}) skipped: {e}")

            first_raw: object = getattr(message.from_user, "first_name", None)
            buyer_raw = first_raw if isinstance(first_raw, str) and first_raw.strip() else username
            buyer_name = sanitize_person_name(
                buyer_raw,
                "Участник" if other_lang == "ru" else "Partner",
            )
            other_header = t(
                "pair_deep_header",
                other_lang,
                mode=pair_mode_label(str(pair["mode"]), other_lang),
                creator_name=str(pair["creator_name"]),
                partner_name=partner_disp,
            )
            notify_msg = (
                t("pair_deep_partner_notify", other_lang, buyer_name=buyer_name)
                + f"\n\n{other_header}\n\n{deep_text}"
            )
            other_kb = pair_result_kb(other_lang, token, deep_unlocked=True)
            try:
                await message.bot.send_message(
                    other_id,
                    notify_msg[:4000],
                    reply_markup=other_kb,
                )
            except TelegramBadRequest as e:
                if "can't parse entities" in str(e).lower():
                    try:
                        await message.bot.send_message(
                            other_id,
                            notify_msg[:4000],
                            reply_markup=other_kb,
                            parse_mode=None,
                        )
                    except Exception as inner_e:
                        logging.debug(f"[Payment] pair partner notify fallback failed: {inner_e}")
                else:
                    logging.debug(f"[Payment] pair partner notify skipped: {e}")
            except Exception as e:
                logging.debug(f"[Payment] pair partner notify skipped: {e}")
        return

    if payload.sku == GIFT_SPREAD_SKU:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[Payment] gift_spread add_user skipped: {e}")

        pending_gift = await get_pending_gift(user_id)
        default_recip = "Другу" if lang == "ru" else "Friend"
        recipient_name = (
            pending_gift[0]
            if pending_gift is not None and pending_gift[0].strip()
            else default_recip
        )
        occasion = pending_gift[1] if pending_gift is not None else "support"

        first_raw = getattr(message.from_user, "first_name", None)
        sender_raw = first_raw if isinstance(first_raw, str) and first_raw.strip() else username
        sender_name = sanitize_person_name(
            sender_raw,
            "Друг" if lang == "ru" else "A friend",
        )
        token = generate_share_token()
        drawn = draw_gift_card(token)
        card_name = str(drawn["card_name"])
        card_file = str(drawn["card_file"])

        try:
            blessing = await generate_gift_message(
                sender_name=sender_name,
                recipient_name=recipient_name,
                occasion=occasion,
                card_name=card_name,
                language=lang,
            )
            await create_gift_card(
                token=token,
                sender_id=user_id,
                sender_name=sender_name,
                recipient_name=recipient_name,
                occasion=occasion,
                language=lang,
                card_name=card_name,
                card_file=card_file,
                message_text=blessing,
                bonus_spreads=1,
                paid=1,
            )
        except Exception as e:
            logging.error(f"[Payment] gift_spread creation failed: {e}")
            await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
            return

        await clear_pending_gift(user_id)
        await _safe_update_payment_status(
            charge_id,
            "completed",
            execution_id=payload.execution_id,
        )
        await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{GIFT_SPREAD_SKU}")
        await _safe_log_event(user_id, "gift_created", meta=f"paid:{occasion}")

        await _send_spread_cards_media(
            message,
            image_paths=[CARDS_DIR / card_file],
            caption=f"🎁 {recipient_name}",
        )
        msg = t(
            "gift_ready_paid",
            lang,
            recipient=recipient_name,
            card=card_name,
            message=blessing,
        )
        await _safe_answer(
            message,
            msg,
            reply_markup=gift_share_kb(lang, token, occasion=occasion, is_paid=True),
        )
        return

    await delete_pending_execution(user_id)
    pending_ctx = await _safe_get_pending_reading_context(user_id)
    pending_topic, pending_question, pending_spread = (
        pending_ctx if pending_ctx is not None else (None, None, SPREAD_CLASSIC)
    )
    spec = get_spread_by_sku(payload.sku)
    if pending_spread != spec.key:
        pending_topic = None
        pending_question = None
    tier_model = model_for_sku(spec.key, default=LLM_MODEL)

    try:
        if spec.key != SPREAD_CLASSIC:
            resumed = await run_full_reading(
                user_id=user_id,
                free_spreads=1,
                model=tier_model,
                language=lang,
                question=pending_question,
                topic=pending_topic,
                spread_type=spec.key,
            )
        elif pending_topic is not None or pending_question is not None:
            resumed = await run_full_reading(
                user_id=user_id,
                free_spreads=1,
                model=tier_model,
                language=lang,
                question=pending_question,
                topic=pending_topic,
            )
        else:
            resumed = await run_full_reading(
                user_id=user_id,
                free_spreads=1,
                model=tier_model,
                language=lang,
            )
    except Exception as e:
        logging.error(f"[Payment] run_full_reading after payment failed: {e}")
        await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
        return

    status = str(getattr(resumed, "status", "")).upper()
    if not status.endswith("SUCCESS"):
        logging.error(f"[Payment] run ended with status={status}")
        await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
        return

    crisis_message: str | None = None
    cards_text = ""
    card_files: list[str] = []
    interpretation = ""
    try:
        steps = getattr(resumed, "steps", [])
        for step in steps:
            step_id = getattr(step, "step_id", "") or getattr(step, "id", "")
            out = getattr(step, "output", None)
            if isinstance(out, dict) and (
                step_id == "crisis_response" or out.get("action") == "CRISIS_SUPPORT"
            ):
                crisis_message = str(out.get("message", "")).strip() or None
            elif step_id == "draw_spread" and isinstance(out, dict):
                cards_text = str(out.get("cards_text", ""))
                _cfs = out.get("card_files")
                if isinstance(_cfs, list):
                    card_files = [str(f) for f in _cfs]
            elif step_id == "enforce_safety" and isinstance(out, str):
                interpretation = out
            elif step_id in ("llm_interpret", "llm_interpret_no_verdict") and isinstance(out, str):
                if not interpretation:
                    interpretation = out
            elif step_id in ("llm_interpret", "llm_interpret_no_verdict") and isinstance(out, dict):
                if not interpretation:
                    interpretation = str(out.get("output", out.get("text", "")))
    except Exception as e:
        logging.error(f"[Payment] trace extraction failed: {e}")

    if crisis_message:
        await _safe_clear_pending_question(user_id)
        await _safe_log_event(user_id, "safety_crisis_redirect", meta=payload.sku)
        await _safe_answer(message, crisis_message)
        await _handle_failed_delivery(message, user_id, username, charge_id, amount_stars, lang)
        return

    trace_hash = get_trace_hash(resumed)
    resumed_id = str(getattr(resumed, "trace_id", ""))

    raw_reading_id: object = await save_reading(
        user_id=user_id,
        spread=spec.key,
        cards=cards_text,
        interpretation=interpretation,
        paid=1,
        execution_id=resumed_id or None,
        trace_hash=trace_hash,
    )
    reading_id = (
        raw_reading_id
        if isinstance(raw_reading_id, int)
        and not isinstance(raw_reading_id, bool)
        and raw_reading_id > 0
        else None
    )
    await _safe_update_payment_status(
        charge_id,
        "completed",
        execution_id=resumed_id or payload.execution_id,
    )
    await _safe_log_event(user_id, "payment_success", meta=f"{amount_stars}:{payload.sku}")
    await _safe_clear_pending_question(user_id)

    if spec.key == SPREAD_CLASSIC:
        title_line = t("full_reading_paid_title", lang)
    else:
        spread_title = spec.title_ru if lang == "ru" else spec.title_en
        title_line = t("spread_paid_title", lang, emoji=spec.emoji, title=spread_title)

    image_paths = [CARDS_DIR / f for f in card_files]
    await _send_spread_cards_media(message, image_paths=image_paths, caption=title_line)

    msg_parts = [title_line]
    if pending_question:
        msg_parts.append(t("reading_question_header", lang, question=pending_question))
    elif pending_topic and pending_topic != "general":
        msg_parts.append(t("reading_topic_header", lang, topic=topic_label(pending_topic, lang)))
    msg_parts.extend([cards_text, interpretation])
    if trace_hash:
        msg_parts.append(t("reading_seal_line", lang, seal=trace_hash[:8].upper()))
    msg = "\n\n".join(msg_parts)

    kb = share_after_payment_kb(
        lang,
        trace_hash=trace_hash or "",
        ref_user_id=user_id,
        reading_id=reading_id,
        allow_followup=True,
        view_hash=trace_hash[:8] if trace_hash else None,
    )
    if len(msg) > 4000:
        await _safe_answer(message, msg[:4000])
        await _safe_answer(message, msg[4000:], reply_markup=kb)
    else:
        await _safe_answer(message, msg, reply_markup=kb)

    await _maybe_send_post_purchase_upsell(
        message,
        user_id=user_id,
        lang=lang,
        paid_sku=payload.sku,
    )


_SINGLE_SPREAD_UPSELL_SKUS: frozenset[str] = frozenset(
    {"full_reading", "yes_no", "choice_ab", "love_deep"}
)


async def _maybe_send_post_purchase_upsell(
    message: Message,
    *,
    user_id: int,
    lang: str,
    paid_sku: str,
) -> None:
    """Offer discounted 3/10-reading packs right after a single paid spread when balance is 0."""
    if paid_sku not in _SINGLE_SPREAD_UPSELL_SKUS:
        return
    try:
        user_row = await get_user(user_id)
        if user_row is None or int(user_row[3]) > 0:
            return
    except Exception as e:
        logging.debug(f"[Payment] post-purchase upsell balance check skipped: {e}")
        return

    single_price = get_price_stars("full_reading")
    price3 = get_price_stars("pack_3")
    price10 = get_price_stars("pack_10")
    disc3 = savings_percent(price3, 3, single_price)
    disc10 = savings_percent(price10, 10, single_price)
    upsell_text = t(
        "post_purchase_upsell_text",
        lang,
        price3=str(price3),
        disc3=str(disc3),
        price10=str(price10),
        disc10=str(disc10),
    )
    try:
        await _safe_answer(
            message,
            upsell_text,
            reply_markup=post_purchase_upsell_kb(lang),
        )
        await _safe_log_event(user_id, "post_purchase_upsell_shown", meta=paid_sku)
    except Exception as e:
        logging.debug(f"[Payment] post-purchase upsell send skipped: {e}")
