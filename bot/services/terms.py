"""Terms of Service gate: nothing is sold before the user accepts the current version."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from functools import partial, wraps
from typing import ParamSpec

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.database import get_accepted_terms_version
from bot.i18n import t

# Bump when the terms text changes materially: users are asked to accept again.
TERMS_VERSION = 1
ACCEPT_CALLBACK = "terms:accept"

_P = ParamSpec("_P")

# Invoice the user asked for before accepting. In memory only: after a restart they tap buy again.
_pending: dict[int, Callable[[], Awaitable[None]]] = {}


async def has_accepted_terms(user_id: int) -> bool:
    return await get_accepted_terms_version(user_id) >= TERMS_VERSION


def terms_keyboard(lang: str) -> InlineKeyboardMarkup:
    button = InlineKeyboardButton(text=t("terms_accept_btn", lang), callback_data=ACCEPT_CALLBACK)
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def pop_pending_invoice(user_id: int) -> Callable[[], Awaitable[None]] | None:
    return _pending.pop(user_id, None)


def requires_terms(func: Callable[_P, Awaitable[None]]) -> Callable[_P, Awaitable[None]]:
    """Hold an invoice until the terms are accepted. `func` needs bot, user_id and lang."""
    signature = inspect.signature(func)

    @wraps(func)
    async def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> None:
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        user_id: int = bound.arguments["user_id"]
        if await has_accepted_terms(user_id):
            await func(*args, **kwargs)
            return
        bot: Bot = bound.arguments["bot"]
        lang: str = bound.arguments["lang"]
        _pending[user_id] = partial(func, *args, **kwargs)
        await bot.send_message(
            user_id, t("terms_text", lang), reply_markup=terms_keyboard(lang), parse_mode=None
        )

    return wrapper
