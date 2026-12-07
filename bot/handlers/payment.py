"""Payment handler — Telegram Stars pre-checkout + successful_payment → FSM run."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, PreCheckoutQuery
from pydantic import BaseModel, Field

from bot.config import LLM_MODEL
from bot.database import delete_pending_execution, save_reading
from bot.handlers.tarot import _safe_answer_media_group
from bot.i18n import lang_from_user, t
from bot.keyboards import share_after_payment_kb
from bot.tools.tarot_tools import CARDS_DIR
from bot.vm_runner import get_trace_hash, run_full_reading

router = Router(name="payment_router")


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            return await message.answer(text, parse_mode=None, **kwargs)
        raise


class OrderPayload(BaseModel):
    user_id: int
    execution_id: str
    amount: int = Field(gt=0)


@router.pre_checkout_query()
async def process_pre_checkout_query(pre_checkout_query: PreCheckoutQuery) -> None:
    try:
        OrderPayload.model_validate_json(pre_checkout_query.invoice_payload)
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

    try:
        OrderPayload.model_validate_json(successful_payment.invoice_payload)
    except Exception as e:
        logging.error(f"[Payment] Payload parse failure: {e}")
        await _safe_answer(message, t("err_payment_parse", lang))
        return

    await delete_pending_execution(user_id)

    try:
        resumed = await run_full_reading(
            user_id=user_id,
            free_spreads=1,
            model=LLM_MODEL,
            language=lang,
        )
    except Exception as e:
        logging.error(f"[Payment] run_full_reading after payment failed: {e}")
        await _safe_answer(message, t("err_payment_resume", lang))
        return

    status = str(getattr(resumed, "status", "")).upper()
    if not status.endswith("SUCCESS"):
        logging.error(f"[Payment] run ended with status={status}")
        await _safe_answer(message, t("err_payment_incomplete", lang))
        return

    cards_text = ""
    card_files: list[str] = []
    interpretation = ""
    try:
        steps = getattr(resumed, "steps", [])
        for step in steps:
            step_id = getattr(step, "step_id", "") or getattr(step, "id", "")
            out = getattr(step, "output", None)
            if step_id == "draw_spread" and isinstance(out, dict):
                cards_text = str(out.get("cards_text", ""))
                _cfs = out.get("card_files")
                if isinstance(_cfs, list):
                    card_files = [str(f) for f in _cfs]
            elif step_id == "llm_interpret" and isinstance(out, str):
                interpretation = out
            elif step_id == "llm_interpret" and isinstance(out, dict):
                interpretation = str(out.get("output", out.get("text", "")))
    except Exception as e:
        logging.error(f"[Payment] trace extraction failed: {e}")

    trace_hash = get_trace_hash(resumed)
    resumed_id = str(getattr(resumed, "trace_id", ""))

    await save_reading(
        user_id=user_id,
        spread="past_present_future",
        cards=cards_text,
        interpretation=interpretation,
        paid=1,
        execution_id=resumed_id or None,
        trace_hash=trace_hash,
    )

    image_paths = [CARDS_DIR / f for f in card_files]
    if len(image_paths) == 3 and all(p.exists() for p in image_paths):
        await _safe_answer_media_group(
            message,
            image_paths=image_paths,
            caption=t("full_reading_paid_title", lang),
        )

    msg = f"{t('full_reading_paid_title', lang)}\n\n{cards_text}\n\n{interpretation}"
    kb = share_after_payment_kb(lang, trace_hash=trace_hash or "", ref_user_id=user_id)
    if len(msg) > 4000:
        await _safe_answer(message, msg[:4000])
        await _safe_answer(message, msg[4000:], reply_markup=kb)
    else:
        await _safe_answer(message, msg, reply_markup=kb)
