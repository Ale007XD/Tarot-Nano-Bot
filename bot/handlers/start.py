from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.database import add_user, register_referral
from bot.i18n import lang_from_user, t
from bot.keyboards import start_kb

router = Router()


def _parse_referrer_id(text: str | None, current_user_id: int) -> int | None:
    """Safely parse `ref_<positive_int>` from /start args, rejecting self-referrals."""
    args = text.split() if text else []
    if len(args) <= 1 or not args[1].startswith("ref_"):
        return None
    raw = args[1][4:]
    try:
        ref_id = int(raw)
    except ValueError:
        return None
    if ref_id <= 0 or ref_id == current_user_id:
        return None
    return ref_id


@router.message(Command("start"))
async def start(message: Message) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    lang = lang_from_user(message.from_user)
    ref = _parse_referrer_id(message.text, user_id)

    is_new_user = await add_user(user_id, message.from_user.username, ref)
    if is_new_user and ref is not None:
        await register_referral(ref, user_id)

    await message.answer(t("welcome", lang), reply_markup=start_kb(lang))
