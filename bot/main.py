# bot/main.py
from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats
from aiogram.utils.backoff import BackoffConfig

from bot.config import (
    ADMIN_ID,
    DB_ENCRYPTION_KEY,
    DEFAULT_TAROT_SALT,
    REMINDER_ENABLED,
    TAROT_SALT,
    TELEGRAM_TOKEN,
)
from bot.database import init_db, load_user_languages_from_db, migrate_plaintext_provider_keys
from bot.handlers import (
    admin,
    feedback,
    followup,
    history,
    inline,
    lang,
    migration,
    payment,
    referral,
    reminder,
    seasonal,
    share,
    shop,
    showcase,
    social,
    start,
    tarot,
)
from bot.keyboards import set_bot_username
from bot.services.broadcast import broadcast_manager
from bot.services.ops import setup_logging
from bot.services.payment_recovery import recover_stuck_payments
from bot.services.reminder_scheduler import reminder_loop

_USER_COMMANDS_RU = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="draw", description="🃏 Карта дня"),
    BotCommand(command="arcana2027", description="✨ Мой Аркан 2027 года"),
    BotCommand(command="full_reading", description="🔮 Полный расклад"),
    BotCommand(command="spreads", description="🃏 Выбрать формат расклада"),
    BotCommand(command="pair", description="💞 Парный расклад с другом"),
    BotCommand(command="gift", description="🎁 Подарить карту другу"),
    BotCommand(command="weekly", description="🌀 Итог недели (7 карт)"),
    BotCommand(command="packs", description="📦 Пакеты раскладов"),
    BotCommand(command="promo", description="🎟 Ввести промокод"),
    BotCommand(command="reminder", description="🔔 Напоминание и серия"),
    BotCommand(command="lang", description="🌐 Язык (RU / EN)"),
    BotCommand(command="history", description="📜 История раскладов"),
    BotCommand(command="invite", description="🎁 Пригласить друга (+1 расклад)"),
    BotCommand(command="fairness", description="🔐 Честная колода"),
    BotCommand(command="paysupport", description="⭐ Поддержка по оплате"),
    BotCommand(command="terms", description="📄 Условия сервиса"),
]

_USER_COMMANDS_EN = [
    BotCommand(command="start", description="Main menu"),
    BotCommand(command="draw", description="🃏 Card of the day"),
    BotCommand(command="arcana2027", description="✨ My 2027 Major Arcana"),
    BotCommand(command="full_reading", description="🔮 Full reading"),
    BotCommand(command="spreads", description="🃏 Choose spread format"),
    BotCommand(command="pair", description="💞 Dual-player pair reading"),
    BotCommand(command="gift", description="🎁 Gift a card to friend"),
    BotCommand(command="weekly", description="🌀 7-Day Tarot Wrapped"),
    BotCommand(command="packs", description="📦 Reading packs"),
    BotCommand(command="promo", description="🎟 Redeem promo code"),
    BotCommand(command="reminder", description="🔔 Daily reminder & streak"),
    BotCommand(command="lang", description="🌐 Language (RU / EN)"),
    BotCommand(command="history", description="📜 Reading history"),
    BotCommand(command="invite", description="🎁 Invite a friend (+1 reading)"),
    BotCommand(command="fairness", description="🔐 Fair deck & verification"),
    BotCommand(command="paysupport", description="⭐ Payment support"),
    BotCommand(command="terms", description="📄 Terms of service"),
]

_POLLING_BACKOFF = BackoffConfig(min_delay=5.5, max_delay=30.0, factor=1.5, jitter=0.2)


async def main() -> None:
    log_path = setup_logging()
    logging.info("Bot starting (log_file=%s)", log_path)

    session = AiohttpSession(timeout=60)
    bot = Bot(
        token=TELEGRAM_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN),
        session=session,
    )

    dp = Dispatcher()

    # Migration tombstone first: when MIGRATION_ENABLED is on it answers every
    # non-admin message with the new-bot notice; admin traffic still passes through.
    dp.include_router(migration.router)
    dp.include_router(admin.router)
    dp.include_router(start.router)
    dp.include_router(inline.router)
    dp.include_router(lang.router)
    dp.include_router(history.router)
    dp.include_router(showcase.router)
    dp.include_router(share.router)
    dp.include_router(reminder.router)
    dp.include_router(shop.router)
    dp.include_router(feedback.router)
    dp.include_router(followup.router)
    dp.include_router(seasonal.router)
    dp.include_router(social.router)
    dp.include_router(tarot.router)
    dp.include_router(payment.router)
    dp.include_router(referral.router)

    if not TAROT_SALT or TAROT_SALT == DEFAULT_TAROT_SALT:
        logging.warning(
            "SECURITY: TAROT_SALT is using the public default (%s). "
            "Set a unique secret TAROT_SALT in .env so Card of the Day draws cannot be precomputed.",
            DEFAULT_TAROT_SALT,
        )
    if not DB_ENCRYPTION_KEY:
        logging.warning(
            "SECURITY: DB_ENCRYPTION_KEY is not set — LLM provider API keys in SQLite are "
            "stored unencrypted at rest. Set DB_ENCRYPTION_KEY in .env to enable Fernet encryption."
        )

    await init_db()
    migrated_keys = await migrate_plaintext_provider_keys()
    if migrated_keys:
        logging.info("Encrypted %d legacy plaintext LLM provider key(s) in SQLite", migrated_keys)
    loaded_langs = await load_user_languages_from_db()
    logging.info("Loaded %d manual user language override(s)", loaded_langs)
    from bot.services.llm_client import llm_client
    from bot.services.pricing import load_prices_from_db

    await llm_client.load_from_db()
    await load_prices_from_db()

    if ADMIN_ID:

        async def _alert_admin(text: str) -> None:
            await bot.send_message(ADMIN_ID, text, parse_mode=None)

        llm_client.alert_callback = _alert_admin
    llm_client._start_health_monitor()

    try:
        await recover_stuck_payments(bot, ADMIN_ID)
    except Exception as e:
        logging.error("Stuck payment recovery failed: %s", e)

    me = await bot.get_me()
    if me.username:
        set_bot_username(me.username)

    # Register slash commands in Telegram menu
    await bot.set_my_commands(
        _USER_COMMANDS_RU, scope=BotCommandScopeAllPrivateChats(), language_code="ru"
    )
    await bot.set_my_commands(_USER_COMMANDS_EN, scope=BotCommandScopeAllPrivateChats())

    reminder_task: asyncio.Task[None] | None = None
    if REMINDER_ENABLED:
        reminder_task = asyncio.create_task(reminder_loop(bot))

    logging.info("Bot started (@%s)", me.username or "unknown")
    print("Bot started")
    try:
        await dp.start_polling(
            bot,
            polling_timeout=25,
            backoff_config=_POLLING_BACKOFF,
        )
    finally:
        if reminder_task is not None:
            reminder_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reminder_task
        await broadcast_manager.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped")
