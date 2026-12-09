"""Seasonal 'My 2027 Major Arcana' poster & paid 4-sphere 2027 forecast funnel."""

from __future__ import annotations

import logging
from typing import Any, cast

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.database import (
    add_user,
    get_cached_arcana_2027,
    log_analytics_event,
    save_arcana_2027_cache,
    save_pending_arcana_2027,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import (
    arcana_2027_cancel_kb,
    arcana_2027_result_kb,
    get_bot_username,
)
from bot.services.payment_service import create_year_2027_invoice
from bot.services.pricing import get_price_stars
from bot.services.rate_limit import llm_guard
from bot.services.seasonal_viral import (
    YEAR_2027_SKU,
    draw_arcana_2027,
    format_dob_mmdd,
    generate_arcana_2027_teaser,
    parse_birth_day_month,
)
from bot.services.story_card import build_arcana_2027_story_async

router = Router()


class Arcana2027States(StatesGroup):
    """FSM awaiting birth day & month (DD.MM) for 'My 2027 Arcana' draw."""

    waiting_for_dob = State()


async def _safe_log_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as exc:
        logging.debug(f"[seasonal] log_analytics_event({event_name}) skipped: {exc}")


async def _safe_callback_answer(
    callback: CallbackQuery,
    text: str | None = None,
    *,
    show_alert: bool = False,
) -> None:
    try:
        if text is not None:
            await callback.answer(text, show_alert=show_alert)
        else:
            await callback.answer()
    except Exception as exc:
        logging.debug(f"[seasonal] callback.answer skipped: {exc}")


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as exc:
        if "can't parse entities" in str(exc).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer(text, **fallback_kwargs)
        raise


async def _safe_answer_photo(
    message: Message,
    photo: BufferedInputFile,
    **kwargs: Any,
) -> Any:
    try:
        return await message.answer_photo(photo=photo, **kwargs)
    except TelegramBadRequest as exc:
        if "can't parse entities" in str(exc).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer_photo(photo=photo, **fallback_kwargs)
        raise


async def _deliver_arcana_2027_teaser(
    target_message: Message,
    *,
    user_id: int,
    username: str | None,
    lang: str,
    dob_mmdd: str,
) -> None:
    norm_lang = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    try:
        await add_user(user_id, username, language=norm_lang)
    except Exception as exc:
        logging.debug(f"[seasonal] add_user skipped: {exc}")

    drawn = draw_arcana_2027(dob_mmdd, lang=norm_lang)
    arcana_idx = int(drawn["arcana_index"])
    card_name = str(drawn["card_name"])
    card_name_en = str(drawn["card_name_en"])
    card_name_ru = str(drawn["card_name_ru"])
    card_file = str(drawn["card_file"])
    seal_code = str(drawn["seal_code"])

    cached = await get_cached_arcana_2027(user_id, dob_mmdd, norm_lang)
    if cached is not None:
        teaser = cached[4]
    else:
        if not llm_guard.try_acquire_lock(user_id):
            await _safe_answer(target_message, t("err_request_in_progress", norm_lang))
            return
        try:
            decision = llm_guard.consume_rate_limit(user_id)
            if not decision.allowed:
                await _safe_answer(
                    target_message,
                    t("err_rate_limited", norm_lang, seconds=str(decision.retry_after_seconds)),
                )
                return
            teaser = await generate_arcana_2027_teaser(
                dob_mmdd=dob_mmdd,
                card_name_en=card_name_en,
                card_name_ru=card_name_ru,
                language=norm_lang,
            )
            await save_arcana_2027_cache(
                user_id=user_id,
                dob_mmdd=dob_mmdd,
                language=norm_lang,
                arcana_index=arcana_idx,
                card_name=card_name,
                card_file=card_file,
                seal_code=seal_code,
                teaser=teaser,
            )
        finally:
            llm_guard.release_lock(user_id)

    await save_pending_arcana_2027(user_id, dob_mmdd, arcana_idx)
    bot_username = get_bot_username()
    png_bytes = await build_arcana_2027_story_async(
        card_name=card_name,
        teaser=teaser,
        card_file=card_file,
        dob_mmdd=dob_mmdd,
        seal_code=seal_code,
        lang=norm_lang,
        bot_username=bot_username,
    )

    price = get_price_stars(YEAR_2027_SKU)
    kb = arcana_2027_result_kb(
        norm_lang,
        dob_mmdd=dob_mmdd,
        ref_user_id=user_id,
        price_stars=price,
        bot_username=bot_username,
    )
    caption = t(
        "arcana_2027_caption",
        norm_lang,
        dob=dob_mmdd,
        card=card_name,
        seal=seal_code,
        teaser=teaser,
    )
    photo = BufferedInputFile(png_bytes, filename=f"arcana_2027_{dob_mmdd.replace('.', '')}.png")

    if len(caption) <= 1024:
        await _safe_answer_photo(target_message, photo=photo, caption=caption, reply_markup=kb)
    else:
        await _safe_answer_photo(target_message, photo=photo)
        await _safe_answer(target_message, caption, reply_markup=kb)

    await _safe_log_event(user_id, "arcana_2027_drawn", meta=f"{dob_mmdd}:{arcana_idx}")


@router.message(Command("arcana2027"))
async def cmd_arcana_2027(
    message: Message,
    command: CommandObject | None = None,
    state: FSMContext | None = None,
) -> None:
    """Entry point for 'My 2027 Major Arcana' poster (/arcana2027 [DD.MM])."""
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None

    raw_args = command.args if command is not None else None
    if isinstance(raw_args, str) and raw_args.strip():
        parsed = parse_birth_day_month(raw_args)
        if parsed is not None:
            if state is not None:
                await state.clear()
            await _deliver_arcana_2027_teaser(
                message,
                user_id=user_id,
                username=username,
                lang=lang,
                dob_mmdd=format_dob_mmdd(*parsed),
            )
            return
        if state is not None:
            await state.set_state(Arcana2027States.waiting_for_dob)
        await _safe_answer(
            message,
            t("arcana_2027_invalid_dob", lang),
            reply_markup=arcana_2027_cancel_kb(lang),
        )
        return

    if state is not None:
        await state.set_state(Arcana2027States.waiting_for_dob)
    await _safe_answer(
        message,
        t("arcana_2027_prompt", lang),
        reply_markup=arcana_2027_cancel_kb(lang),
    )


@router.callback_query(lambda c: c.data == "arcana2027:start")
async def handle_arcana_2027_start(
    callback: CallbackQuery,
    state: FSMContext | None = None,
) -> None:
    if not callback.from_user or not callback.message:
        return
    lang = lang_from_user(callback.from_user)
    if state is not None:
        await state.set_state(Arcana2027States.waiting_for_dob)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(
        target_msg,
        t("arcana_2027_prompt", lang),
        reply_markup=arcana_2027_cancel_kb(lang),
    )
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: c.data == "arcana2027:cancel")
async def handle_arcana_2027_cancel(
    callback: CallbackQuery,
    state: FSMContext | None = None,
) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()
    lang = lang_from_user(callback.from_user)
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    await _safe_answer(target_msg, t("arcana_2027_cancelled", lang), parse_mode=None)
    await _safe_callback_answer(callback)


@router.message(Arcana2027States.waiting_for_dob, F.text, ~F.text.startswith("/"))
async def handle_arcana_2027_dob_input(
    message: Message,
    state: FSMContext | None = None,
) -> None:
    if not message.from_user:
        return
    lang = lang_from_user(message.from_user)
    parsed = parse_birth_day_month(message.text)
    if parsed is None:
        await _safe_answer(
            message,
            t("arcana_2027_invalid_dob", lang),
            reply_markup=arcana_2027_cancel_kb(lang),
        )
        return

    if state is not None:
        await state.clear()

    raw_uname: object = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _deliver_arcana_2027_teaser(
        message,
        user_id=message.from_user.id,
        username=username,
        lang=lang,
        dob_mmdd=format_dob_mmdd(*parsed),
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("arcana2027:buy:")))
async def handle_arcana_2027_buy(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.bot or not callback.data:
        return
    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    raw_dob = callback.data.removeprefix("arcana2027:buy:")
    parsed = parse_birth_day_month(raw_dob)
    dob_mmdd = format_dob_mmdd(*parsed) if parsed is not None else "01.01"

    raw_uname: object = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        await add_user(user_id, username, language=lang)
    except Exception as exc:
        logging.debug(f"[seasonal] buy add_user skipped: {exc}")

    drawn = draw_arcana_2027(dob_mmdd, lang=lang)
    await save_pending_arcana_2027(user_id, dob_mmdd, int(drawn["arcana_index"]))
    price = get_price_stars(YEAR_2027_SKU)
    await create_year_2027_invoice(callback.bot, user_id, dob_mmdd, lang=lang)
    await _safe_log_event(user_id, "invoice_sent", meta=f"{price}:{YEAR_2027_SKU}")
    await _safe_callback_answer(callback)
