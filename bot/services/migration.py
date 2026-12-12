"""Migration announcement: localized notice with a button pointing users to the new bot.

The kit has two parts:
- `bot.handlers.migration` — tombstone router: while `MIGRATION_ENABLED` is on,
  every non-admin message/callback in the OLD bot gets the notice with a button.
- `start_announce()` — background broadcast of the notice to all users,
  localized by `users.language` (RU / EN, bilingual for the rest).

The button uses a `src_<tag>` deep link, so migrated users show up in the
new bot's `/sources` attribution funnel.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot import config as bot_config
from bot.database import get_broadcast_recipients
from bot.i18n import t
from bot.services.broadcast import _send_single_message

logger = logging.getLogger(__name__)

# Pacing between announces, matches the segmented broadcast runner.
_ANNOUNCE_SEND_DELAY_SECONDS = 0.05


def new_bot_username() -> str:
    """New bot username without the leading '@' (for deep links)."""
    return bot_config.MIGRATION_NEW_BOT.strip().lstrip("@")


def migration_deep_link() -> str:
    """Deep link to the new bot with an attribution tag visible in /sources."""
    return f"https://t.me/{new_bot_username()}?start=src_{bot_config.MIGRATION_LINK_TAG}"


def migration_notice(lang: str | None = None) -> str:
    """Localized migration notice text."""
    return t("migration_notice", lang, new_bot=bot_config.MIGRATION_NEW_BOT)


def migration_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Single button keyboard opening the new bot via the attributed deep link."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_migration_open", lang),
                    url=migration_deep_link(),
                )
            ]
        ]
    )


def bilingual_notice() -> str:
    """Both RU and EN notices in one message, for users with other languages."""
    return f"{migration_notice('en')}\n\n———\n\n{migration_notice('ru')}"


@dataclass
class MigrationAnnounceState:
    """Shared state of the background announce job (single instance per process)."""

    running: bool = False
    cancel_requested: bool = False
    total: int = 0
    sent: int = 0
    blocked: int = 0
    failed: int = 0
    started_at: float = 0.0
    cancelled: bool = False


announce_state = MigrationAnnounceState()


def announce_status_text() -> str:
    """Human-readable status of the announce job (admin-facing, RU)."""
    if not announce_state.running:
        return "ℹ️ Рассылка уведомления о переезде сейчас не запущена."
    elapsed = max(0.0, time.monotonic() - announce_state.started_at)
    return (
        "📢 Рассылка уведомления о переезде выполняется\n\n"
        f"• Доставлено: {announce_state.sent} / {announce_state.total}\n"
        f"• Заблокировали бота: {announce_state.blocked}\n"
        f"• Ошибок: {announce_state.failed}\n"
        f"• Время: {elapsed:.1f} сек"
    )


def request_announce_cancel() -> bool:
    """Ask the running job to stop; returns False when no job is running."""
    if not announce_state.running:
        return False
    announce_state.cancel_requested = True
    return True


def start_announce(bot: Bot, admin_chat_id: int) -> bool:
    """Launch the background announce job; False when one is already running."""
    if announce_state.running:
        return False
    announce_state.running = True
    announce_state.cancel_requested = False
    announce_state.cancelled = False
    announce_state.total = 0
    announce_state.sent = 0
    announce_state.blocked = 0
    announce_state.failed = 0
    announce_state.started_at = time.monotonic()
    asyncio.get_running_loop().create_task(_run_announce(bot, admin_chat_id))
    return True


async def _announce_targets() -> list[tuple[int, str]]:
    """Recipient list as (user_id, lang): ru / en by users.language, bilingual for the rest."""
    all_ids = await get_broadcast_recipients("all")
    ru_ids = set(await get_broadcast_recipients("ru"))
    en_ids = set(await get_broadcast_recipients("en"))
    targets: list[tuple[int, str]] = []
    for uid in all_ids:
        if uid in ru_ids:
            targets.append((uid, "ru"))
        elif uid in en_ids:
            targets.append((uid, "en"))
        else:
            targets.append((uid, "bi"))
    return targets


async def _run_announce(bot: Bot, admin_chat_id: int) -> None:
    """Deliver the localized notice with the button, then report stats to the admin."""
    try:
        targets = await _announce_targets()
        announce_state.total = len(targets)
        logger.info("[migration-announce] starting: %d recipients", len(targets))

        for uid, lang in targets:
            if announce_state.cancel_requested:
                announce_state.cancelled = True
                break
            text = bilingual_notice() if lang == "bi" else migration_notice(lang)
            try:
                outcome, _retries = await _send_single_message(
                    bot,
                    uid,
                    text,
                    reply_markup=migration_keyboard(lang if lang != "bi" else "en"),
                )
            except Exception as e:  # pragma: no cover - defensive, _send handles its own
                logger.warning("[migration-announce] send failed uid=%s: %s", uid, e)
                outcome = "failed"
            if outcome == "sent":
                announce_state.sent += 1
            elif outcome == "blocked":
                announce_state.blocked += 1
            else:
                announce_state.failed += 1
            await asyncio.sleep(_ANNOUNCE_SEND_DELAY_SECONDS)

        elapsed = max(0.0, time.monotonic() - announce_state.started_at)
        tail = " (остановлена админом)" if announce_state.cancelled else ""
        report = (
            f"✅ Рассылка уведомления о переезде завершена{tail}\n\n"
            f"• Доставлено: {announce_state.sent} / {announce_state.total}\n"
            f"• Заблокировали бота: {announce_state.blocked}\n"
            f"• Ошибок: {announce_state.failed}\n"
            f"• Время: {elapsed:.1f} сек"
        )
        try:
            await bot.send_message(admin_chat_id, report, parse_mode=None)
        except Exception as e:  # pragma: no cover - admin chat may be unreachable
            logger.warning("[migration-announce] admin report failed: %s", e)
        logger.info(
            "[migration-announce] done: sent=%d blocked=%d failed=%d total=%d",
            announce_state.sent,
            announce_state.blocked,
            announce_state.failed,
            announce_state.total,
        )
    finally:
        announce_state.running = False
        announce_state.cancel_requested = False
