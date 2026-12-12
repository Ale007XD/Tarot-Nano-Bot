"""Tombstone handlers: while MIGRATION_ENABLED is on, the old bot only points to the new one.

Every non-admin message or callback that reaches this router gets the localized
migration notice with a deep-link button to the new bot. Admin traffic passes
through to the regular routers, so `/llm`, `/broadcast`, `/announce_migration`
and friends keep working during the migration window.

The notice is sent at most once per user per cooldown window, so users who keep
tapping old menus are not spammed.
"""

from __future__ import annotations

import time

from aiogram import Router
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery

from bot import config as bot_config
from bot.i18n import lang_from_user
from bot.services.migration import migration_keyboard, migration_notice

router = Router(name="migration")

# user_id -> monotonic timestamp of the last sent notice (per-process cache).
_notice_sent_at: dict[int, float] = {}


def _migration_active(user: object) -> bool:
    """True when the notice layer is on and this user should see it."""
    if not bot_config.MIGRATION_ENABLED:
        return False
    uid: object = getattr(user, "id", None)
    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
        return False
    if uid == bot_config.ADMIN_ID:
        return False
    return True


async def _guard_message(message: Message) -> bool:
    # A charge that already went through must reach the payment router.
    if message.successful_payment is not None:
        return False
    return _migration_active(message.from_user)


async def _guard_callback(callback: CallbackQuery) -> bool:
    return _migration_active(callback.from_user)


async def _guard_pre_checkout(query: PreCheckoutQuery) -> bool:
    return _migration_active(query.from_user)


router.message.filter(_guard_message)
router.pre_checkout_query.filter(_guard_pre_checkout)
router.callback_query.filter(_guard_callback)


def should_notify(user_id: int) -> bool:
    """Rate-limit gate: True at most once per cooldown window per user."""
    now = time.monotonic()
    last = _notice_sent_at.get(user_id)
    window = bot_config.MIGRATION_NOTICE_COOLDOWN_HOURS * 3600.0
    if last is not None and (now - last) < window:
        return False
    _notice_sent_at[user_id] = now
    return True


def reset_notice_cache() -> None:
    """Clear the per-user notice cache (tests and manual resets)."""
    _notice_sent_at.clear()


@router.message()
async def migration_notice_message(message: Message) -> None:
    """Any user message (including /start and old menus) gets the notice."""
    if message.from_user is None or not should_notify(message.from_user.id):
        return
    lang = lang_from_user(message.from_user)
    await message.answer(migration_notice(lang), reply_markup=migration_keyboard(lang))


@router.callback_query()
async def migration_notice_callback(callback: CallbackQuery) -> None:
    """Old inline buttons no longer work: show the notice once per window."""
    if should_notify(callback.from_user.id) and callback.message is not None:
        lang = lang_from_user(callback.from_user)
        await callback.message.answer(
            migration_notice(lang),
            reply_markup=migration_keyboard(lang),
        )
    await callback.answer()


@router.pre_checkout_query()
async def migration_reject_checkout(query: PreCheckoutQuery) -> None:
    """Refuse new charges on old invoices: the balance would stay in the old bot."""
    lang = lang_from_user(query.from_user)
    await query.answer(ok=False, error_message=migration_notice(lang).replace("*", ""))
