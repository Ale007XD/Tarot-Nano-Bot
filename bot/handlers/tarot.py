"""Tarot handler — Card of the Day and Full Reading via FSM vm_runner."""

from __future__ import annotations

import datetime
import inspect
import logging
from pathlib import Path
from typing import Any, cast

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.types.media_union import MediaUnion
from aiogram.utils.media_group import MediaGroupBuilder

from bot.config import LLM_MODEL, TAROT_SALT
from bot.database import (
    activate_referral,
    add_user,
    decrement_free_spreads,
    get_cached_card_of_day,
    get_user,
    save_card_of_day_cache,
    save_pending_execution,
    save_reading,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import paywall_kb, share_kb
from bot.tools.tarot_tools import CARDS_DIR
from bot.vm_runner import get_trace_hash, run_card_of_day, run_full_reading

router = Router()

_SUSPENDED = "SUSPENDED"
_SUCCESS = "SUCCESS"


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            return await message.answer(text, parse_mode=None, **kwargs)
        raise


async def _safe_answer_photo(message: Message, photo: FSInputFile, **kwargs: Any) -> Any:
    try:
        return await _maybe_await(message.answer_photo(photo=photo, **kwargs))
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            return await _maybe_await(message.answer_photo(photo=photo, parse_mode=None, **kwargs))
        raise


async def _safe_answer_media_group(
    message: Message,
    image_paths: list[Path],
    caption: str,
) -> None:
    builder = MediaGroupBuilder(caption=caption)
    for p in image_paths:
        builder.add_photo(media=FSInputFile(p))
    media = cast("list[MediaUnion]", builder.build())
    try:
        await _maybe_await(message.answer_media_group(media=media))
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            plain_builder = MediaGroupBuilder()
            for idx, p in enumerate(image_paths):
                if idx == 0:
                    plain_builder.add_photo(media=FSInputFile(p), caption=caption, parse_mode=None)
                else:
                    plain_builder.add_photo(media=FSInputFile(p))
            plain_media = cast("list[MediaUnion]", plain_builder.build())
            await _maybe_await(message.answer_media_group(media=plain_media))
        else:
            raise


async def _safe_callback_answer(callback: CallbackQuery) -> None:
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        logging.debug(f"[tarot] callback.answer ignored: {e}")


def _extract_card_of_day(trace: object) -> tuple[str, str, str | None] | None:
    try:
        steps = getattr(trace, "steps", [])
        card_name = ""
        card_file: str | None = None
        interpretation = ""
        for step in steps:
            step_id = getattr(step, "step_id", "") or getattr(step, "id", "")
            out = getattr(step, "output", None)
            if step_id == "draw_card" and isinstance(out, dict):
                card_name = str(out.get("card_name", ""))
                _cf = out.get("card_file")
                card_file = str(_cf) if _cf else None
            elif step_id == "llm_interpret" and isinstance(out, str):
                interpretation = out
            elif step_id == "llm_interpret" and isinstance(out, dict):
                interpretation = str(out.get("output", out.get("text", "")))
        if card_name:
            return card_name, interpretation, card_file
        return None
    except Exception:
        return None


def _extract_full_reading(trace: object) -> tuple[str, str, list[str]] | None:
    try:
        steps = getattr(trace, "steps", [])
        cards_text = ""
        card_files: list[str] = []
        interpretation = ""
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
        if cards_text or interpretation:
            return cards_text, interpretation, card_files
        return None
    except Exception:
        return None


async def _maybe_activate_referral(
    target_message: Message,
    user_id: int,
    lang: str,
) -> None:
    """Credit referrer once the invited friend draws their first Card of the Day."""
    try:
        referrer_id = await activate_referral(user_id)
    except Exception as e:
        logging.debug(f"[tarot] referral activation skipped: {e}")
        return

    if referrer_id is None:
        return

    bot_obj = getattr(target_message, "bot", None)
    send_fn = getattr(bot_obj, "send_message", None)
    if bot_obj is None or not callable(send_fn):
        return

    try:
        await _maybe_await(send_fn(referrer_id, t("referral_reward_notify", lang), parse_mode=None))
    except Exception as e:
        logging.debug(f"[tarot] could not notify referrer {referrer_id}: {e}")


async def _send_card_of_day_response(
    target_message: Message,
    lang: str,
    card_name: str,
    interpretation: str,
    card_file: str | None,
) -> None:
    caption = (
        f"{t('card_of_day_title', lang)}\n\n"
        f"**{card_name}**\n\n"
        f"{interpretation}\n\n"
        f"{t('card_of_day_upsell', lang)}"
    )

    image_path = CARDS_DIR / card_file if card_file else None
    if image_path and image_path.exists() and len(caption) <= 1024:
        await _safe_answer_photo(
            target_message,
            photo=FSInputFile(image_path),
            caption=caption,
            reply_markup=paywall_kb(lang),
        )
    elif image_path and image_path.exists():
        # caption too long for a photo (1024 char limit) — send photo then text
        await _safe_answer_photo(target_message, photo=FSInputFile(image_path))
        await _safe_answer(target_message, caption, reply_markup=paywall_kb(lang))
    else:
        logging.warning(f"[tarot] card image missing: {image_path}")
        await _safe_answer(target_message, caption, reply_markup=paywall_kb(lang))


async def _execute_card_of_day(
    target_message: Message,
    user_id: int,
    lang: str,
) -> None:
    execution_date = datetime.date.today().isoformat()

    try:
        cached = await get_cached_card_of_day(user_id, execution_date, lang)
    except Exception as e:
        logging.debug(f"[tarot] card_of_day cache lookup skipped: {e}")
        cached = None

    if cached is not None:
        card_name, interpretation, card_file, _ = cached
        await _send_card_of_day_response(
            target_message,
            lang=lang,
            card_name=card_name,
            interpretation=interpretation,
            card_file=card_file,
        )
        return

    try:
        trace = await run_card_of_day(
            user_id=user_id,
            execution_date=execution_date,
            salt=TAROT_SALT,
            model=LLM_MODEL,
            language=lang,
        )
    except Exception as e:
        logging.error(f"[tarot] run_card_of_day failed: {e}")
        await _safe_answer(target_message, t("err_card_failed", lang))
        return

    status = str(getattr(trace, "status", "")).upper()
    if not status.endswith(_SUCCESS):
        await _safe_answer(target_message, t("err_card_unavailable", lang))
        return

    result = _extract_card_of_day(trace)
    if result is None:
        await _safe_answer(target_message, t("err_card_extract", lang))
        return

    card_name, interpretation, card_file = result
    trace_hash = get_trace_hash(trace)
    execution_id = str(getattr(trace, "trace_id", ""))

    await save_reading(
        user_id=user_id,
        spread="card_of_the_day",
        cards=card_name,
        interpretation=interpretation,
        paid=0,
        execution_id=execution_id or None,
        trace_hash=trace_hash,
    )
    try:
        await save_card_of_day_cache(
            user_id=user_id,
            execution_date=execution_date,
            language=lang,
            card_name=card_name,
            interpretation=interpretation,
            card_file=card_file,
            execution_id=execution_id or None,
            trace_hash=trace_hash,
        )
    except Exception as e:
        logging.debug(f"[tarot] card_of_day cache save skipped: {e}")

    await _maybe_activate_referral(target_message, user_id=user_id, lang=lang)
    await _send_card_of_day_response(
        target_message,
        lang=lang,
        card_name=card_name,
        interpretation=interpretation,
        card_file=card_file,
    )


async def _execute_full_reading(
    target_message: Message,
    bot: Bot,
    user_id: int,
    lang: str,
    *,
    ensure_registered: bool = False,
    username: str | None = None,
) -> None:
    user = await get_user(user_id)
    if user is None and ensure_registered:
        try:
            await add_user(user_id, username)
            user = await get_user(user_id)
        except Exception as e:
            logging.warning(f"[tarot] auto add_user skipped/failed: {e}")

    free_spreads = int(user[3]) if user else 0

    try:
        trace = await run_full_reading(
            user_id=user_id,
            free_spreads=free_spreads,
            model=LLM_MODEL,
            language=lang,
        )
    except Exception as e:
        logging.error(f"[tarot] run_full_reading failed: {e}")
        await _safe_answer(target_message, t("err_reading_failed", lang))
        return

    status = str(getattr(trace, "status", "")).upper()

    _payment_required = False
    for _s in getattr(trace, "steps", []):
        _out = getattr(_s, "output", None)
        if isinstance(_out, dict) and _out.get("action") == "REQUIRES_ACTION":
            _payment_required = True
            break

    if _SUSPENDED in status or _payment_required:
        execution_id = str(getattr(trace, "trace_id", ""))
        await save_pending_execution(user_id, execution_id, trace.model_dump_json())
        from bot.services.payment_service import create_reading_invoice

        await create_reading_invoice(bot, user_id, execution_id=execution_id, lang=lang)

    elif status.endswith(_SUCCESS):
        result = _extract_full_reading(trace)
        if result is None:
            await _safe_answer(target_message, t("err_reading_extract", lang))
            return

        cards_text, interpretation, card_files = result
        trace_hash = get_trace_hash(trace)
        execution_id = str(getattr(trace, "trace_id", ""))

        await save_reading(
            user_id=user_id,
            spread="past_present_future",
            cards=cards_text,
            interpretation=interpretation,
            paid=0,
            execution_id=execution_id or None,
            trace_hash=trace_hash,
        )

        if free_spreads > 0:
            try:
                await decrement_free_spreads(user_id)
            except Exception as e:
                logging.warning(f"[tarot] decrement_free_spreads skipped/failed: {e}")

        image_paths = [CARDS_DIR / f for f in card_files]
        if len(image_paths) == 3 and all(p.exists() for p in image_paths):
            await _safe_answer_media_group(
                target_message,
                image_paths=image_paths,
                caption=t("full_reading_title", lang),
            )
        else:
            logging.warning(f"[tarot] spread images missing: {image_paths}")

        msg = f"{t('full_reading_title', lang)}\n\n{cards_text}\n\n{interpretation}"
        if len(msg) > 4000:
            await _safe_answer(target_message, msg[:4000])
            await _safe_answer(
                target_message, msg[4000:], reply_markup=share_kb(lang, ref_user_id=user_id)
            )
        else:
            await _safe_answer(
                target_message, msg, reply_markup=share_kb(lang, ref_user_id=user_id)
            )
    else:
        logging.error(f"[tarot] full_reading unexpected status={status}")
        await _safe_answer(target_message, t("err_reading_unavailable", lang))


@router.message(Command("draw"))
async def cmd_draw(message: Message) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    if await get_user(user_id) is None:
        try:
            await add_user(user_id, message.from_user.username)
        except Exception as e:
            logging.debug(f"[tarot] cmd_draw add_user skipped: {e}")

    await _execute_card_of_day(message, user_id=user_id, lang=lang)


@router.message(Command("full_reading"))
async def cmd_full_reading(message: Message) -> None:
    if not message.from_user or not message.bot:
        return

    await _execute_full_reading(
        message,
        bot=message.bot,
        user_id=message.from_user.id,
        lang=lang_from_user(message.from_user),
        ensure_registered=True,
        username=message.from_user.username,
    )


@router.callback_query(lambda c: c.data == "draw")
async def draw(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message:
        return
    if not isinstance(callback.message, Message):
        # Allow MagicMock messages in unit tests as well as real aiogram Message instances
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    await _execute_card_of_day(
        target_msg,
        user_id=callback.from_user.id,
        lang=lang_from_user(callback.from_user),
    )
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: c.data == "buy")
async def full_reading(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message or not callback.bot:
        return
    if not isinstance(callback.message, Message):
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    await _execute_full_reading(
        target_msg,
        bot=callback.bot,
        user_id=callback.from_user.id,
        lang=lang_from_user(callback.from_user),
    )
    await _safe_callback_answer(callback)
