from __future__ import annotations

import logging

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import Message

from bot.database import get_referral_stats
from bot.i18n import lang_from_user, t

router = Router()


@router.message(Command("invite"))
async def invite(message: Message) -> None:
    if not message.from_user or not message.bot:
        return

    lang = lang_from_user(message.from_user)
    user_id = message.from_user.id
    bot_info = await message.bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"

    invited = 0
    activated = 0
    try:
        invited, activated = await get_referral_stats(user_id)
    except Exception as e:
        logging.debug(f"[referral] get_referral_stats skipped: {e}")

    text = (
        t("invite_text", lang, link=link)
        + t(
            "invite_stats",
            lang,
            invited=str(invited),
            activated=str(activated),
        )
        + t("invite_affiliate_block", lang)
    )
    try:
        await message.answer(text)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            await message.answer(text, parse_mode=None)
        else:
            raise
