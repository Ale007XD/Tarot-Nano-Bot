"""Tarot handler — Card of the Day and Full Reading via FSM vm_runner."""

from __future__ import annotations

import datetime
import inspect
import logging
from pathlib import Path
from typing import Any, cast

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message
from aiogram.types.media_union import MediaUnion
from aiogram.utils.media_group import MediaGroupBuilder

from bot import config as bot_config
from bot.config import LLM_MODEL, TAROT_SALT
from bot.database import (
    activate_referral,
    add_user,
    clear_pending_question,
    decrement_free_spreads,
    get_cached_card_of_day,
    get_latest_reading_id,
    get_user,
    get_user_feedback_for_reading,
    get_user_reminder,
    log_analytics_event,
    record_daily_draw_streak,
    save_card_of_day_cache,
    save_pending_execution,
    save_pending_question,
    save_reading,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import (
    paywall_kb,
    share_kb,
    spread_picker_kb,
    spread_question_kb,
    teaser_paywall_kb,
    topic_custom_cancel_kb,
    topic_picker_kb,
)
from bot.services.model_tiers import model_for_sku
from bot.services.pricing import get_price_stars
from bot.services.rate_limit import llm_guard
from bot.services.retention import days_until_next_reward
from bot.services.spreads import SPREAD_CARD_OF_DAY, SPREAD_CLASSIC, get_spread, is_valid_spread
from bot.services.tarot_prompts import extract_inline_question, sanitize_question, topic_label
from bot.services.teaser import draw_teaser_preview
from bot.tools.tarot_tools import CARDS_DIR
from bot.vm_runner import get_trace_hash, run_card_of_day, run_full_reading

router = Router()

_SUSPENDED = "SUSPENDED"
_SUCCESS = "SUCCESS"
_INSTANT_TOPICS = {"love", "career", "choice", "general"}


class TarotReadingStates(StatesGroup):
    waiting_for_question = State()


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _safe_log_event(
    user_id: int,
    event_name: str,
    *,
    meta: str | None = None,
) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as e:
        logging.debug(f"[tarot] log_analytics_event({event_name}) skipped: {e}")


async def _safe_save_pending_question(
    user_id: int,
    topic: str | None,
    question: str | None,
    spread_type: str = SPREAD_CLASSIC,
) -> None:
    try:
        if spread_type == SPREAD_CLASSIC:
            await save_pending_question(user_id, topic, question)
        else:
            await save_pending_question(user_id, topic, question, spread_type=spread_type)
    except Exception as e:
        logging.debug(f"[tarot] save_pending_question skipped: {e}")


async def _safe_clear_pending_question(user_id: int) -> None:
    try:
        await clear_pending_question(user_id)
    except Exception as e:
        logging.debug(f"[tarot] clear_pending_question skipped: {e}")


def _format_reading_context_line(
    lang: str,
    topic: str | None,
    question: str | None,
) -> str:
    if question:
        return t("reading_question_header", lang, question=question)
    if topic and topic != "general":
        return t("reading_topic_header", lang, topic=topic_label(topic, lang))
    return ""


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer(text, **fallback_kwargs)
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


async def _send_spread_cards_media(
    target_message: Message,
    image_paths: list[Path],
    caption: str,
) -> None:
    if len(image_paths) == 1 and image_paths[0].exists():
        await _safe_answer_photo(
            target_message,
            photo=FSInputFile(image_paths[0]),
            caption=caption,
        )
    elif len(image_paths) >= 2 and all(p.exists() for p in image_paths):
        await _safe_answer_media_group(
            target_message,
            image_paths=image_paths,
            caption=caption,
        )
    elif image_paths:
        logging.warning(f"[tarot] spread images missing: {image_paths}")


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


def _extract_crisis_message(trace: object) -> str | None:
    try:
        for step in getattr(trace, "steps", []):
            step_id = getattr(step, "step_id", "") or getattr(step, "id", "")
            out = getattr(step, "output", None)
            if isinstance(out, dict) and (
                step_id == "crisis_response" or out.get("action") == "CRISIS_SUPPORT"
            ):
                msg = str(out.get("message", "")).strip()
                if msg:
                    return msg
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
            elif step_id == "enforce_safety" and isinstance(out, str):
                interpretation = out
            elif step_id in ("llm_interpret", "llm_interpret_no_verdict") and isinstance(out, str):
                if not interpretation:
                    interpretation = out
            elif step_id in ("llm_interpret", "llm_interpret_no_verdict") and isinstance(out, dict):
                if not interpretation:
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
) -> bool:
    """Credit referrer (+1 spread) and friend (+1 clarifier) once friend draws first COTD."""
    try:
        referrer_id = await activate_referral(user_id)
    except Exception as e:
        logging.debug(f"[tarot] referral activation skipped: {e}")
        return False

    if referrer_id is None:
        return False

    await _safe_log_event(user_id, "referral_activated", meta=str(referrer_id))

    bot_obj = getattr(target_message, "bot", None)
    send_fn = getattr(bot_obj, "send_message", None)
    if bot_obj is None or not callable(send_fn):
        return True

    try:
        await _maybe_await(send_fn(referrer_id, t("referral_reward_notify", lang), parse_mode=None))
    except Exception as e:
        logging.debug(f"[tarot] could not notify referrer {referrer_id}: {e}")
    return True


async def _safe_get_free_spreads(user_id: int) -> int:
    try:
        user = await get_user(user_id)
        if user is None:
            return 0
        return max(0, int(user[3]))
    except Exception as e:
        logging.debug(f"[tarot] free_spreads lookup skipped: {e}")
        return 0


async def _safe_record_streak(user_id: int, draw_date: str) -> dict[str, Any] | None:
    try:
        return await record_daily_draw_streak(user_id, draw_date)
    except Exception as e:
        logging.debug(f"[tarot] record_daily_draw_streak skipped: {e}")
        return None


async def _safe_is_reminder_enabled(user_id: int) -> bool | None:
    try:
        row = await get_user_reminder(user_id)
        return bool(row["enabled"]) if row is not None else False
    except Exception as e:
        logging.debug(f"[tarot] get_user_reminder skipped: {e}")
        return None


async def _safe_get_latest_reading_id(user_id: int, spread: str) -> int | None:
    try:
        return await get_latest_reading_id(user_id, spread=spread)
    except Exception as e:
        logging.debug(f"[tarot] get_latest_reading_id skipped: {e}")
        return None


async def _safe_get_user_feedback(user_id: int, reading_id: int | None) -> int | None:
    if reading_id is None or reading_id <= 0:
        return None
    try:
        return await get_user_feedback_for_reading(user_id, reading_id)
    except Exception as e:
        logging.debug(f"[tarot] get_user_feedback_for_reading skipped: {e}")
        return None


def _format_streak_line(streak_info: dict[str, Any] | None, lang: str) -> str:
    if not streak_info:
        return ""
    streak = int(streak_info.get("current_streak") or 0)
    if streak <= 0:
        return ""
    interval = int(streak_info.get("reward_interval") or 7)
    left = int(streak_info.get("next_reward_in") or days_until_next_reward(streak, interval))
    parts = [t("streak_progress", lang, streak=str(streak), left=str(left))]
    if streak_info.get("day3_bonus_granted"):
        parts.append(t("streak_day3_bonus", lang))
    if streak_info.get("reward_granted"):
        parts.append(t("streak_reward_unlocked", lang, streak=str(streak)))
    return "\n".join(parts)


async def _send_card_of_day_response(
    target_message: Message,
    lang: str,
    card_name: str,
    interpretation: str,
    card_file: str | None,
    free_spreads: int = 0,
    streak_line: str = "",
    show_reminder_cta: bool = False,
    reading_id: int | None = None,
    user_rating: int | None = None,
    referral_bonus_line: str = "",
    show_weekly_cta: bool = False,
) -> None:
    upsell = (
        t("card_of_day_upsell_free", lang, count=str(free_spreads))
        if free_spreads > 0
        else t("card_of_day_upsell", lang)
    )
    body_parts = [t("card_of_day_title", lang), f"*{card_name}*", interpretation]
    if streak_line:
        body_parts.append(streak_line)
    if referral_bonus_line:
        body_parts.append(referral_bonus_line)
    body_parts.append(upsell)
    caption = "\n\n".join(body_parts)
    if reading_id is not None and reading_id > 0:
        kb = paywall_kb(
            lang,
            free_spreads=free_spreads,
            show_reminder_cta=show_reminder_cta,
            show_story_cta=True,
            show_weekly_cta=show_weekly_cta,
            reading_id=reading_id,
            user_rating=user_rating,
        )
    elif show_reminder_cta or show_weekly_cta:
        kb = paywall_kb(
            lang,
            free_spreads=free_spreads,
            show_reminder_cta=show_reminder_cta,
            show_story_cta=True,
            show_weekly_cta=show_weekly_cta,
        )
    else:
        kb = paywall_kb(lang, free_spreads=free_spreads, show_story_cta=True)

    image_path = CARDS_DIR / card_file if card_file else None
    if image_path and image_path.exists() and len(caption) <= 1024:
        await _safe_answer_photo(
            target_message,
            photo=FSInputFile(image_path),
            caption=caption,
            reply_markup=kb,
        )
    elif image_path and image_path.exists():
        # caption too long for a photo (1024 char limit) — send photo then text
        await _safe_answer_photo(target_message, photo=FSInputFile(image_path))
        await _safe_answer(target_message, caption, reply_markup=kb)
    else:
        logging.warning(f"[tarot] card image missing: {image_path}")
        await _safe_answer(target_message, caption, reply_markup=kb)


async def _execute_card_of_day(
    target_message: Message,
    user_id: int,
    lang: str,
) -> None:
    if not llm_guard.try_acquire_lock(user_id):
        await _safe_answer(target_message, t("err_request_in_progress", lang), parse_mode=None)
        return
    try:
        await _execute_card_of_day_inner(target_message, user_id=user_id, lang=lang)
    finally:
        llm_guard.release_lock(user_id)


async def _execute_card_of_day_inner(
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

    if cached is not None and not str(cached[1]).strip():
        cached = None  # poisoned by an empty LLM answer: regenerate the same card
    if cached is not None:
        card_name, interpretation, card_file, _ = cached
        await _safe_log_event(user_id, "card_of_day", meta="cache")
        streak_info = await _safe_record_streak(user_id, execution_date)
        if streak_info and streak_info.get("day3_bonus_granted"):
            await _safe_log_event(user_id, "streak_day3_bonus", meta="3")
        if streak_info and streak_info.get("reward_granted"):
            await _safe_log_event(
                user_id,
                "streak_reward",
                meta=str(streak_info["current_streak"]),
            )
        free_spreads = await _safe_get_free_spreads(user_id)
        rem_enabled = await _safe_is_reminder_enabled(user_id)
        cached_reading_id = await _safe_get_latest_reading_id(user_id, "card_of_the_day")
        cached_rating = await _safe_get_user_feedback(user_id, cached_reading_id)
        show_weekly = bool(
            streak_info
            and (
                int(streak_info.get("current_streak") or 0) >= 7
                or bool(streak_info.get("reward_granted"))
            )
        )
        await _send_card_of_day_response(
            target_message,
            lang=lang,
            card_name=card_name,
            interpretation=interpretation,
            card_file=card_file,
            free_spreads=free_spreads,
            streak_line=_format_streak_line(streak_info, lang),
            show_reminder_cta=(rem_enabled is False),
            reading_id=cached_reading_id,
            user_rating=cached_rating,
            show_weekly_cta=show_weekly,
        )
        return

    decision = llm_guard.consume_rate_limit(user_id)
    if not decision.allowed:
        await _safe_answer(
            target_message,
            t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
            parse_mode=None,
        )
        return

    try:
        trace = await run_card_of_day(
            user_id=user_id,
            execution_date=execution_date,
            salt=TAROT_SALT,
            model=model_for_sku(SPREAD_CARD_OF_DAY, default=LLM_MODEL),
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
    if result is not None and not result[1].strip():
        result = None
    if result is None:
        await _safe_answer(target_message, t("err_card_extract", lang))
        return

    card_name, interpretation, card_file = result
    trace_hash = get_trace_hash(trace)
    execution_id = str(getattr(trace, "trace_id", ""))

    raw_id: object = await save_reading(
        user_id=user_id,
        spread="card_of_the_day",
        cards=card_name,
        interpretation=interpretation,
        paid=0,
        execution_id=execution_id or None,
        trace_hash=trace_hash,
    )
    reading_id = (
        raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0 else None
    )
    await _safe_log_event(user_id, "card_of_day", meta="fresh")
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

    ref_activated = await _maybe_activate_referral(target_message, user_id=user_id, lang=lang)
    streak_info = await _safe_record_streak(user_id, execution_date)
    if streak_info and streak_info.get("day3_bonus_granted"):
        await _safe_log_event(user_id, "streak_day3_bonus", meta="3")
    if streak_info and streak_info.get("reward_granted"):
        await _safe_log_event(
            user_id,
            "streak_reward",
            meta=str(streak_info["current_streak"]),
        )
    free_spreads = await _safe_get_free_spreads(user_id)
    rem_enabled = await _safe_is_reminder_enabled(user_id)
    show_weekly = bool(
        streak_info
        and (
            int(streak_info.get("current_streak") or 0) >= 7
            or bool(streak_info.get("reward_granted"))
        )
    )
    await _send_card_of_day_response(
        target_message,
        lang=lang,
        card_name=card_name,
        interpretation=interpretation,
        card_file=card_file,
        free_spreads=free_spreads,
        streak_line=_format_streak_line(streak_info, lang),
        show_reminder_cta=(rem_enabled is False),
        reading_id=reading_id,
        referral_bonus_line=t("referral_invited_bonus_note", lang) if ref_activated else "",
        show_weekly_cta=show_weekly,
    )


async def _execute_full_reading(
    target_message: Message,
    bot: Bot,
    user_id: int,
    lang: str,
    *,
    ensure_registered: bool = False,
    username: str | None = None,
    topic: str | None = None,
    question: str | None = None,
    spread_type: str = SPREAD_CLASSIC,
    show_teaser: bool = False,
) -> None:
    if not llm_guard.try_acquire_lock(user_id):
        await _safe_answer(target_message, t("err_request_in_progress", lang), parse_mode=None)
        return

    try:
        decision = llm_guard.consume_rate_limit(user_id)
        if not decision.allowed:
            await _safe_answer(
                target_message,
                t("err_rate_limited", lang, seconds=str(decision.retry_after_seconds)),
                parse_mode=None,
            )
            return
        await _execute_full_reading_inner(
            target_message,
            bot=bot,
            user_id=user_id,
            lang=lang,
            ensure_registered=ensure_registered,
            username=username,
            topic=topic,
            question=question,
            spread_type=spread_type,
            show_teaser=show_teaser,
        )
    finally:
        llm_guard.release_lock(user_id)


async def _execute_full_reading_inner(
    target_message: Message,
    bot: Bot,
    user_id: int,
    lang: str,
    *,
    ensure_registered: bool = False,
    username: str | None = None,
    topic: str | None = None,
    question: str | None = None,
    spread_type: str = SPREAD_CLASSIC,
    show_teaser: bool = False,
) -> None:
    spec = get_spread(spread_type)
    user = await get_user(user_id)
    if user is None and ensure_registered:
        try:
            await add_user(user_id, username, language=lang)
            user = await get_user(user_id)
        except Exception as e:
            logging.warning(f"[tarot] auto add_user skipped/failed: {e}")

    free_spreads = int(user[3]) if user else 0
    effective_free = free_spreads if spec.allow_free else 0
    tier_model = model_for_sku(spec.key, default=LLM_MODEL)

    try:
        if spec.key != SPREAD_CLASSIC:
            trace = await run_full_reading(
                user_id=user_id,
                free_spreads=effective_free,
                model=tier_model,
                language=lang,
                question=question,
                topic=topic,
                spread_type=spec.key,
            )
        elif topic is not None or question is not None:
            trace = await run_full_reading(
                user_id=user_id,
                free_spreads=effective_free,
                model=tier_model,
                language=lang,
                question=question,
                topic=topic,
            )
        else:
            trace = await run_full_reading(
                user_id=user_id,
                free_spreads=effective_free,
                model=tier_model,
                language=lang,
            )
    except Exception as e:
        logging.error(f"[tarot] run_full_reading failed: {e}")
        await _safe_answer(target_message, t("err_reading_failed", lang))
        return

    status = str(getattr(trace, "status", "")).upper()

    crisis_message = _extract_crisis_message(trace)
    if crisis_message:
        await _safe_clear_pending_question(user_id)
        await _safe_log_event(user_id, "safety_crisis_redirect", meta=spec.key)
        await _safe_answer(target_message, crisis_message)
        return

    _payment_required = False
    for _s in getattr(trace, "steps", []):
        _out = getattr(_s, "output", None)
        if isinstance(_out, dict) and _out.get("action") == "REQUIRES_ACTION":
            _payment_required = True
            break

    if _SUSPENDED in status or _payment_required:
        execution_id = str(getattr(trace, "trace_id", ""))
        await save_pending_execution(user_id, execution_id, trace.model_dump_json())
        if topic is not None or question is not None or spec.key != SPREAD_CLASSIC:
            await _safe_save_pending_question(user_id, topic, question, spread_type=spec.key)
        else:
            await _safe_clear_pending_question(user_id)
        if show_teaser and bool(getattr(bot_config, "VALUE_FIRST_TEASER_ENABLED", True)):
            try:
                teaser = draw_teaser_preview(spec.key, lang=lang)
                teaser_paths = [CARDS_DIR / str(f) for f in teaser["card_files"]]
                header = t("teaser_paywall_header", lang, count=str(teaser["card_count"]))
                await _send_spread_cards_media(
                    target_message,
                    image_paths=teaser_paths,
                    caption=header,
                )
                teaser_text = "\n\n".join(
                    [
                        header,
                        str(teaser["positions_text"]),
                        t(
                            "teaser_first_glimpse",
                            lang,
                            card=str(teaser["first_card"]),
                            glimpse=str(teaser["first_glimpse"]),
                        ),
                        t("teaser_paywall_footer", lang),
                    ]
                )
                await _safe_answer(
                    target_message,
                    teaser_text,
                    reply_markup=teaser_paywall_kb(lang, ref_user_id=user_id),
                )
                await _safe_log_event(user_id, "paywall_teaser_shown", meta=spec.key)
            except Exception as e:
                logging.debug(f"[tarot] paywall teaser skipped: {e}")

        from bot.services.payment_service import create_reading_invoice

        if spec.sku == "full_reading":
            await create_reading_invoice(bot, user_id, execution_id=execution_id, lang=lang)
        else:
            await create_reading_invoice(
                bot, user_id, execution_id=execution_id, lang=lang, sku=spec.sku
            )
        await _safe_log_event(
            user_id,
            "invoice_sent",
            meta=f"{get_price_stars(spec.sku)}:{spec.sku}",
        )

    elif status.endswith(_SUCCESS):
        result = _extract_full_reading(trace)
        if result is None:
            await _safe_answer(target_message, t("err_reading_extract", lang))
            return

        cards_text, interpretation, card_files = result
        trace_hash = get_trace_hash(trace)
        execution_id = str(getattr(trace, "trace_id", ""))

        raw_id: object = await save_reading(
            user_id=user_id,
            spread=spec.key,
            cards=cards_text,
            interpretation=interpretation,
            paid=0,
            execution_id=execution_id or None,
            trace_hash=trace_hash,
        )
        reading_id = (
            raw_id
            if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0
            else None
        )
        await _safe_clear_pending_question(user_id)

        if effective_free > 0:
            try:
                await decrement_free_spreads(user_id)
            except Exception as e:
                logging.warning(f"[tarot] decrement_free_spreads skipped/failed: {e}")

        if spec.key == SPREAD_CLASSIC:
            title_line = t("full_reading_title", lang)
        else:
            spread_title = spec.title_ru if lang == "ru" else spec.title_en
            title_line = t("spread_free_title", lang, emoji=spec.emoji, title=spread_title)

        image_paths = [CARDS_DIR / f for f in card_files]
        await _send_spread_cards_media(
            target_message,
            image_paths=image_paths,
            caption=title_line,
        )

        msg_parts = [title_line]
        context_line = _format_reading_context_line(lang, topic, question)
        if context_line:
            msg_parts.append(context_line)
        msg_parts.extend([cards_text, interpretation])
        if trace_hash:
            msg_parts.append(t("reading_seal_line", lang, seal=trace_hash[:8].upper()))
        msg = "\n\n".join(msg_parts)

        kb = share_kb(
            lang,
            ref_user_id=user_id,
            reading_id=reading_id,
            allow_followup=True,
            view_hash=trace_hash[:8] if trace_hash else None,
        )
        if len(msg) > 4000:
            await _safe_answer(target_message, msg[:4000])
            await _safe_answer(target_message, msg[4000:], reply_markup=kb)
        else:
            await _safe_answer(target_message, msg, reply_markup=kb)
    else:
        logging.error(f"[tarot] full_reading unexpected status={status}")
        await _safe_answer(target_message, t("err_reading_unavailable", lang))


@router.message(Command("draw"))
async def cmd_draw(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user:
        return
    if state is not None:
        await state.clear()

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    if await get_user(user_id) is None:
        try:
            await add_user(user_id, username, language=lang)
        except Exception as e:
            logging.debug(f"[tarot] cmd_draw add_user skipped: {e}")

    await _execute_card_of_day(message, user_id=user_id, lang=lang)


@router.message(Command("full_reading"))
async def cmd_full_reading(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user or not message.bot:
        return

    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    raw_text = getattr(message, "text", None)
    inline_q = extract_inline_question(raw_text if isinstance(raw_text, str) else None)

    if inline_q:
        if state is not None:
            await state.clear()
        await _safe_log_event(message.from_user.id, "topic_selected", meta="inline_custom")
        await _execute_full_reading(
            message,
            bot=message.bot,
            user_id=message.from_user.id,
            lang=lang,
            ensure_registered=True,
            username=username,
            topic="custom",
            question=inline_q,
            show_teaser=True,
        )
        return

    if state is not None:
        await state.clear()
        try:
            if await get_user(message.from_user.id) is None:
                await add_user(message.from_user.id, username, language=lang)
        except Exception as e:
            logging.debug(f"[tarot] cmd_full_reading add_user skipped: {e}")
        await _safe_answer(
            message,
            t("topic_picker_title", lang),
            reply_markup=topic_picker_kb(lang),
            parse_mode=None,
        )
        return

    await _execute_full_reading(
        message,
        bot=message.bot,
        user_id=message.from_user.id,
        lang=lang,
        ensure_registered=True,
        username=username,
    )


@router.callback_query(lambda c: c.data == "draw")
async def draw(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message:
        return
    if state is not None:
        await state.clear()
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
async def full_reading(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.bot:
        return
    if not isinstance(callback.message, Message):
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    lang = lang_from_user(callback.from_user)
    if state is not None:
        await state.clear()
        await _safe_answer(
            target_msg,
            t("topic_picker_title", lang),
            reply_markup=topic_picker_kb(lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    await _execute_full_reading(
        target_msg,
        bot=callback.bot,
        user_id=callback.from_user.id,
        lang=lang,
    )
    await _safe_callback_answer(callback)


@router.callback_query(lambda c: bool(c.data and c.data.startswith("topic:")))
async def handle_topic_selection(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.bot or not callback.data:
        return
    if not isinstance(callback.message, Message):
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    lang = lang_from_user(callback.from_user)
    topic_key = callback.data.split(":", 1)[1]

    if topic_key == "cancel":
        if state is not None:
            await state.clear()
        await _safe_answer(target_msg, t("topic_cancelled", lang), parse_mode=None)
        await _safe_callback_answer(callback)
        return

    if topic_key == "custom":
        if state is not None:
            await state.set_state(TarotReadingStates.waiting_for_question)
            await state.update_data(spread_type=SPREAD_CLASSIC)
        await _safe_answer(
            target_msg,
            t("topic_custom_prompt", lang),
            reply_markup=topic_custom_cancel_kb(lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if topic_key in _INSTANT_TOPICS:
        if state is not None:
            await state.clear()
        await _safe_callback_answer(callback)
        await _safe_log_event(callback.from_user.id, "topic_selected", meta=topic_key)
        raw_uname = getattr(callback.from_user, "username", None)
        username = raw_uname if isinstance(raw_uname, str) else None
        await _execute_full_reading(
            target_msg,
            bot=callback.bot,
            user_id=callback.from_user.id,
            lang=lang,
            ensure_registered=True,
            username=username,
            topic=topic_key,
            show_teaser=True,
        )
        return

    await _safe_callback_answer(callback)


@router.message(Command("spreads"))
async def cmd_spreads(message: Message, state: FSMContext | None = None) -> None:
    if not message.from_user:
        return
    if state is not None:
        await state.clear()

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    try:
        if await get_user(user_id) is None:
            await add_user(user_id, username, language=lang)
    except Exception as e:
        logging.debug(f"[tarot] cmd_spreads add_user skipped: {e}")

    free_spreads = await _safe_get_free_spreads(user_id)
    await _safe_answer(
        message,
        t("spreads_menu_title", lang),
        reply_markup=spread_picker_kb(lang, free_spreads=free_spreads),
        parse_mode=None,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("spread:")))
async def handle_spread_selection(callback: CallbackQuery, state: FSMContext | None = None) -> None:
    if not callback.from_user or not callback.message or not callback.bot or not callback.data:
        return
    if not isinstance(callback.message, Message):
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    spread_key = callback.data.split(":", 1)[1]

    if spread_key == "menu":
        if state is not None:
            await state.clear()
        free_spreads = await _safe_get_free_spreads(user_id)
        await _safe_answer(
            target_msg,
            t("spreads_menu_title", lang),
            reply_markup=spread_picker_kb(lang, free_spreads=free_spreads),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if spread_key == SPREAD_CLASSIC:
        if state is not None:
            await state.clear()
        await _safe_answer(
            target_msg,
            t("topic_picker_title", lang),
            reply_markup=topic_picker_kb(lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    if not is_valid_spread(spread_key):
        await _safe_callback_answer(callback)
        return

    if state is not None:
        await state.set_state(TarotReadingStates.waiting_for_question)
        await state.update_data(spread_type=spread_key)
        spec = get_spread(spread_key)
        prompt_text = spec.question_prompt_ru if lang == "ru" else spec.question_prompt_en
        await _safe_answer(
            target_msg,
            prompt_text,
            reply_markup=spread_question_kb(spread_key, lang),
            parse_mode=None,
        )
        await _safe_callback_answer(callback)
        return

    raw_uname = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _safe_callback_answer(callback)
    await _execute_full_reading(
        target_msg,
        bot=callback.bot,
        user_id=user_id,
        lang=lang,
        ensure_registered=True,
        username=username,
        spread_type=spread_key,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("spread_go:")))
async def handle_spread_skip_question(
    callback: CallbackQuery, state: FSMContext | None = None
) -> None:
    if not callback.from_user or not callback.message or not callback.bot or not callback.data:
        return
    if not isinstance(callback.message, Message):
        target_msg = cast("Message", callback.message)
    else:
        target_msg = callback.message

    if state is not None:
        await state.clear()

    spread_key = callback.data.split(":", 1)[1]
    if not is_valid_spread(spread_key):
        await _safe_callback_answer(callback)
        return

    lang = lang_from_user(callback.from_user)
    await _safe_callback_answer(callback)
    await _safe_log_event(callback.from_user.id, "topic_selected", meta=spread_key)
    raw_uname = getattr(callback.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _execute_full_reading(
        target_msg,
        bot=callback.bot,
        user_id=callback.from_user.id,
        lang=lang,
        ensure_registered=True,
        username=username,
        spread_type=spread_key,
        show_teaser=True,
    )


@router.message(TarotReadingStates.waiting_for_question, F.text, ~F.text.startswith("/"))
async def handle_custom_question_input(message: Message, state: FSMContext) -> None:
    if not message.from_user or not message.bot:
        return

    lang = lang_from_user(message.from_user)
    state_data = await state.get_data()
    raw_spread = state_data.get("spread_type")
    spread_key = (
        raw_spread
        if isinstance(raw_spread, str) and is_valid_spread(raw_spread)
        else SPREAD_CLASSIC
    )

    cleaned = sanitize_question(message.text)
    if not cleaned:
        retry_kb = (
            spread_question_kb(spread_key, lang)
            if spread_key != SPREAD_CLASSIC
            else topic_custom_cancel_kb(lang)
        )
        await _safe_answer(
            message,
            t("topic_custom_empty", lang),
            reply_markup=retry_kb,
            parse_mode=None,
        )
        return

    await state.clear()
    await _safe_log_event(
        message.from_user.id,
        "topic_selected",
        meta=spread_key if spread_key != SPREAD_CLASSIC else "custom",
    )
    raw_uname = getattr(message.from_user, "username", None)
    username = raw_uname if isinstance(raw_uname, str) else None
    await _execute_full_reading(
        message,
        bot=message.bot,
        user_id=message.from_user.id,
        lang=lang,
        ensure_registered=True,
        username=username,
        topic="custom",
        question=cleaned,
        spread_type=spread_key,
        show_teaser=True,
    )
