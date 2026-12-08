from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.database import add_user, log_analytics_event, register_referral
from bot.i18n import lang_from_user, t
from bot.keyboards import start_kb
from bot.services.attribution import parse_start_payload

router = Router()


def _parse_referrer_id(text: str | None, current_user_id: int) -> int | None:
    """Safely parse `ref_<positive_int>` from /start args, rejecting self-referrals."""
    return parse_start_payload(text, current_user_id).referrer_id


@router.message(Command("start"))
async def start(message: Message) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    parsed = parse_start_payload(message.text, user_id)

    is_new_user = await add_user(
        user_id,
        message.from_user.username,
        parsed.referrer_id,
        source=parsed.source,
        language=lang,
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

    await message.answer(t("welcome", lang), reply_markup=start_kb(lang))
