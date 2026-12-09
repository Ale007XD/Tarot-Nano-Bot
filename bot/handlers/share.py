"""Legacy share_done callback handler.

Direct self-claim share rewards have been removed to prevent abuse.
Bonus spreads (+1) are now granted automatically via the referral program
once an invited friend draws their first Card of the Day.
"""

from __future__ import annotations

import datetime
import logging
from typing import cast

from aiogram import Router
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.database import get_latest_cached_card_of_day, log_analytics_event
from bot.i18n import lang_from_user, t
from bot.keyboards import get_bot_username, story_card_share_kb
from bot.services.story_card import build_card_of_day_story_async

router = Router()


@router.callback_query(lambda c: c.data and c.data.startswith("share_done:"))
async def share_done(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return

    lang = lang_from_user(callback.from_user)
    text = (
        "🎁 Бонус +1 расклад теперь начисляется автоматически, "
        "когда друг перейдёт по вашей ссылке и вытянет первую карту. "
        "Ваша ссылка: /invite"
        if lang == "ru"
        else "🎁 The +1 free reading bonus is now granted automatically once "
        "an invited friend draws their first card. Get your link via /invite"
    )
    await callback.answer(text, show_alert=True)

    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass


@router.callback_query(lambda c: c.data == "story:cotd")
async def handle_story_card_of_day(callback: CallbackQuery) -> None:
    """Generate and send a 9:16 PNG Story Card for the user's today Card of the Day."""
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    lang = lang_from_user(callback.from_user)
    execution_date = datetime.date.today().isoformat()

    cached = await get_latest_cached_card_of_day(
        user_id,
        execution_date,
        preferred_language=lang,
    )
    if cached is None:
        await callback.answer(t("story_card_need_draw", lang), show_alert=True)
        return

    card_name, interpretation, card_file, trace_hash, _cache_lang = cached
    bot_username = get_bot_username()
    seal_code = trace_hash[:8].upper() if trace_hash else None

    try:
        png_bytes = await build_card_of_day_story_async(
            card_name=card_name,
            interpretation=interpretation,
            card_file=card_file,
            lang=lang,
            execution_date=execution_date,
            bot_username=bot_username,
            seal_code=seal_code,
        )
    except Exception as exc:
        logging.exception(f"[story] failed to build Story Card for user_id={user_id}: {exc}")
        await callback.answer(t("story_card_error", lang), show_alert=True)
        return

    try:
        await log_analytics_event(
            user_id,
            "story_card_generated",
            meta=f"{card_file or 'unknown'}:{lang}",
        )
    except Exception as exc:
        logging.debug(f"[story] log_analytics_event skipped: {exc}")

    await callback.answer()
    if callback.message is not None:
        target_msg = (
            callback.message
            if isinstance(callback.message, Message)
            else cast("Message", callback.message)
        )
        photo = BufferedInputFile(png_bytes, filename=f"story_{execution_date}.png")
        await target_msg.answer_photo(
            photo=photo,
            caption=t("story_card_caption", lang),
            reply_markup=story_card_share_kb(
                lang,
                ref_user_id=user_id,
                bot_username=bot_username,
            ),
        )
