"""Legacy share_done callback handler.

Direct self-claim share rewards have been removed to prevent abuse.
Bonus spreads (+1) are now granted automatically via the referral program
once an invited friend draws their first Card of the Day.
"""

from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery, Message

from bot.i18n import lang_from_user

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
