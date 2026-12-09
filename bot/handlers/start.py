from __future__ import annotations

import datetime
import logging
from typing import Any

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import FSInputFile, Message

from bot.database import (
    add_user,
    get_cached_pick_card,
    get_public_reading_by_hash_prefix,
    get_user,
    log_analytics_event,
    register_referral,
    save_pick_card_cache,
)
from bot.i18n import lang_from_user, t
from bot.keyboards import pick_result_kb, public_view_kb, start_kb
from bot.services.attribution import parse_start_args, parse_start_payload
from bot.services.rate_limit import llm_guard
from bot.services.seasonal_viral import draw_pick_card, generate_pick_card_insight
from bot.services.spreads import spread_display_name
from bot.tools.tarot_tools import CARDS_DIR

router = Router()


def _parse_referrer_id(text: str | None, current_user_id: int) -> int | None:
    """Safely parse `ref_<positive_int>` from /start args, rejecting self-referrals."""
    return parse_start_payload(text, current_user_id).referrer_id


async def _safe_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as exc:
        if "can't parse entities" in str(exc).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer(text, **fallback_kwargs)
        raise


async def _safe_answer_photo(message: Message, photo: FSInputFile, **kwargs: Any) -> Any:
    try:
        return await message.answer_photo(photo=photo, **kwargs)
    except TelegramBadRequest as exc:
        if "can't parse entities" in str(exc).lower():
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["parse_mode"] = None
            return await message.answer_photo(photo=photo, **fallback_kwargs)
        raise


async def _deliver_pick_card(
    message: Message,
    *,
    user_id: int,
    lang: str,
    slot: int,
    campaign: str,
) -> None:
    norm_lang = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    today = datetime.date.today().isoformat()
    drawn = draw_pick_card(slot, campaign, execution_date=today)
    card_name = str(drawn["card_name"])
    card_file = str(drawn["card_file"])
    seal_code = str(drawn["seal_code"])

    cached = await get_cached_pick_card(campaign, slot, today, norm_lang)
    if cached is not None:
        card_name, card_file, seal_code, insight = cached
    else:
        if not llm_guard.try_acquire_lock(user_id):
            await _safe_answer(message, t("err_request_in_progress", norm_lang))
            return
        try:
            decision = llm_guard.consume_rate_limit(user_id)
            if not decision.allowed:
                await _safe_answer(
                    message,
                    t("err_rate_limited", norm_lang, seconds=str(decision.retry_after_seconds)),
                )
                return
            insight = await generate_pick_card_insight(
                slot=slot,
                card_name=card_name,
                language=norm_lang,
            )
            await save_pick_card_cache(
                campaign=campaign,
                slot=slot,
                execution_date=today,
                language=norm_lang,
                card_name=card_name,
                card_file=card_file,
                seal_code=seal_code,
                interpretation=insight,
            )
        finally:
            llm_guard.release_lock(user_id)

    try:
        await log_analytics_event(user_id, "pick_card_opened", meta=f"{slot}:{campaign}")
    except Exception as exc:
        logging.debug(f"[start] pick_card_opened log skipped: {exc}")

    free_spreads = 1
    try:
        user_row = await get_user(user_id)
        if user_row is not None:
            free_spreads = max(0, int(user_row[3]))
    except Exception:
        free_spreads = 1

    header = t("pick_card_header", norm_lang, slot=str(slot), card=card_name, seal=seal_code)
    caption = "\n\n".join([header, insight, t("pick_card_cta_hint", norm_lang)])
    kb = pick_result_kb(norm_lang, free_spreads=free_spreads)
    image_path = CARDS_DIR / card_file

    if image_path.exists() and len(caption) <= 1024:
        await _safe_answer_photo(
            message,
            photo=FSInputFile(image_path),
            caption=caption,
            reply_markup=kb,
        )
    elif image_path.exists():
        await _safe_answer_photo(message, photo=FSInputFile(image_path))
        await _safe_answer(message, caption, reply_markup=kb)
    else:
        await _safe_answer(message, caption, reply_markup=kb)


async def _deliver_public_reading_view(
    message: Message,
    *,
    user_id: int,
    lang: str,
    view_hash: str,
) -> None:
    norm_lang = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    record = await get_public_reading_by_hash_prefix(view_hash)

    try:
        await log_analytics_event(user_id, "public_view_opened", meta=view_hash[:8].lower())
    except Exception as exc:
        logging.debug(f"[start] public_view_opened log skipped: {exc}")

    kb = public_view_kb(norm_lang)
    if record is None:
        await _safe_answer(message, t("public_view_not_found", norm_lang), reply_markup=kb)
        return

    spread_label = spread_display_name(str(record["spread"]), norm_lang)
    created_ts = int(record["created_at"])
    dt = datetime.datetime.fromtimestamp(created_ts, tz=datetime.UTC)
    date_str = dt.strftime("%d.%m.%Y") if norm_lang == "ru" else dt.strftime("%b %d, %Y")
    seal = str(record["trace_hash"])[:8].upper()
    cards_str = str(record["cards"]).strip()
    body = t(
        "public_view_card",
        norm_lang,
        spread=spread_label,
        seal=seal,
        date=date_str,
        cards=cards_str,
    )
    await _safe_answer(message, body, reply_markup=kb)


@router.message(CommandStart())
async def start(message: Message, command: CommandObject | None = None) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    if command is not None:
        parsed = parse_start_args(command.args, user_id)
    else:
        raw_text = message.text if isinstance(message.text, str) else None
        parsed = parse_start_payload(raw_text, user_id)

    is_new_user = await add_user(
        user_id,
        message.from_user.username,
        parsed.referrer_id,
        source=parsed.source,
        language=lang,
        ref_source=parsed.ref_source,
    )
    if is_new_user and parsed.referrer_id is not None:
        await register_referral(parsed.referrer_id, user_id)

    try:
        await log_analytics_event(
            user_id,
            "start",
            source=parsed.source,
            meta="new" if is_new_user else "return",
        )
    except Exception as e:
        logging.debug(f"[start] log_analytics_event skipped: {e}")

    if parsed.pick_slot is not None:
        await _deliver_pick_card(
            message,
            user_id=user_id,
            lang=lang,
            slot=parsed.pick_slot,
            campaign=parsed.pick_campaign or "general",
        )
        return

    if parsed.view_hash is not None:
        await _deliver_public_reading_view(
            message,
            user_id=user_id,
            lang=lang,
            view_hash=parsed.view_hash,
        )
        return

    if parsed.pair_token is not None:
        from bot.handlers.social import handle_pair_deeplink

        await handle_pair_deeplink(
            message,
            user_id=user_id,
            lang=lang,
            token=parsed.pair_token,
        )
        return

    if parsed.gift_token is not None:
        from bot.handlers.social import handle_gift_deeplink

        await handle_gift_deeplink(
            message,
            user_id=user_id,
            lang=lang,
            token=parsed.gift_token,
        )
        return

    await message.answer(t("welcome", lang), reply_markup=start_kb(lang))
