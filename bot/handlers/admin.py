"""Административный контур управления и аналитики MVP."""

from __future__ import annotations

import logging
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import aiosqlite
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    Message,
)

import bot.database as db_module
from bot import config as bot_config
from bot.config import ADMIN_ID
from bot.database import (
    DB_PATH,
    FEEDBACK_REASONS,
    create_promo_code,
    deactivate_promo_code,
    get_broadcast_recipients,
    get_daily_sales_series,
    get_feedback_stats,
    get_funnel_and_retention_stats,
    get_growth_and_monetization_stats,
    get_payment_by_charge_id,
    get_recent_payments,
    get_recent_traces,
    get_retention_stats,
    get_source_attribution_stats,
    get_top_users,
    get_user_reminder,
    increment_free_spreads,
    list_promo_codes,
    update_payment_status,
    upsert_user_reminder,
)
from bot.i18n import t
from bot.keyboards import (
    admin_broadcast_cancel_active_kb,
    admin_broadcast_confirm_kb,
    admin_cancel_input_kb,
    admin_llm_home_kb,
    admin_main_kb,
    admin_provider_detail_kb,
    admin_provider_models_kb,
    get_bot_username,
    migration_announce_confirm_kb,
    provider_status_icon,
)
from bot.observatory.trace_analyzer import TraceAnalyzer
from bot.services.attribution import build_pick_links, build_source_link
from bot.services.broadcast import (
    BROADCAST_SEGMENTS,
    SEGMENT_LABELS_RU,
    BroadcastResult,
    broadcast_manager,
    format_broadcast_report,
    parse_broadcast_command,
)
from bot.services.llm_client import llm_client, mask_api_key, resolve_provider_name
from bot.services.migration import (
    announce_state,
    announce_status_text,
    migration_notice,
    request_announce_cancel,
    start_announce,
)
from bot.services.ops import create_db_snapshot, read_log_tail_bytes, resolve_log_path
from bot.services.pricing import (
    DEFAULT_SKU,
    MAX_PRICE_STARS,
    MIN_PRICE_STARS,
    SUPPORTED_SKUS,
    get_default_price,
    get_price_stars,
    has_price_override,
    reset_price_stars,
    set_price_stars,
)
from bot.services.promos import (
    MAX_PROMO_CREDITS,
    MAX_PROMO_DAYS,
    MAX_PROMO_USES,
    MIN_PROMO_CREDITS,
    MIN_PROMO_USES,
)
from bot.services.spreads import spread_display_name


def _is_admin(event: Message | CallbackQuery) -> bool:
    return bool(event.from_user and event.from_user.id == ADMIN_ID)


router = Router()
router.message.filter(_is_admin)
router.callback_query.filter(_is_admin)


class AdminLLMStates(StatesGroup):
    waiting_for_api_key = State()
    waiting_for_custom_model = State()


@router.message(Command("admin"))
async def admin_help(message: Message) -> None:
    help_text = (
        "⚡️ Панель управления\n\n"
        "🤖 /llm (/providers) — Управление LLM, моделями и ключами\n"
        "🔑 /setkey <provider> <key> — Загрузить API-ключ\n"
        "🧠 /setmodel <provider> <model> — Установить модель\n"
        "🔢 /setpriority <provider> <N> — Приоритет провайдера\n\n"
        "🏷 /price — Текущие цены раскладов и пакетов (Stars)\n"
        "🏷 /setprice <sku> <stars|reset> — Изменить цену без рестарта\n"
        "🎟 /newpromo <КОД> <расклады> <лимит> [дней] — Создать промокод\n"
        "🎟 /promos — Список промокодов и активаций\n"
        "⛔ /delpromo <КОД> — Отключить промокод\n"
        "⭐ /feedback [дни] — Оценки качества раскладов (👍 / 👎)\n"
        "📈 /stats — Статистика рантайма\n"
        "🎯 /sources [дни] — Атрибуция и выручка по источникам\n"
        "📊 /funnel [дни|all] — Воронка, D1/D7 Retention и рефералка\n"
        "🔗 /link <метка> — Сгенерировать UTM/src-ссылку\n"
        "👥 /users — Топ пользователей по раскладам\n"
        "🔗 /traces — Последние 20 трейсов с хэшами\n"
        "💳 /payments — Последние платежи Stars (ID для возврата)\n"
        "↩️ /refund <user_id> <charge_id> — Возврат Telegram Stars\n"
        "📢 /broadcast [all|ru|en|unpaid|reminders] <текст> — Фоновая рассылка\n"
        "📢 /broadcast status | cancel — Статус или остановка рассылки\n"
        "🎁 /give [ID] [кол-во] — Выдать бесплатные попытки\n"
        "📂 /getdb — Скачать консистентный WAL-снапшот БД\n"
        "📜 /getlogs — Скачать последние 500 строк логов\n"
    )
    await message.answer(help_text, parse_mode=None, reply_markup=admin_main_kb())


@router.message(Command("stats"))
async def admin_stats(message: Message) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        async with db.execute("SELECT COUNT(*) as total_users FROM users") as cursor:
            row_users = await cursor.fetchone()
        total_users = row_users["total_users"] if row_users else 0

        async with db.execute(
            "SELECT COUNT(*) as paid_readings FROM readings WHERE paid = 1"
        ) as cursor:
            row_paid = await cursor.fetchone()
        paid_readings = row_paid["paid_readings"] if row_paid else 0

        ledger_stars = 0
        try:
            async with db.execute(
                "SELECT COALESCE(SUM(amount_stars), 0) AS stars_sum"
                " FROM payments WHERE status IN ('completed', 'compensated', 'processing')"
            ) as cursor:
                row_stars = await cursor.fetchone()
            ledger_stars = int(row_stars["stars_sum"] or 0) if row_stars else 0
        except Exception:
            ledger_stars = 0

        total_stars = (
            ledger_stars
            if ledger_stars > 0
            else (paid_readings * get_price_stars() if paid_readings > 0 else 0)
        )

        analyzer = TraceAnalyzer(db)
        metrics = await analyzer.calculate_retention_and_conversion()

    try:
        ret = await get_retention_stats()
    except Exception:
        ret = {"active_reminders": 0, "active_streaks": 0, "max_streak": 0}

    try:
        fb = await get_feedback_stats()
    except Exception:
        fb = {"likes": 0, "dislikes": 0, "total": 0, "positive_rate": 0.0}

    try:
        series = await get_daily_sales_series(7)
    except Exception:
        series = [
            ((datetime.now() - timedelta(days=i)).strftime("%m-%d"), 0) for i in range(6, -1, -1)
        ]
    labels = [day for day, _ in series]
    values = [cnt for _, cnt in series]

    chart_url = (
        f"https://quickchart.io/chart?c={{type:'bar',data:{{labels:{labels},"
        f"datasets:[{{label:'Sales',data:{values},"
        f"backgroundColor:'rgba(255,153,0,0.6)'}}]}}}}"
    )

    free_active = metrics.state_distribution.get("state_free_active", 0)
    paid_terminal = metrics.state_distribution.get("state_paid_terminal", 0)
    csat_part = f"{fb['positive_rate'] * 100:.0f}%" if int(fb.get("total", 0)) > 0 else "—"

    stats_text = (
        "📊 Расширенная статистика рантайма\n\n"
        f"👤 Юзеров всего: `{total_users}`\n"
        f"💰 Оплат всего: `{paid_readings}`\n"
        f"⭐️ Выручка: `{total_stars} Stars`\n"
        f"📈 Конверсия (CR): `{metrics.conversion_rate * 100:.2f}%`\n"
        f"🔄 Активные сессии (Free): `{free_active}`\n"
        f"🔒 Завершенные сессии (Paid): `{paid_terminal}`\n"
        f"🔔 Напоминания (opt-in): `{ret['active_reminders']}` · "
        f"Серии: `{ret['active_streaks']}` (макс: `{ret['max_streak']}`)\n"
        f"⭐ Оценки качества: 👍 {fb['likes']} / 👎 {fb['dislikes']} ({csat_part})\n"
        "🎯 Источники: /sources · Воронка: /funnel"
    )

    try:
        await message.answer_photo(
            photo=chart_url,
            caption=stats_text,
            parse_mode=None,
        )
    except Exception:
        await message.answer(stats_text, parse_mode=None)


async def _safe_admin_answer(message: Message, text: str, **kwargs: Any) -> Any:
    try:
        return await message.answer(text, **kwargs)
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            return await message.answer(text, parse_mode=None, **kwargs)
        raise


def _resolve_admin_chat_id(message: Message) -> int:
    chat: object = getattr(message, "chat", None)
    raw_cid: object = getattr(chat, "id", None)
    if isinstance(raw_cid, int) and not isinstance(raw_cid, bool):
        return raw_cid
    if message.from_user is not None:
        uid: object = message.from_user.id
        if isinstance(uid, int) and not isinstance(uid, bool):
            return uid
    return ADMIN_ID


async def _disable_reminder_if_exists(uid: int) -> None:
    try:
        rem = await get_user_reminder(uid)
        if rem is not None and rem.get("enabled"):
            await upsert_user_reminder(uid, enabled=False)
    except Exception as e:
        logging.debug("[broadcast] disable reminder skipped uid=%s: %s", uid, e)


@router.message(Command("broadcast"))
async def admin_broadcast(message: Message, command: CommandObject | None = None) -> None:
    raw_args = (command.args if (command is not None and command.args is not None) else "").strip()
    lower_args = raw_args.lower()

    if lower_args == "status":
        await _safe_admin_answer(message, broadcast_manager.status_text(), parse_mode=None)
        return

    if lower_args == "cancel":
        if broadcast_manager.request_cancel():
            await _safe_admin_answer(
                message,
                "🛑 Запрос на остановку фоновой рассылки отправлен.",
                parse_mode=None,
            )
        else:
            await _safe_admin_answer(
                message,
                "ℹ️ Сейчас нет активной фоновой рассылки.",
                parse_mode=None,
            )
        return

    parsed = parse_broadcast_command(raw_args)
    if parsed is None:
        segments_str = " | ".join(BROADCAST_SEGMENTS)
        await _safe_admin_answer(
            message,
            (
                "❗ Формат: /broadcast [сегмент] <текст>\n"
                f"Доступные сегменты: {segments_str}\n"
                "Управление: /broadcast status · /broadcast cancel"
            ),
            parse_mode=None,
        )
        return

    if broadcast_manager.is_running():
        await _safe_admin_answer(
            message,
            broadcast_manager.status_text(),
            reply_markup=admin_broadcast_cancel_active_kb(),
            parse_mode=None,
        )
        return

    segment, text = parsed
    recipients = await get_broadcast_recipients(segment)
    if not recipients:
        seg_label = SEGMENT_LABELS_RU.get(segment, segment)
        await _safe_admin_answer(
            message,
            f"ℹ️ В сегменте «{seg_label}» ({segment}) нет получателей.",
            parse_mode=None,
        )
        return

    draft = broadcast_manager.create_draft(
        segment=segment,
        text=text,
        admin_chat_id=_resolve_admin_chat_id(message),
        recipient_count=len(recipients),
    )
    seg_label = SEGMENT_LABELS_RU.get(segment, segment)
    preview = text if len(text) <= 800 else f"{text[:797]}..."
    await _safe_admin_answer(
        message,
        (
            "📢 Подтверждение рассылки\n\n"
            f"• Сегмент: {seg_label} ({segment})\n"
            f"• Получателей: {len(recipients)}\n\n"
            f"Текст:\n{preview}"
        ),
        reply_markup=admin_broadcast_confirm_kb(draft.job_id, len(recipients)),
        parse_mode=None,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("adm_bc:")))
async def handle_admin_broadcast_callback(callback: CallbackQuery) -> None:
    if not callback.data:
        await callback.answer()
        return

    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )
    parts = callback.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    job_id = parts[2] if len(parts) > 2 else ""

    if action == "abort":
        stopped = broadcast_manager.request_cancel()
        msg_text = (
            "🛑 Запрос на остановку рассылки отправлен. Дожидаемся завершения текущего шага..."
            if stopped
            else "ℹ️ Активной рассылки уже нет."
        )
        if callback.message is not None:
            await _safe_edit_text(target_msg, msg_text)
        await callback.answer("Остановка запрошена" if stopped else "Нет активной рассылки")
        return

    if action == "cancel":
        broadcast_manager.discard_draft(job_id)
        if callback.message is not None:
            await _safe_edit_text(target_msg, "❌ Рассылка отменена.")
        await callback.answer("Отменено")
        return

    if action == "confirm":
        draft = broadcast_manager.pop_draft(job_id)
        if draft is None:
            if callback.message is not None:
                await _safe_edit_text(target_msg, "⚠️ Черновик рассылки устарел или уже запущен.")
            await callback.answer("Черновик устарел")
            return

        if broadcast_manager.is_running():
            if callback.message is not None:
                await _safe_edit_text(
                    target_msg,
                    broadcast_manager.status_text(),
                    reply_markup=admin_broadcast_cancel_active_kb(),
                )
            await callback.answer("Уже запущена другая рассылка")
            return

        recipients = await get_broadcast_recipients(draft.segment)
        if not recipients:
            seg_label = SEGMENT_LABELS_RU.get(draft.segment, draft.segment)
            if callback.message is not None:
                await _safe_edit_text(
                    target_msg,
                    f"ℹ️ В сегменте «{seg_label}» ({draft.segment}) нет получателей.",
                )
            await callback.answer("Нет получателей")
            return

        if callback.bot is None:
            await callback.answer("Bot недоступен")
            return

        bot_ref = callback.bot

        async def _notify_admin_complete(result: BroadcastResult) -> None:
            try:
                await bot_ref.send_message(
                    draft.admin_chat_id,
                    format_broadcast_report(result),
                    parse_mode=None,
                )
            except Exception as e:
                logging.warning("[broadcast] failed to send report to admin: %s", e)

        broadcast_manager.start_background(
            bot=bot_ref,
            draft=draft,
            recipients=recipients,
            on_blocked=_disable_reminder_if_exists,
            on_complete=_notify_admin_complete,
        )
        seg_label = SEGMENT_LABELS_RU.get(draft.segment, draft.segment)
        if callback.message is not None:
            await _safe_edit_text(
                target_msg,
                (
                    "🚀 Фоновая рассылка запущена\n\n"
                    f"• Сегмент: {seg_label} ({draft.segment})\n"
                    f"• Получателей: {len(recipients)}\n"
                    "Отчёт придёт отдельным сообщением по завершении."
                ),
                reply_markup=admin_broadcast_cancel_active_kb(),
            )
        await callback.answer("Рассылка запущена")
        return

    await callback.answer()


@router.message(Command("announce_migration"))
async def admin_announce_migration(message: Message, command: CommandObject | None = None) -> None:
    """Broadcast the localized migration notice with a deep-link button to all users."""
    raw_args = (command.args if (command is not None and command.args is not None) else "").strip()
    lower_args = raw_args.lower()

    if lower_args == "status":
        await _safe_admin_answer(message, announce_status_text(), parse_mode=None)
        return

    if lower_args == "cancel":
        if request_announce_cancel():
            await _safe_admin_answer(
                message,
                "🛑 Запрос на остановку рассылки миграции отправлен.",
                parse_mode=None,
            )
        else:
            await _safe_admin_answer(
                message,
                "ℹ️ Сейчас нет активной рассылки миграции.",
                parse_mode=None,
            )
        return

    if announce_state.running:
        await _safe_admin_answer(message, announce_status_text(), parse_mode=None)
        return

    recipients = await get_broadcast_recipients("all")
    if not recipients:
        await _safe_admin_answer(
            message,
            "ℹ️ Нет получателей: таблица users пуста.",
            parse_mode=None,
        )
        return

    preview_en = migration_notice("en")
    preview_ru = migration_notice("ru")
    await _safe_admin_answer(
        message,
        (
            "📢 Рассылка уведомления о переезде\n\n"
            f"• Получателей: {len(recipients)}\n"
            "• Текст локализуется по языку пользователя (RU / EN),"
            " для остальных — двуязычный\n"
            "• К каждому сообщению крепится кнопка с диплинком на нового бота\n\n"
            f"— EN —\n{preview_en}\n\n— RU —\n{preview_ru}"
        ),
        reply_markup=migration_announce_confirm_kb(len(recipients)),
        parse_mode=None,
    )


@router.callback_query(lambda c: bool(c.data and c.data.startswith("migm_bc:")))
async def handle_migration_announce_callback(callback: CallbackQuery) -> None:
    """Confirm or cancel the pending migration announcement broadcast."""
    if not callback.data:
        await callback.answer()
        return
    action = callback.data.split(":", 1)[1]
    target_msg = (
        callback.message
        if isinstance(callback.message, Message)
        else cast("Message", callback.message)
    )

    if action == "cancel":
        await _safe_edit_text(target_msg, "❌ Рассылка миграции отменена.")
        await callback.answer("Отменено")
        return

    if action == "confirm":
        if announce_state.running:
            await callback.answer("Рассылка уже идёт", show_alert=True)
            return
        if callback.bot is None:
            await callback.answer("Bot недоступен")
            return
        admin_chat_id = (
            _resolve_admin_chat_id(target_msg) if callback.message is not None else ADMIN_ID
        )
        start_announce(callback.bot, admin_chat_id)
        await _safe_edit_text(
            target_msg,
            (
                "🚀 Рассылка уведомления о переезде запущена\n\n"
                "Отчёт придёт отдельным сообщением по завершении.\n"
                "Управление: /announce_migration status · /announce_migration cancel"
            ),
        )
        await callback.answer("Рассылка запущена")
        return

    await callback.answer()


@router.message(Command("give"))
async def admin_give(message: Message, command: CommandObject) -> None:
    if not command.args:
        await _safe_admin_answer(message, "❗ Укажите: /give <user_id> <кол-во>")
        return

    parts = command.args.split()
    if len(parts) != 2:
        await _safe_admin_answer(message, "❗ Формат: /give <user_id> <кол-во>")
        return

    try:
        target_id = int(parts[0])
        amount = int(parts[1])
    except ValueError:
        await _safe_admin_answer(message, "❗ user_id и кол-во должны быть числами.")
        return

    await increment_free_spreads(target_id, amount=amount)
    await message.answer(
        f"✅ Пользователю {target_id} выдано {amount} бесплатных раскладов.", parse_mode=None
    )


@router.message(Command("getdb"))
async def admin_getdb(message: Message) -> None:
    source_db = DB_PATH if DB_PATH != bot_config.DB_PATH else db_module.DB_PATH
    tmp_dir: Path | None = None
    try:
        tmp_dir, snapshot_path = await create_db_snapshot(source_db)
        size_kb = max(1, snapshot_path.stat().st_size // 1024)
        await message.answer_document(
            FSInputFile(snapshot_path, filename=snapshot_path.name),
            caption=f"📂 WAL-консистентный снапшот БД ({size_kb} КБ, ключи LLM очищены)",
            parse_mode=None,
        )
    except Exception as e:
        await _safe_admin_answer(
            message,
            f"❌ Ошибка резервного копирования: {e}",
            parse_mode=None,
        )
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


@router.message(Command("getlogs"))
async def admin_getlogs(message: Message) -> None:
    log_path = resolve_log_path()
    if log_path is None:
        await message.answer(
            "❌ Файл bot.log не найден. Логирование в файл не настроено.", parse_mode=None
        )
        return
    try:
        payload, line_count = read_log_tail_bytes(log_path, max_lines=500)
        if not payload:
            await message.answer("ℹ️ Файл логов пока пуст.", parse_mode=None)
            return
        await message.answer_document(
            BufferedInputFile(payload, filename=log_path.name),
            caption=f"📜 Логи ({line_count} строк из {log_path.name})",
            parse_mode=None,
        )
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}", parse_mode=None)


@router.message(Command("users"))
async def admin_users(message: Message) -> None:
    rows = await get_top_users(limit=10)
    if not rows:
        await message.answer("👥 Пользователей пока нет.")
        return

    lines = ["👥 Топ пользователей\n"]
    for i, (user_id, username, total, paid) in enumerate(rows, 1):
        name = f"@{username}" if username else f"id:{user_id}"
        cr = f"{paid / total * 100:.0f}%" if total > 0 else "—"
        lines.append(f"{i}. {name} — {total} раскладов, {paid} оплач. (CR {cr})")

    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("traces"))
async def admin_traces(message: Message) -> None:
    rows = await get_recent_traces(limit=20)
    if not rows:
        await message.answer("🔗 Трейсов пока нет.")
        return

    lines = ["🔗 Последние трейсы\n"]
    for user_id, spread, ts, trace_hash in rows:
        hash_display = f"`{trace_hash[:12]}…`" if trace_hash else "_(нет хэша)_"
        lines.append(f"uid:{user_id} | {spread} | {ts[:16]} | {hash_display}")

    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("payments"))
async def admin_payments(message: Message) -> None:
    rows = await get_recent_payments(limit=15)
    if not rows:
        await message.answer("💳 Платежей Stars пока нет.", parse_mode=None)
        return

    lines = ["💳 Последние платежи Telegram Stars\n"]
    for row in rows:
        lines.append(
            f"uid:{row['user_id']} | {row['amount_stars']}★ | {row['status']} | "
            f"{row['sku']} | {row['telegram_payment_charge_id']}"
        )
    lines.append("")
    lines.append("Для возврата: /refund <user_id> <charge_id>")
    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("refund"))
async def admin_refund(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer(
            "❗ Формат: /refund <user_id> <telegram_payment_charge_id>",
            parse_mode=None,
        )
        return

    try:
        target_user_id = int(parts[0])
    except ValueError:
        target_user_id = 0

    charge_id = parts[1].strip()
    if target_user_id <= 0 or not charge_id:
        await message.answer(
            "❗ Формат: /refund <user_id> <telegram_payment_charge_id>",
            parse_mode=None,
        )
        return

    if not message.bot:
        return

    try:
        existing = await get_payment_by_charge_id(charge_id)
    except Exception:
        existing = None

    if existing is not None:
        if existing["status"] == "refunded":
            await message.answer(
                f"⚠️ Платёж {charge_id} уже помечен как refunded в БД.",
                parse_mode=None,
            )
            return
        if int(existing["user_id"]) != target_user_id:
            await message.answer(
                f"❌ user_id ({target_user_id}) не совпадает с владельцем платежа в БД "
                f"({existing['user_id']}).",
                parse_mode=None,
            )
            return

    try:
        ok = await message.bot.refund_star_payment(
            user_id=target_user_id,
            telegram_payment_charge_id=charge_id,
        )
    except Exception as e:
        await message.answer(f"❌ Ошибка возврата Stars: {e}", parse_mode=None)
        return

    if not ok:
        await message.answer("❌ Telegram вернул отказ при возврате Stars.", parse_mode=None)
        return

    try:
        await update_payment_status(charge_id, "refunded")
    except Exception:
        pass

    try:
        await message.bot.send_message(
            target_user_id,
            f"↩️ Возврат Telegram Stars оформлен.\nID платежа: {charge_id}",
            parse_mode=None,
        )
    except Exception:
        pass

    await message.answer(
        f"✅ Возврат Stars выполнен.\nuser_id: {target_user_id}\ncharge_id: {charge_id}",
        parse_mode=None,
    )


@router.message(Command("price"))
async def admin_price(message: Message) -> None:
    lines = ["🏷 Текущие цены раскладов (Telegram Stars)", ""]
    for sku in SUPPORTED_SKUS:
        current = get_price_stars(sku)
        default = get_default_price(sku)
        source = "SQLite (/setprice)" if has_price_override(sku) else ".env"
        lines.append(f"• {sku}: {current} Stars (источник: {source}, базовая из .env: {default})")
    lines += [
        "",
        "Изменить без рестарта:",
        "/setprice <число> — для full_reading",
        "/setprice <sku> <число> — для конкретного формата",
        "/setprice <sku> reset — вернуть значение из .env",
    ]
    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("setprice"))
async def admin_setprice(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").split()
    skus_hint = ", ".join(SUPPORTED_SKUS)
    if len(parts) not in (1, 2):
        await message.answer(
            "❗ Формат: /setprice <Stars> или /setprice <sku> <Stars|reset>\n"
            f"Доступные SKU: {skus_hint}\n"
            f"Допустимый диапазон: {MIN_PRICE_STARS}–{MAX_PRICE_STARS} Stars.",
            parse_mode=None,
        )
        return

    if len(parts) == 1:
        sku = DEFAULT_SKU
        val_raw = parts[0].strip().lower()
    else:
        sku = parts[0].strip().lower()
        val_raw = parts[1].strip().lower()

    if sku not in SUPPORTED_SKUS:
        await message.answer(f"❌ Неизвестный SKU: {sku}. Доступны: {skus_hint}", parse_mode=None)
        return

    if val_raw == "reset":
        restored = await reset_price_stars(sku=sku)
        await message.answer(
            f"✅ Цена расклада ({sku}) сброшена к значению из .env: {restored} Stars.",
            parse_mode=None,
        )
        return

    try:
        amount = int(val_raw)
    except ValueError:
        await message.answer(
            "❗ Укажите целое число Stars (например `/setprice 49` или `/setprice love_deep 99`) "
            "или `reset`.",
            parse_mode=None,
        )
        return

    if not (MIN_PRICE_STARS <= amount <= MAX_PRICE_STARS):
        await message.answer(
            f"❗ Цена должна быть от {MIN_PRICE_STARS} до {MAX_PRICE_STARS} Stars.",
            parse_mode=None,
        )
        return

    updated = await set_price_stars(amount, sku=sku)
    await message.answer(
        f"✅ Цена расклада ({sku}) обновлена: {updated} Stars.\n"
        "Новые инвойсы и кнопки уже используют эту цену (сохранено в БД).",
        parse_mode=None,
    )


def _pct(num: int, den: int) -> str:
    return f"{(num / den) * 100:.1f}%" if den > 0 else "0.0%"


@router.message(Command("sources"))
async def admin_sources(message: Message, command: CommandObject) -> None:
    raw_arg = (command.args or "").strip().lower()
    days: int | None = None
    if raw_arg and raw_arg != "all":
        try:
            parsed_days = int(raw_arg)
        except ValueError:
            await message.answer(
                "❗ Формат: /sources или /sources <дней> (например `/sources 7`, `/sources all`).",
                parse_mode=None,
            )
            return
        if not (1 <= parsed_days <= 3650):
            await message.answer("❗ Число дней должно быть от 1 до 3650.", parse_mode=None)
            return
        days = parsed_days

    rows = await get_source_attribution_stats(days=days, limit=20)
    period = f"за {days} дн." if days is not None else "за всё время"
    lines = [f"🎯 Атрибуция и выручка по источникам ({period})", ""]

    if not rows:
        lines.append("Пока нет данных о пользователях и источниках за этот период.")
    else:
        tot_users = 0
        tot_paid = 0
        tot_stars = 0
        for row in rows:
            src = str(row["source"])
            u = int(row["users"])
            a = int(row["activated_users"])
            inv = int(row["invoice_users"])
            p = int(row["paying_users"])
            stars = int(row["stars"])
            tot_users += u
            tot_paid += p
            tot_stars += stars
            arpu = f"{stars / u:.1f}" if u > 0 else "0.0"
            lines.append(
                f"• {src}: юзеров {u} → карты {a} ({_pct(a, u)})"
                f" → чеки {inv} → оплаты {p} ({_pct(p, u)}) | {stars}★ (ARPU {arpu}★)"
            )
        lines.append("")
        lines.append(
            f"Итого: юзеров {tot_users} • оплатили {tot_paid} ({_pct(tot_paid, tot_users)})"
            f" • {tot_stars}★"
        )

    lines.append("")
    lines.append("Создать метку для рекламы/поста: /link <метка>")
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3997] + "..."
    await message.answer(text, parse_mode=None)


@router.message(Command("funnel"))
async def admin_funnel(message: Message, command: CommandObject) -> None:
    raw_arg = (command.args or "").strip().lower()
    days: int | None = 30
    if raw_arg == "all":
        days = None
    elif raw_arg:
        try:
            parsed_days = int(raw_arg)
        except ValueError:
            await message.answer(
                "❗ Формат: /funnel [дней|all] (например `/funnel 7` или `/funnel all`).",
                parse_mode=None,
            )
            return
        if not (1 <= parsed_days <= 3650):
            await message.answer("❗ Число дней должно быть от 1 до 3650.", parse_mode=None)
            return
        days = parsed_days

    data = await get_funnel_and_retention_stats(days=days)
    users_total = int(data["users_total"])
    starts = int(data["starts"])
    card_draws = int(data["card_draws"])
    topic_selected = int(data["topic_selected"])
    invoices = int(data["invoices"])
    paid_users = int(data["paid_users"])
    stars_total = int(data["stars_total"])
    d1_cohort = int(data["d1_cohort"])
    d1_retained = int(data["d1_retained"])
    d7_cohort = int(data["d7_cohort"])
    d7_retained = int(data["d7_retained"])
    referrals_total = int(data["referrals_total"])
    referrals_activated = int(data["referrals_activated"])

    entry_base = max(starts, users_total)
    period = f"за {days} дн." if days is not None else "за всё время"
    lines = [
        f"📊 Воронка, удержание и рефералка ({period})",
        "",
        "Воронка (уникальные пользователи):",
        f"1. Старт / новые юзеры: {entry_base} (новых в БД: {users_total})",
        f"2. Карта дня: {card_draws} ({_pct(card_draws, entry_base)})",
        f"3. Выбор темы / вопроса: {topic_selected} ({_pct(topic_selected, card_draws)})",
        f"4. Счёт Stars выставлен: {invoices} ({_pct(invoices, topic_selected)})",
        (
            f"5. Оплата Stars: {paid_users} "
            f"({_pct(paid_users, invoices)} от счетов · {_pct(paid_users, entry_base)} сквозная)"
        ),
        f"💰 Выручка за период: {stars_total} Stars",
        "",
        "Реальный Retention (повторный расклад по дате регистрации):",
        f"• D1 Retention: {d1_retained}/{d1_cohort} ({_pct(d1_retained, d1_cohort)})",
        f"• D7 Retention (D7–D13): {d7_retained}/{d7_cohort} ({_pct(d7_retained, d7_cohort)})",
        "",
        (
            f"🤝 Рефералка (всего): приглашено {referrals_total} • "
            f"активировано {referrals_activated} ({_pct(referrals_activated, referrals_total)})"
        ),
    ]
    if days is None and users_total > 0:
        lines.append(f"• K-factor: {referrals_activated / users_total:.2f}")

    try:
        growth = await get_growth_and_monetization_stats(days=days)
    except Exception:
        growth = None

    if growth is not None:
        total_pay = int(growth["total_payments"])
        unique_pay = int(growth["unique_payers"])
        repeat_pay = int(growth["repeat_payers"])
        aov = float(growth["aov_stars"])
        arppu = float(growth["arppu_stars"])
        lines.extend(
            [
                "",
                "💳 Монетизация и LTV:",
                (
                    f"• Платежей: {total_pay} · Платящих: {unique_pay} · "
                    f"Повторных: {repeat_pay} ({_pct(repeat_pay, unique_pay)})"
                ),
                f"• AOV: {aov:.1f}★ · ARPPU: {arppu:.1f}★",
                (
                    f"• Тизер показан: {growth['teasers_shown']} · "
                    f"Гайд Stars: {growth['stars_guide_views']} · "
                    f"Апселл пакетов: {growth['upsell_shown']}"
                ),
            ]
        )
        sku_rows = growth.get("sku_breakdown", [])
        if sku_rows:
            lines.append("• Выручка по SKU:")
            for item in sku_rows:
                lines.append(f"  - {item['sku']}: {item['count']} шт. · {item['stars']}★")

        chk_total = int(growth["checkin_total"])
        chk_hits = int(growth["checkin_hits"])
        lines.extend(
            [
                "",
                "🚀 Новые сценарии (вирал и удержание):",
                (
                    f"• Аркан 2027 (прогнозов): {growth['arcana2027_readings']} · "
                    f"Итог недели: {growth['weekly_generated']} · "
                    f"Инлайн: {growth['inline_chosen']}"
                ),
                (
                    f"• Парные: {growth['pair_completed']}/{growth['pair_created']} завершено · "
                    f"Подарки: {growth['gift_claimed']}/{growth['gift_created']} открыто"
                ),
                f"• Вечерний чек-ин (в точку): {chk_hits}/{chk_total} ({_pct(chk_hits, chk_total)})",
            ]
        )

    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("link", "utm"))
async def admin_link(message: Message, command: CommandObject) -> None:
    raw_tag = (command.args or "").strip()
    if not raw_tag:
        await message.answer(
            "❗ Укажите метку источника, например:\n"
            "/link tg_ads_tarot\n"
            "/link channel_post_01\n"
            "/link pick tarot_channel_1",
            parse_mode=None,
        )
        return

    bot_username = get_bot_username()
    bot_obj: object = getattr(message, "bot", None)
    get_me_fn: object = getattr(bot_obj, "get_me", None)
    if bot_obj is not None and callable(get_me_fn):
        try:
            me = await get_me_fn()
            live_uname: object = getattr(me, "username", None)
            if isinstance(live_uname, str) and live_uname.strip():
                bot_username = live_uname.strip()
        except Exception:
            pass

    lower_args = raw_tag.lower()
    if lower_args == "pick" or lower_args.startswith("pick "):
        pick_tag_raw = raw_tag[4:].strip()
        built_pick = build_pick_links(bot_username, pick_tag_raw) if pick_tag_raw else None
        if built_pick is None:
            await message.answer(
                "❗ Укажите метку канала для интерактива, например:\n/link pick channel_taro_01",
                parse_mode=None,
            )
            return
        campaign, slot_links = built_pick
        lines = [
            f"🃏 Ссылки для интерактива «Карта 1 / 2 / 3» (кампания: pick_{campaign})",
            "",
        ]
        for slot, slot_url in slot_links:
            lines.append(f"• Карта {slot}: {slot_url}")
        lines.extend(["", "Все переходы автоматически попадут в /sources."])
        await message.answer("\n".join(lines), parse_mode=None)
        return

    built = build_source_link(bot_username, raw_tag)
    if built is None:
        await message.answer(
            "❗ Некорректная метка. Используйте латиницу, цифры, `_` или `-` "
            "(слова `organic` и `referral` зарезервированы).",
            parse_mode=None,
        )
        return

    tag, url = built
    await message.answer(
        "🔗 Ссылка атрибуции готова\n\n"
        f"• Метка: {tag}\n"
        f"• Ссылка: {url}\n\n"
        "Переходы по ней автоматически попадут в /sources.",
        parse_mode=None,
    )


# Alias for backward compatibility with tests
give_spreads = admin_give


# ---------------------------------------------------------------------------
# Multi-Provider LLM Management (OpenRouter, Gemini, Cerebras, Z.AI, Groq, OpenAI)
# ---------------------------------------------------------------------------

_PROVIDER_EXAMPLES: dict[str, str] = {
    "openrouter": "google/gemini-2.5-flash-lite или google/gemini-3.1-flash-lite",
    "groq": "openai/gpt-oss-20b или llama-3.3-70b-versatile",
    "openai": "gpt-4o-mini или gpt-4o",
    "gemini": "gemini-2.5-flash-lite или gemini-3.1-flash-lite",
    "cerebras": "qwen-3.8-27b или gpt-oss-120b",
    "zai": "glm-4.7-flash или glm-5.3-flash",
}


async def _safe_delete_message(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


async def _safe_edit_text(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    try:
        await message.edit_text(text, parse_mode=None, reply_markup=reply_markup)
    except Exception as e:
        if "message is not modified" in str(e).lower():
            return
        await message.answer(text, parse_mode=None, reply_markup=reply_markup)


def _get_provider_merged_info(name: str) -> dict[str, Any] | None:
    canonical = resolve_provider_name(name) or name
    models_map = {str(p["name"]): p for p in llm_client.get_models_info()}
    stats_map = {str(p["name"]): p for p in llm_client.get_provider_stats()}
    if canonical not in models_map:
        return None
    merged = dict(models_map[canonical])
    if canonical in stats_map:
        merged.update(stats_map[canonical])
        # Restore list of model strings overwritten by integer count in stats
        merged["models"] = models_map[canonical]["models"]
    return merged


def _render_llm_dashboard() -> tuple[str, InlineKeyboardMarkup]:
    infos = llm_client.get_models_info()
    stats_by_name = {str(s["name"]): s for s in llm_client.get_provider_stats()}

    lines = [
        "🤖 Мультипровайдерная архитектура LLM (LiteLLM)",
        "Порядок фоллбэка сверху вниз по приоритету:\n",
    ]
    for info in infos:
        name = str(info["name"])
        st = stats_by_name.get(name, {})
        icon = provider_status_icon(info)
        prio = info["priority"]
        display = info["display_name"]
        model = info["active_model"]
        masked = info["masked_key"]
        rt = st.get("response_time_ms", 0.0)
        errs = st.get("error_count", 0)
        last_err = st.get("last_error")

        state_note = ""
        if not info["enabled"]:
            state_note = " [ВЫКЛЮЧЕН]"
        elif not info["has_key"]:
            state_note = " [НЕТ КЛЮЧА]"

        line = f"{icon} #{prio} {display}{state_note}\n   Модель: {model}\n   Ключ: {masked}"
        if rt:
            line += f" | {rt:.0f} ms"
        if errs:
            line += f" | Ошибок: {errs}"
        if last_err and info["has_key"]:
            line += f"\n   ⚠️ {str(last_err)[:80]}"
        lines.append(line)

    lines.append("\nВыберите провайдера ниже для смены модели, ключа или приоритета.")
    return "\n\n".join(lines), admin_llm_home_kb(infos)


def _render_provider_detail(name: str) -> tuple[str, InlineKeyboardMarkup] | None:
    info = _get_provider_merged_info(name)
    if info is None:
        return None

    icon = provider_status_icon(info)
    enabled_str = "Включен" if info["enabled"] else "Выключен"
    status_str = str(info["status"]) if info["has_key"] else "ключ не задан"
    rt = float(info.get("response_time_ms") or 0.0)
    errs = int(info.get("error_count") or 0)
    last_err = info.get("last_error")

    lines = [
        f"{icon} Провайдер: {info['display_name']} ({info['name']})",
        f"🔢 Приоритет: #{info['priority']}",
        f"⚙️ Активность: {enabled_str}",
        f"🩺 Статус: {status_str}",
        f"🔑 API-ключ: {info['masked_key']}",
        f"🧠 Активная модель: {info['active_model']}",
        f"🔗 LiteLLM ID: {info['litellm_model']}",
    ]
    if rt > 0:
        lines.append(f"⏱ Отклик: {rt:.0f} ms")
    if errs > 0:
        lines.append(f"❗️ Счётчик ошибок: {errs}")
    if last_err and info["has_key"]:
        lines.append(f"⚠️ Последняя ошибка: {str(last_err)[:160]}")

    return "\n".join(lines), admin_provider_detail_kb(info)


def _render_provider_models(name: str) -> tuple[str, InlineKeyboardMarkup] | None:
    info = _get_provider_merged_info(name)
    if info is None:
        return None
    text = (
        f"🧠 Выбор модели для {info['display_name']}\n\n"
        f"Текущая модель: {info['active_model']}\n"
        f"LiteLLM строка: {info['litellm_model']}\n\n"
        "Выберите пресет из списка или нажмите «Ввести свою модель вручную»:"
    )
    return text, admin_provider_models_kb(info)


@router.message(Command("llm", "providers"))
async def cmd_llm(message: Message, state: FSMContext | None = None) -> None:
    if state is not None:
        await state.clear()
    text, kb = _render_llm_dashboard()
    await message.answer(text, parse_mode=None, reply_markup=kb)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext | None = None) -> None:
    if state is not None:
        current = await state.get_state()
        await state.clear()
        if current:
            text, kb = _render_llm_dashboard()
            await message.answer("❌ Ввод отменён.\n\n" + text, parse_mode=None, reply_markup=kb)
            return
    await message.answer("Нет активного ввода.", parse_mode=None)


@router.message(Command("setkey"))
async def cmd_setkey(
    message: Message,
    command: CommandObject,
    state: FSMContext | None = None,
) -> None:
    if state is not None:
        await state.clear()

    if not command.args:
        await message.answer(
            "❗ Формат: /setkey <openrouter|groq|openai|gemini> <API_KEY>\n"
            "Сообщение с ключом будет автоматически удалено из чата.",
            parse_mode=None,
        )
        return

    parts = command.args.strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer(
            "❗ Формат: /setkey <openrouter|groq|openai|gemini> <API_KEY>",
            parse_mode=None,
        )
        return

    raw_provider, raw_key = parts[0], parts[1].strip()
    # Delete message containing secret key immediately
    await _safe_delete_message(message)

    canonical = resolve_provider_name(raw_provider)
    if canonical is None:
        await message.answer(
            f"❌ Неизвестный провайдер '{raw_provider}'. Доступны: openrouter, groq, openai, gemini.",
            parse_mode=None,
        )
        return

    await llm_client.reload_provider(canonical, raw_key)
    rendered = _render_provider_detail(canonical)
    if rendered is None:
        return
    detail_text, kb = rendered
    await message.answer(
        f"✅ Ключ для {canonical} сохранён ({mask_api_key(raw_key)}).\n\n{detail_text}",
        parse_mode=None,
        reply_markup=kb,
    )


@router.message(Command("setmodel"))
async def cmd_setmodel(
    message: Message,
    command: CommandObject,
    state: FSMContext | None = None,
) -> None:
    if state is not None:
        await state.clear()

    if not command.args:
        await message.answer(
            "❗ Формат: /setmodel <openrouter|groq|openai|gemini> <model_id>",
            parse_mode=None,
        )
        return

    parts = command.args.strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer(
            "❗ Формат: /setmodel <openrouter|groq|openai|gemini> <model_id>",
            parse_mode=None,
        )
        return

    raw_provider, model_id = parts[0], parts[1].strip()
    canonical = resolve_provider_name(raw_provider)
    if canonical is None:
        await message.answer(
            f"❌ Неизвестный провайдер '{raw_provider}'. Доступны: openrouter, groq, openai, gemini.",
            parse_mode=None,
        )
        return

    ok = await llm_client.set_custom_model(canonical, model_id)
    if not ok:
        await message.answer("❌ Не удалось установить модель.", parse_mode=None)
        return

    rendered = _render_provider_detail(canonical)
    if rendered is None:
        return
    detail_text, kb = rendered
    await message.answer(
        f"✅ Модель для {canonical} обновлена.\n\n{detail_text}",
        parse_mode=None,
        reply_markup=kb,
    )


@router.message(Command("setpriority"))
async def cmd_setpriority(message: Message, command: CommandObject) -> None:
    if not command.args:
        await message.answer(
            "❗ Формат: /setpriority <openrouter|groq|openai|gemini> <число >= 1>",
            parse_mode=None,
        )
        return

    parts = command.args.strip().split()
    if len(parts) != 2:
        await message.answer(
            "❗ Формат: /setpriority <openrouter|groq|openai|gemini> <число >= 1>",
            parse_mode=None,
        )
        return

    canonical = resolve_provider_name(parts[0])
    if canonical is None:
        await message.answer(
            f"❌ Неизвестный провайдер '{parts[0]}'. Доступны: openrouter, groq, openai, gemini.",
            parse_mode=None,
        )
        return

    try:
        prio = int(parts[1])
        if prio < 1:
            raise ValueError
    except ValueError:
        await message.answer("❗ Приоритет должен быть целым числом >= 1.", parse_mode=None)
        return

    await llm_client.set_provider_priority(canonical, prio)
    text, kb = _render_llm_dashboard()
    await message.answer(
        f"✅ Приоритет {canonical} установлен на #{prio}.\n\n{text}",
        parse_mode=None,
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("adm_llm:"))
async def handle_admin_llm_callback(
    callback: CallbackQuery,
    state: FSMContext | None = None,
) -> None:
    if not callback.data or not isinstance(callback.message, Message):
        await callback.answer()
        return

    parts = callback.data.split(":")
    action = parts[1] if len(parts) > 1 else "home"

    if action == "home":
        if state is not None:
            await state.clear()
        text, kb = _render_llm_dashboard()
        await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer()
        return

    if action == "health":
        await callback.answer("🩺 Проверяю провайдеры...")
        await llm_client.check_health()
        text, kb = _render_llm_dashboard()
        await _safe_edit_text(callback.message, text, reply_markup=kb)
        return

    if action == "prov" and len(parts) >= 3:
        if state is not None:
            await state.clear()
        name = parts[2]
        rendered = _render_provider_detail(name)
        if rendered is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        text, kb = rendered
        await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer()
        return

    if action == "models" and len(parts) >= 3:
        if state is not None:
            await state.clear()
        name = parts[2]
        rendered = _render_provider_models(name)
        if rendered is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        text, kb = rendered
        await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer()
        return

    if action == "pick" and len(parts) >= 4:
        name = parts[2]
        try:
            idx = int(parts[3])
        except ValueError:
            await callback.answer("Некорректный индекс модели", show_alert=True)
            return
        ok = await llm_client.set_model(name, idx)
        if not ok:
            await callback.answer("Не удалось выбрать модель", show_alert=True)
            return
        rendered = _render_provider_detail(name)
        if rendered:
            text, kb = rendered
            await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer("✅ Модель сохранена")
        return

    if action == "prio" and len(parts) >= 4:
        name, direction = parts[2], parts[3]
        moved = await llm_client.move_provider_priority(name, direction)
        rendered = _render_provider_detail(name)
        if rendered:
            text, kb = rendered
            await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer("✅ Приоритет обновлён" if moved else "Крайняя позиция в списке")
        return

    if action == "toggle" and len(parts) >= 3:
        name = parts[2]
        prov = llm_client.get_provider(name)
        if prov is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        await llm_client.set_provider_enabled(name, not prov.enabled)
        rendered = _render_provider_detail(name)
        if rendered:
            text, kb = rendered
            await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer("▶️ Включен" if prov.enabled else "⏸ Выключен")
        return

    if action == "check" and len(parts) >= 3:
        name = parts[2]
        prov = llm_client.get_provider(name)
        if prov is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        if not prov.api_key:
            await callback.answer("Сначала загрузите API-ключ", show_alert=True)
            return
        await llm_client._check_single_provider(prov)
        rendered = _render_provider_detail(name)
        if rendered:
            text, kb = rendered
            await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer(f"Статус: {prov.status.value}")
        return

    if action == "key" and len(parts) >= 3:
        name = parts[2]
        prov = llm_client.get_provider(name)
        if prov is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        if state is not None:
            await state.set_state(AdminLLMStates.waiting_for_api_key)
            await state.update_data(provider=prov.name)
        prompt_text = (
            f"🔑 Отправьте новый API-ключ для {prov.display_name} одним сообщением.\n\n"
            "🔒 В целях безопасности сообщение с ключом будет автоматически удалено из чата."
        )
        await _safe_edit_text(
            callback.message,
            prompt_text,
            reply_markup=admin_cancel_input_kb(prov.name),
        )
        await callback.answer()
        return

    if action == "custom" and len(parts) >= 3:
        name = parts[2]
        prov = llm_client.get_provider(name)
        if prov is None:
            await callback.answer("Провайдер не найден", show_alert=True)
            return
        if state is not None:
            await state.set_state(AdminLLMStates.waiting_for_custom_model)
            await state.update_data(provider=prov.name)
        example = _PROVIDER_EXAMPLES.get(prov.name, prov.active_model)
        prompt_text = f"✏️ Отправьте ID модели для {prov.display_name}.\n\nПример: {example}"
        await _safe_edit_text(
            callback.message,
            prompt_text,
            reply_markup=admin_cancel_input_kb(prov.name),
        )
        await callback.answer()
        return

    if action == "cancel" and len(parts) >= 3:
        name = parts[2]
        if state is not None:
            await state.clear()
        rendered = _render_provider_detail(name)
        if rendered:
            text, kb = rendered
            await _safe_edit_text(callback.message, text, reply_markup=kb)
        await callback.answer("Отменено")
        return

    await callback.answer()


@router.message(AdminLLMStates.waiting_for_api_key, F.text, ~F.text.startswith("/"))
async def handle_api_key_input(message: Message, state: FSMContext) -> None:
    raw_key = (message.text or "").strip()
    data = await state.get_data()
    provider_name = str(data.get("provider", ""))

    await _safe_delete_message(message)
    await state.clear()

    if not raw_key or not provider_name:
        await message.answer("❌ Пустой ключ или истекла сессия ввода.", parse_mode=None)
        return

    ok = await llm_client.reload_provider(provider_name, raw_key)
    if not ok:
        await message.answer("❌ Провайдер не найден.", parse_mode=None)
        return

    rendered = _render_provider_detail(provider_name)
    if rendered is None:
        return
    detail_text, kb = rendered
    await message.answer(
        f"✅ API-ключ для {provider_name} обновлён ({mask_api_key(raw_key)}).\n\n{detail_text}",
        parse_mode=None,
        reply_markup=kb,
    )


@router.message(AdminLLMStates.waiting_for_custom_model, F.text, ~F.text.startswith("/"))
async def handle_custom_model_input(message: Message, state: FSMContext) -> None:
    raw_model = (message.text or "").strip()
    data = await state.get_data()
    provider_name = str(data.get("provider", ""))

    await state.clear()

    if not raw_model or not provider_name:
        await message.answer("❌ Пустое имя модели.", parse_mode=None)
        return

    ok = await llm_client.set_custom_model(provider_name, raw_model)
    if not ok:
        await message.answer("❌ Не удалось установить модель.", parse_mode=None)
        return

    rendered = _render_provider_detail(provider_name)
    if rendered is None:
        return
    detail_text, kb = rendered
    await message.answer(
        f"✅ Модель для {provider_name} установлена.\n\n{detail_text}",
        parse_mode=None,
        reply_markup=kb,
    )


@router.message(Command("newpromo"))
async def admin_newpromo(message: Message, command: CommandObject | None = None) -> None:
    raw_args = command.args if (command is not None and command.args is not None) else ""
    parts = raw_args.split()
    if len(parts) not in (3, 4):
        await message.answer(
            "❗ Формат: /newpromo <КОД> <расклады> <лимит> [дней]\n"
            "Пример: /newpromo TAROT5 2 100 30\n"
            f"Допустимо: +{MIN_PROMO_CREDITS}..{MAX_PROMO_CREDITS} раскл., "
            f"лимит {MIN_PROMO_USES}..{MAX_PROMO_USES}, дней 1..{MAX_PROMO_DAYS}.",
            parse_mode=None,
        )
        return

    try:
        credits = int(parts[1])
        max_uses = int(parts[2])
        expires_days = int(parts[3]) if len(parts) == 4 else None
    except ValueError:
        await message.answer(
            "❗ <расклады>, <лимит> и [дней] должны быть целыми числами.",
            parse_mode=None,
        )
        return

    created_by = message.from_user.id if message.from_user else None
    res = await create_promo_code(
        parts[0],
        credits,
        max_uses,
        expires_days=expires_days,
        created_by=created_by,
    )
    if not res.get("ok"):
        reason = str(res.get("reason", ""))
        err_msgs = {
            "exists": f"❌ Промокод {res.get('code', '')} уже существует.",
            "invalid_code": "❌ Код должен содержать 3–32 символа (A–Z, 0–9, _, -).",
            "invalid_credits": (
                f"❌ Кол-во раскладов должно быть от {MIN_PROMO_CREDITS} до {MAX_PROMO_CREDITS}."
            ),
            "invalid_max_uses": (
                f"❌ Лимит активаций должен быть от {MIN_PROMO_USES} до {MAX_PROMO_USES}."
            ),
            "invalid_days": f"❌ Срок действия должен быть от 1 до {MAX_PROMO_DAYS} дней.",
        }
        await message.answer(
            err_msgs.get(reason, "❌ Не удалось создать промокод."),
            parse_mode=None,
        )
        return

    code = str(res["code"])
    exp_ts = res.get("expires_at")
    expiry_text = (
        datetime.fromtimestamp(int(exp_ts), tz=UTC).strftime("%d.%m.%Y UTC")
        if exp_ts is not None
        else "бессрочно"
    )
    await message.answer(
        f"✅ Промокод {code} создан!\n"
        f"• Бонус: +{credits} раскл.\n"
        f"• Лимит активаций: {max_uses}\n"
        f"• Срок: {expiry_text}\n\n"
        f"Команда для пользователя:\n/promo {code}",
        parse_mode=None,
    )


@router.message(Command("promos"))
async def admin_promos(message: Message) -> None:
    promos = await list_promo_codes(limit=20)
    if not promos:
        await message.answer(
            "🎟 Промокоды ещё не созданы.\nСоздать: /newpromo <КОД> <расклады> <лимит> [дней]",
            parse_mode=None,
        )
        return

    now_ts = int(datetime.now(UTC).timestamp())
    lines = ["🎟 Промокоды (последние 20)", ""]
    for p in promos:
        expired = p["expires_at"] is not None and now_ts >= int(p["expires_at"])
        exhausted = int(p["used_count"]) >= int(p["max_uses"])
        icon = "⏰" if expired else ("⛔" if (not p["active"] or exhausted) else "✅")
        exp_part = (
            f" · до {datetime.fromtimestamp(int(p['expires_at']), tz=UTC).strftime('%d.%m.%Y')}"
            if p["expires_at"] is not None
            else ""
        )
        lines.append(
            f"{icon} {p['code']}: +{p['credits']} раскл. · "
            f"{p['used_count']}/{p['max_uses']}{exp_part}"
        )

    await message.answer("\n".join(lines), parse_mode=None)


@router.message(Command("delpromo"))
async def admin_delpromo(message: Message, command: CommandObject | None = None) -> None:
    raw_args = command.args if (command is not None and command.args is not None) else ""
    parts = raw_args.split()
    if len(parts) != 1:
        await message.answer("❗ Формат: /delpromo <КОД>", parse_mode=None)
        return

    ok = await deactivate_promo_code(parts[0])
    if ok:
        clean_code = parts[0].strip().lstrip("#").upper()
        await message.answer(f"⛔ Промокод {clean_code} отключён.", parse_mode=None)
    else:
        await message.answer("❌ Активный промокод с таким кодом не найден.", parse_mode=None)


@router.message(Command("feedback"))
async def admin_feedback(message: Message, command: CommandObject | None = None) -> None:
    raw_arg = (
        (command.args if (command is not None and command.args is not None) else "").strip().lower()
    )
    days: int | None = None
    if raw_arg and raw_arg != "all":
        try:
            parsed_days = int(raw_arg)
        except ValueError:
            await message.answer(
                "❗ Формат: /feedback или /feedback <дней> (например `/feedback 7`, `/feedback all`).",
                parse_mode=None,
            )
            return
        if not (1 <= parsed_days <= 3650):
            await message.answer("❗ Число дней должно быть от 1 до 3650.", parse_mode=None)
            return
        days = parsed_days

    stats = await get_feedback_stats(days=days, recent_negative_limit=5)
    period = f"за {days} дн." if days is not None else "за всё время"
    total = int(stats["total"])
    if total == 0:
        await message.answer(
            f"⭐ Оценки качества раскладов ({period})\n\nПока нет оценок от пользователей.",
            parse_mode=None,
        )
        return

    csat_pct = f"{float(stats['positive_rate']) * 100:.1f}%"
    lines = [
        f"⭐ Оценки качества раскладов ({period})",
        "",
        f"• Всего оценок: {total} · 👍 {stats['likes']} / 👎 {stats['dislikes']} (CSAT: {csat_pct})",
    ]

    reason_labels = {key: t(f"btn_fb_reason_{key}", "ru") for key in FEEDBACK_REASONS}
    reasons = stats.get("reasons", {})
    if reasons:
        lines.extend(["", "Причины 👎:"])
        for key, count in sorted(reasons.items(), key=lambda item: -item[1]):
            lines.append(f"• {reason_labels.get(key, key)}: {count}")

    by_spread = stats.get("by_spread", [])
    if by_spread:
        lines.extend(["", "По форматам:"])
        for row in by_spread:
            label = spread_display_name(str(row["spread"]), "ru")
            rate_pct = f"{float(row['positive_rate']) * 100:.0f}%"
            lines.append(f"• {label}: 👍 {row['likes']} / 👎 {row['dislikes']} ({rate_pct})")

    recent_neg = stats.get("recent_negative", [])
    if recent_neg:
        lines.extend(["", "Последние 👎 (для разбора):"])
        for neg in recent_neg:
            neg_label = spread_display_name(str(neg["spread"]), "ru")
            cards_preview = str(neg.get("cards") or "").replace("\n", ", ")[:40]
            lines.append(
                f"• #{neg['reading_id']} | uid:{neg['user_id']} | {neg_label} | {cards_preview}"
                + (f" | {reason_labels.get(neg['reason'], neg['reason'])}" if neg["reason"] else "")
            )

    await message.answer("\n".join(lines), parse_mode=None)


# ---------------------------------------------------------------------------
# Site autopost approval (workflows/autopost.yml, scripts/autopost.py)
# ---------------------------------------------------------------------------


@router.callback_query(F.data.in_({"post:ok", "post:no"}))
async def site_post_decision(callback: CallbackQuery, bot: Bot) -> None:
    """Решение по черновику поста из конвейера автопостинга сайта (SEO-воронка).

    Публикуется ровно то сообщение, которое админ видит перед собой (copy_message
    сохраняет фото и подпись; клавиатура подтверждения не копируется). Защита от
    повторного нажатия — смена клавиатуры на итоговый статус (post:done).
    """
    from aiogram.types import InlineKeyboardButton

    msg = callback.message
    if not ADMIN_ID or callback.from_user.id != ADMIN_ID or not isinstance(msg, Message):
        await callback.answer()
        return
    if callback.data == "post:no":
        mark = "Отклонено"
    else:
        if not bot_config.CHANNEL_ID:
            await callback.answer("Не задан CHANNEL_ID в .env", show_alert=True)
            return
        try:
            await bot.copy_message(
                chat_id=bot_config.CHANNEL_ID,
                from_chat_id=msg.chat.id,
                message_id=msg.message_id,
            )
        except TelegramBadRequest as e:
            logging.warning("[site-post] publish failed: %s", e)
            await callback.answer(f"Не удалось опубликовать: {e}"[:190], show_alert=True)
            return
        mark = "Опубликовано в канал"
    if msg is not None:
        await msg.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text=mark, callback_data="post:done")]]
            )
        )
    await callback.answer(mark)


@router.callback_query(F.data == "post:done")
async def site_post_done(callback: CallbackQuery) -> None:
    """Клавиатура уже заменена итогом — повторные нажатия ничего не делают."""
    await callback.answer("Уже обработано")
