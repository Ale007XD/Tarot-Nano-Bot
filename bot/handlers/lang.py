"""Language preference switcher (/lang) persisted in SQLite and in-memory cache."""

from __future__ import annotations

import logging
from typing import cast

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from bot.database import log_analytics_event, set_user_language
from bot.i18n import lang_from_user, normalize_lang_code, t
from bot.keyboards import language_picker_kb

router = Router()


async def _safe_log_lang_event(user_id: int, event_name: str, *, meta: str | None = None) -> None:
    try:
        await log_analytics_event(user_id, event_name, meta=meta)
    except Exception as exc:
        logging.debug(f"[lang] log_analytics_event({event_name}) skipped: {exc}")


@router.message(Command("lang"))
async def cmd_lang(message: Message, command: CommandObject | None = None) -> None:
    """Show RU/EN switcher or immediately switch via `/lang ru` / `/lang en`."""
    if not message.from_user:
        return

    user_id = message.from_user.id
    raw_args = command.args if command is not None else None
    if isinstance(raw_args, str) and raw_args.strip():
        chosen = normalize_lang_code(raw_args)
        if chosen is not None:
            saved = await set_user_language(user_id, chosen, manual=True)
            await _safe_log_lang_event(user_id, "language_changed", meta=saved)
            await message.answer(
                t("lang_saved", saved),
                reply_markup=language_picker_kb(saved),
            )
            return

    lang = lang_from_user(message.from_user)
    norm = "ru" if lang == "ru" else "en"
    current_label = "🇷🇺 Русский" if norm == "ru" else "🇬🇧 English"
    await message.answer(
        t("lang_menu_title", norm, current=current_label),
        reply_markup=language_picker_kb(norm),
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("lang:set:")))
async def handle_lang_callback(callback: CallbackQuery) -> None:
    """Persist user's manual language choice (/lang inline buttons)."""
    if not callback.from_user or not callback.data:
        return

    user_id = callback.from_user.id
    raw_choice = callback.data.removeprefix("lang:set:")
    chosen = normalize_lang_code(raw_choice)
    if chosen is None:
        fallback_lang = lang_from_user(callback.from_user)
        await callback.answer(t("lang_invalid", fallback_lang), show_alert=True)
        return

    saved = await set_user_language(user_id, chosen, manual=True)
    await _safe_log_lang_event(user_id, "language_changed", meta=saved)

    saved_text = t("lang_saved", saved)
    kb = language_picker_kb(saved)
    await callback.answer(saved_text.replace("*", ""))

    if callback.message is not None:
        target_msg = (
            callback.message
            if isinstance(callback.message, Message)
            else cast("Message", callback.message)
        )
        try:
            await target_msg.edit_text(saved_text, reply_markup=kb)
        except Exception as exc:
            logging.debug(f"[lang] edit_text skipped: {exc}")
