# bot/database.py
from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import aiosqlite

__all__ = [
    "DB_PATH",
    "init_db",
    "add_user",
    "get_user",
    "decrement_free_spreads",
    "add_referral",
    "register_referral",
    "activate_referral",
    "save_reading",
    "get_user_readings",
    "get_cached_card_of_day",
    "save_card_of_day_cache",
    "get_top_users",
    "get_recent_traces",
    "get_reading_by_trace_hash",
    "increment_free_spreads",
    "save_pending_execution",
    "get_pending_execution",
    "delete_pending_execution",
    "upsert_llm_provider",
    "get_llm_providers",
    "get_llm_provider",
    "record_payment_if_new",
    "update_payment_status",
    "get_payment_by_charge_id",
    "get_user_payments",
    "get_recent_payments",
    "save_pending_question",
    "get_pending_question",
    "get_pending_reading_context",
    "clear_pending_question",
    "get_bot_setting",
    "set_bot_setting",
    "delete_bot_setting",
    "get_user_source",
    "log_analytics_event",
    "get_referral_stats",
    "get_source_attribution_stats",
    "get_funnel_and_retention_stats",
    "get_daily_sales_series",
]

from bot.config import DB_PATH

# ---------------------------------------------------------------------------
# Schema init
# ---------------------------------------------------------------------------


async def init_db() -> None:
    if DB_PATH != ":memory:":
        parent_dir = os.path.dirname(DB_PATH)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL")

        await db.execute("""
            CREATE TABLE IF NOT EXISTS users(
                user_id      INTEGER PRIMARY KEY,
                username     TEXT,
                referrer_id  INTEGER,
                free_spreads INTEGER DEFAULT 1,
                source       TEXT,
                language     TEXT,
                created_at   INTEGER NOT NULL DEFAULT 0
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS readings(
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id        INTEGER NOT NULL,
                spread         TEXT NOT NULL,
                cards          TEXT NOT NULL,
                interpretation TEXT NOT NULL,
                paid           INTEGER NOT NULL DEFAULT 0,
                execution_id   TEXT,
                trace_hash     TEXT,
                created_at     INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS referrals(
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                referrer_id INTEGER NOT NULL,
                invited_id  INTEGER NOT NULL,
                activated   INTEGER NOT NULL DEFAULT 0
            )
        """)

        # Transient: holds serialised Trace for suspended full_reading executions.
        # Deleted after resume (success or failure).
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_executions(
                user_id     INTEGER PRIMARY KEY,
                execution_id TEXT NOT NULL,
                trace_json  TEXT NOT NULL,
                created_at  INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Cache for deterministic Card of the Day (1 LLM call per user/date/language)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS card_of_day_cache(
                user_id        INTEGER NOT NULL,
                execution_date TEXT NOT NULL,
                language       TEXT NOT NULL DEFAULT 'en',
                card_name      TEXT NOT NULL,
                card_file      TEXT,
                interpretation TEXT NOT NULL,
                execution_id   TEXT,
                trace_hash     TEXT,
                created_at     INTEGER NOT NULL DEFAULT (unixepoch()),
                PRIMARY KEY (user_id, execution_date, language)
            )
        """)

        # Persisted runtime configuration for multi-provider LLM client
        await db.execute("""
            CREATE TABLE IF NOT EXISTS llm_providers(
                name          TEXT PRIMARY KEY,
                api_key       TEXT NOT NULL DEFAULT '',
                active_model  TEXT NOT NULL DEFAULT '',
                priority      INTEGER NOT NULL DEFAULT 0,
                enabled       INTEGER NOT NULL DEFAULT 1,
                custom_models TEXT NOT NULL DEFAULT '[]',
                updated_at    INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Telegram Stars payment ledger (idempotency + support + refunds)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments(
                id                         INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_payment_charge_id TEXT NOT NULL UNIQUE,
                user_id                    INTEGER NOT NULL,
                sku                        TEXT NOT NULL DEFAULT 'full_reading',
                amount_stars               INTEGER NOT NULL,
                currency                   TEXT NOT NULL DEFAULT 'XTR',
                status                     TEXT NOT NULL DEFAULT 'pending',
                execution_id               TEXT,
                created_at                 INTEGER NOT NULL DEFAULT (unixepoch()),
                updated_at                 INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_payments_user_id ON payments(user_id, created_at DESC)"
        )

        # Transient user topic & custom question preserved while Stars invoice is open
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_questions(
                user_id     INTEGER PRIMARY KEY,
                topic       TEXT,
                question    TEXT,
                spread_type TEXT NOT NULL DEFAULT 'past_present_future',
                updated_at  INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Key-value persisted runtime settings (e.g. Stars pricing overrides)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings(
                key        TEXT PRIMARY KEY,
                value      TEXT NOT NULL,
                updated_at INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Funnel & conversion events (start, card_of_day, topic_selected, invoice_sent, payment_success)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS analytics_events(
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                event_name TEXT NOT NULL,
                source     TEXT,
                meta       TEXT,
                created_at INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_name_created "
            "ON analytics_events(event_name, created_at)"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_user_created "
            "ON analytics_events(user_id, created_at)"
        )

        # Migration: add attribution & cohort columns to pre-existing users table
        user_cursor = await db.execute("PRAGMA table_info(users)")
        user_cols = {row[1] for row in await user_cursor.fetchall()}
        if "source" not in user_cols:
            await db.execute("ALTER TABLE users ADD COLUMN source TEXT")
        if "language" not in user_cols:
            await db.execute("ALTER TABLE users ADD COLUMN language TEXT")
        if "created_at" not in user_cols:
            await db.execute("ALTER TABLE users ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
        await db.execute("""
            UPDATE users
            SET source = CASE WHEN referrer_id IS NOT NULL THEN 'referral' ELSE 'organic' END
            WHERE source IS NULL OR source = ''
        """)
        await db.execute("""
            UPDATE users
            SET created_at = COALESCE(
                (SELECT MIN(r.created_at) FROM readings r
                 WHERE r.user_id = users.user_id AND r.created_at > 0),
                0
            )
            WHERE created_at = 0
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_source_created ON users(source, created_at)"
        )

        # Migration: add spread_type to pre-existing pending_questions table
        pq_cursor = await db.execute("PRAGMA table_info(pending_questions)")
        pq_cols = {row[1] for row in await pq_cursor.fetchall()}
        if "spread_type" not in pq_cols:
            await db.execute(
                "ALTER TABLE pending_questions "
                "ADD COLUMN spread_type TEXT NOT NULL DEFAULT 'past_present_future'"
            )

        # Migration: add columns introduced in sprint_tarot_1 to pre-existing DBs
        cursor = await db.execute("PRAGMA table_info(readings)")
        col_names = {row[1] for row in await cursor.fetchall()}
        if "execution_id" not in col_names:
            await db.execute("ALTER TABLE readings ADD COLUMN execution_id TEXT")
        if "trace_hash" not in col_names:
            await db.execute("ALTER TABLE readings ADD COLUMN trace_hash TEXT")
        if "created_at" not in col_names:
            await db.execute(
                "ALTER TABLE readings ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0"
            )
            # Backfill with rowid as approximate ordering proxy
            await db.execute("UPDATE readings SET created_at = rowid WHERE created_at = 0")

        # Migration: harden referrals (activated flag + unique invited_id)
        ref_cursor = await db.execute("PRAGMA table_info(referrals)")
        ref_cols = {row[1] for row in await ref_cursor.fetchall()}
        if "activated" not in ref_cols:
            await db.execute(
                "ALTER TABLE referrals ADD COLUMN activated INTEGER NOT NULL DEFAULT 1"
            )
        await db.execute(
            "DELETE FROM referrals WHERE id NOT IN ("
            "SELECT MIN(id) FROM referrals GROUP BY invited_id)"
        )
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_referrals_invited ON referrals(invited_id)"
        )

        await db.commit()


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


async def add_user(
    user_id: int,
    username: str | None,
    referrer_id: int | None = None,
    source: str | None = None,
    language: str | None = None,
) -> bool:
    """Insert user if not exists. Returns True only if a new user was created.

    First-touch attribution (`source`, `referrer_id`, `created_at`) is immutable
    once set; returning users only refresh `username` and `language` when provided.
    """
    safe_referrer = referrer_id if referrer_id and referrer_id != user_id else None
    resolved_source = (
        source.strip()
        if isinstance(source, str) and source.strip()
        else ("referral" if safe_referrer is not None else "organic")
    )
    resolved_lang = (
        language.strip().lower() if isinstance(language, str) and language.strip() else None
    )

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT OR IGNORE INTO users(user_id, username, referrer_id, source, language, created_at)
            VALUES(?, ?, ?, ?, ?, unixepoch())
            """,
            (user_id, username, safe_referrer, resolved_source, resolved_lang),
        )
        created = (cursor.rowcount or 0) > 0
        if not created and (username is not None or resolved_lang is not None):
            await db.execute(
                """
                UPDATE users
                SET username = COALESCE(?, username),
                    language = COALESCE(?, language)
                WHERE user_id = ?
                """,
                (username, resolved_lang, user_id),
            )
        await db.commit()
        return created


async def get_user(user_id: int) -> tuple[int, str | None, int | None, int] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT user_id, username, referrer_id, free_spreads FROM users WHERE user_id=?",
            (user_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return (
            int(row[0]),
            str(row[1]) if row[1] is not None else None,
            int(row[2]) if row[2] is not None else None,
            int(row[3]),
        )


async def decrement_free_spreads(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET free_spreads = free_spreads - 1 WHERE user_id=? AND free_spreads > 0",
            (user_id,),
        )
        await db.commit()


# ---------------------------------------------------------------------------
# Referrals
# ---------------------------------------------------------------------------


async def register_referral(referrer_id: int, invited_id: int) -> bool:
    """Record a pending referral (activated=0). Reward is granted on first card draw."""
    if referrer_id <= 0 or invited_id <= 0 or referrer_id == invited_id:
        return False

    async with aiosqlite.connect(DB_PATH) as db:
        exists_cur = await db.execute(
            "SELECT 1 FROM users WHERE user_id = ?",
            (referrer_id,),
        )
        if await exists_cur.fetchone() is None:
            return False

        cursor = await db.execute(
            "INSERT OR IGNORE INTO referrals(referrer_id, invited_id, activated) VALUES(?,?,0)",
            (referrer_id, invited_id),
        )
        inserted = (cursor.rowcount or 0) > 0
        await db.commit()
        return inserted


async def activate_referral(invited_id: int) -> int | None:
    """Activate a pending referral once the invited user draws their first card.

    Grants +1 free spread to referrer exactly once and returns referrer_id, or None.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, referrer_id FROM referrals WHERE invited_id = ? AND activated = 0 LIMIT 1",
            (invited_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None

        ref_row_id = int(row[0])
        referrer_id = int(row[1])
        if referrer_id == invited_id:
            return None

        upd = await db.execute(
            "UPDATE referrals SET activated = 1 WHERE id = ? AND activated = 0",
            (ref_row_id,),
        )
        if (upd.rowcount or 0) <= 0:
            await db.commit()
            return None

        await db.execute(
            "UPDATE users SET free_spreads = free_spreads + 1 WHERE user_id = ?",
            (referrer_id,),
        )
        await db.commit()
        return referrer_id


async def add_referral(referrer_id: int, invited_id: int) -> bool:
    """Immediate referral insert + reward (legacy/direct API), hardened against abuse."""
    if referrer_id <= 0 or invited_id <= 0 or referrer_id == invited_id:
        return False

    async with aiosqlite.connect(DB_PATH) as db:
        exists_cur = await db.execute(
            "SELECT 1 FROM users WHERE user_id = ?",
            (referrer_id,),
        )
        if await exists_cur.fetchone() is None:
            return False

        cursor = await db.execute(
            "INSERT OR IGNORE INTO referrals(referrer_id, invited_id, activated) VALUES(?,?,1)",
            (referrer_id, invited_id),
        )
        if (cursor.rowcount or 0) <= 0:
            await db.commit()
            return False

        await db.execute(
            "UPDATE users SET free_spreads = free_spreads + 1 WHERE user_id = ?",
            (referrer_id,),
        )
        await db.commit()
        return True


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------


async def save_reading(
    user_id: int,
    spread: str,
    cards: str,
    interpretation: str,
    paid: int,
    execution_id: str | None = None,
    trace_hash: str | None = None,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO readings"
            "(user_id, spread, cards, interpretation, paid, execution_id, trace_hash)"
            " VALUES(?,?,?,?,?,?,?)",
            (user_id, spread, cards, interpretation, paid, execution_id, trace_hash),
        )
        await db.commit()


async def get_user_readings(user_id: int, limit: int = 10) -> list[tuple[object, ...]]:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, spread, cards, interpretation, paid, execution_id, trace_hash,"
            " created_at FROM readings"
            " WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )
        rows = await cursor.fetchall()
        return [tuple(row) for row in rows]


async def get_cached_card_of_day(
    user_id: int,
    execution_date: str,
    language: str = "en",
) -> tuple[str, str, str | None, str | None] | None:
    """Return cached (card_name, interpretation, card_file, trace_hash) or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT card_name, interpretation, card_file, trace_hash"
            " FROM card_of_day_cache"
            " WHERE user_id = ? AND execution_date = ? AND language = ?"
            " LIMIT 1",
            (user_id, execution_date, language),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        card_file = str(row[2]) if row[2] else None
        trace_hash = str(row[3]) if row[3] else None
        return (str(row[0]), str(row[1]), card_file, trace_hash)


async def save_card_of_day_cache(
    user_id: int,
    execution_date: str,
    language: str,
    card_name: str,
    interpretation: str,
    card_file: str | None = None,
    execution_id: str | None = None,
    trace_hash: str | None = None,
) -> None:
    """Persist Card of the Day result so repeated draws on the same day reuse LLM output."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO card_of_day_cache(
                user_id, execution_date, language, card_name, card_file,
                interpretation, execution_id, trace_hash
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, execution_date, language) DO UPDATE SET
                card_name = excluded.card_name,
                card_file = excluded.card_file,
                interpretation = excluded.interpretation,
                execution_id = excluded.execution_id,
                trace_hash = excluded.trace_hash,
                created_at = unixepoch()
            """,
            (
                user_id,
                execution_date,
                language,
                card_name,
                card_file,
                interpretation,
                execution_id,
                trace_hash,
            ),
        )
        await db.commit()


# ---------------------------------------------------------------------------
# Pending executions (suspend / resume bridge)
# ---------------------------------------------------------------------------


async def save_pending_execution(
    user_id: int,
    execution_id: str,
    trace_json: str,
) -> None:
    """Upsert — one pending execution per user at a time."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO pending_executions(user_id, execution_id, trace_json)"
            " VALUES(?,?,?)"
            " ON CONFLICT(user_id) DO UPDATE SET"
            "   execution_id=excluded.execution_id,"
            "   trace_json=excluded.trace_json,"
            "   created_at=unixepoch()",
            (user_id, execution_id, trace_json),
        )
        await db.commit()


async def increment_free_spreads(user_id: int, amount: int = 1) -> None:
    """Add free spreads to user balance (share reward, admin gift, etc.)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET free_spreads = free_spreads + ? WHERE user_id = ?",
            (amount, user_id),
        )
        await db.commit()


async def get_pending_execution(
    user_id: int,
) -> tuple[str, str] | None:
    """Return (execution_id, trace_json) or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT execution_id, trace_json FROM pending_executions WHERE user_id=?",
            (user_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return str(row[0]), str(row[1])


async def delete_pending_execution(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM pending_executions WHERE user_id=?", (user_id,))
        await db.commit()


async def get_top_users(limit: int = 10) -> list[tuple[int, str | None, int, int]]:
    """Return top users by reading count: (user_id, username, total_readings, paid_readings)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT u.user_id, u.username,
                   COUNT(r.id) as total,
                   SUM(CASE WHEN r.paid=1 THEN 1 ELSE 0 END) as paid
            FROM users u
            LEFT JOIN readings r ON u.user_id = r.user_id
            GROUP BY u.user_id
            ORDER BY total DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        return [
            (int(row[0]), str(row[1]) if row[1] else None, int(row[2] or 0), int(row[3] or 0))
            for row in rows
        ]


async def get_recent_traces(limit: int = 20) -> list[tuple[int, str, str, str | None]]:
    """Return recent readings with trace info: (user_id, spread, created_at, trace_hash)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT user_id, spread,
                   datetime(created_at, 'unixepoch') as ts,
                   trace_hash
            FROM readings
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        return [
            (int(row[0]), str(row[1]), str(row[2]), str(row[3]) if row[3] else None) for row in rows
        ]


async def get_reading_by_trace_hash(trace_hash: str) -> tuple[int, str, str, str] | None:
    """Lookup a reading by trace_hash prefix (min 8 chars) for user verification.

    Returns (user_id, spread, created_at, trace_hash) or None.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT user_id, spread,
                   datetime(created_at, 'unixepoch') as ts,
                   trace_hash
            FROM readings
            WHERE trace_hash LIKE ? || '%'
            LIMIT 1
            """,
            (trace_hash,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return (int(row[0]), str(row[1]), str(row[2]), str(row[3]))


# ---------------------------------------------------------------------------
# LLM Providers (persisted keys, models, priorities, enabled flags)
# ---------------------------------------------------------------------------


def _row_to_provider_dict(row: aiosqlite.Row | tuple[Any, ...]) -> dict[str, Any]:
    raw_custom = str(row[5]) if row[5] else "[]"
    try:
        parsed_custom = json.loads(raw_custom)
        custom_list = [str(m) for m in parsed_custom] if isinstance(parsed_custom, list) else []
    except Exception:
        custom_list = []
    return {
        "name": str(row[0]),
        "api_key": str(row[1] or ""),
        "active_model": str(row[2] or ""),
        "priority": int(row[3]) if row[3] is not None else 0,
        "enabled": bool(int(row[4])) if row[4] is not None else True,
        "custom_models": custom_list,
        "updated_at": int(row[6]) if len(row) > 6 and row[6] is not None else 0,
    }


async def get_llm_providers() -> list[dict[str, Any]]:
    """Return all persisted LLM provider configurations ordered by priority."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT name, api_key, active_model, priority, enabled, custom_models, updated_at"
            " FROM llm_providers ORDER BY priority ASC, name ASC"
        )
        rows = await cursor.fetchall()
        return [_row_to_provider_dict(row) for row in rows]


async def get_llm_provider(name: str) -> dict[str, Any] | None:
    """Return persisted configuration for a single provider, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT name, api_key, active_model, priority, enabled, custom_models, updated_at"
            " FROM llm_providers WHERE name = ?",
            (name,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return _row_to_provider_dict(row)


async def upsert_llm_provider(
    name: str,
    *,
    api_key: str | None = None,
    active_model: str | None = None,
    priority: int | None = None,
    enabled: bool | None = None,
    custom_models: list[str] | None = None,
) -> None:
    """Insert or update persisted LLM provider settings (partial updates supported)."""
    existing = await get_llm_provider(name)
    final_key = api_key if api_key is not None else str(existing["api_key"] if existing else "")
    final_model = (
        active_model
        if active_model is not None
        else str(existing["active_model"] if existing else "")
    )
    final_priority = (
        priority if priority is not None else int(existing["priority"] if existing else 0)
    )
    final_enabled = (
        int(enabled)
        if enabled is not None
        else int(bool(existing["enabled"]) if existing else True)
    )
    if custom_models is not None:
        final_custom = json.dumps(custom_models)
    elif existing is not None:
        final_custom = json.dumps(existing["custom_models"])
    else:
        final_custom = "[]"

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO llm_providers(name, api_key, active_model, priority, enabled, custom_models, updated_at)
            VALUES(?, ?, ?, ?, ?, ?, unixepoch())
            ON CONFLICT(name) DO UPDATE SET
                api_key = excluded.api_key,
                active_model = excluded.active_model,
                priority = excluded.priority,
                enabled = excluded.enabled,
                custom_models = excluded.custom_models,
                updated_at = unixepoch()
            """,
            (name, final_key, final_model, final_priority, final_enabled, final_custom),
        )
        await db.commit()


# ---------------------------------------------------------------------------
# Payments Ledger (Telegram Stars idempotency, support & refunds)
# ---------------------------------------------------------------------------


def _row_to_payment_dict(row: aiosqlite.Row | tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": int(row[0]),
        "telegram_payment_charge_id": str(row[1]),
        "user_id": int(row[2]),
        "sku": str(row[3] or "full_reading"),
        "amount_stars": int(row[4]),
        "currency": str(row[5] or "XTR"),
        "status": str(row[6] or "pending"),
        "execution_id": str(row[7]) if row[7] else None,
        "created_at": int(row[8]) if row[8] is not None else 0,
        "updated_at": int(row[9]) if row[9] is not None else 0,
    }


async def record_payment_if_new(
    telegram_payment_charge_id: str,
    user_id: int,
    amount_stars: int,
    sku: str = "full_reading",
    currency: str = "XTR",
    execution_id: str | None = None,
    status: str = "pending",
) -> bool:
    """Insert a Stars payment row once. Returns False if charge_id is empty or duplicate."""
    charge_id = telegram_payment_charge_id.strip()
    if not charge_id:
        return False

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT OR IGNORE INTO payments(
                telegram_payment_charge_id,
                user_id,
                sku,
                amount_stars,
                currency,
                status,
                execution_id
            )
            VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (charge_id, user_id, sku, amount_stars, currency, status, execution_id),
        )
        inserted = (cursor.rowcount or 0) > 0
        await db.commit()
        return inserted


async def update_payment_status(
    telegram_payment_charge_id: str,
    status: str,
    execution_id: str | None = None,
) -> bool:
    """Update payment status (e.g. completed, compensated, failed, refunded)."""
    charge_id = telegram_payment_charge_id.strip()
    if not charge_id:
        return False

    async with aiosqlite.connect(DB_PATH) as db:
        if execution_id is not None:
            cursor = await db.execute(
                "UPDATE payments"
                " SET status = ?, execution_id = ?, updated_at = unixepoch()"
                " WHERE telegram_payment_charge_id = ?",
                (status, execution_id, charge_id),
            )
        else:
            cursor = await db.execute(
                "UPDATE payments"
                " SET status = ?, updated_at = unixepoch()"
                " WHERE telegram_payment_charge_id = ?",
                (status, charge_id),
            )
        updated = (cursor.rowcount or 0) > 0
        await db.commit()
        return updated


async def get_payment_by_charge_id(telegram_payment_charge_id: str) -> dict[str, Any] | None:
    """Lookup a single payment record by Telegram payment charge ID."""
    charge_id = telegram_payment_charge_id.strip()
    if not charge_id:
        return None

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, telegram_payment_charge_id, user_id, sku, amount_stars,"
            " currency, status, execution_id, created_at, updated_at"
            " FROM payments WHERE telegram_payment_charge_id = ? LIMIT 1",
            (charge_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return _row_to_payment_dict(row)


async def get_user_payments(user_id: int, limit: int = 5) -> list[dict[str, Any]]:
    """Return recent Stars payments belonging to a user (newest first)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, telegram_payment_charge_id, user_id, sku, amount_stars,"
            " currency, status, execution_id, created_at, updated_at"
            " FROM payments WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )
        rows = await cursor.fetchall()
        return [_row_to_payment_dict(row) for row in rows]


async def get_recent_payments(limit: int = 20) -> list[dict[str, Any]]:
    """Return most recent Stars payments across all users (newest first)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT id, telegram_payment_charge_id, user_id, sku, amount_stars,"
            " currency, status, execution_id, created_at, updated_at"
            " FROM payments ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [_row_to_payment_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Pending Questions (preserve topic/question across Stars payment)
# ---------------------------------------------------------------------------


async def save_pending_question(
    user_id: int,
    topic: str | None,
    question: str | None,
    spread_type: str = "past_present_future",
) -> None:
    """Persist user's chosen spread_type, topic, and/or custom question for an active invoice."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pending_questions(user_id, topic, question, spread_type, updated_at)
            VALUES(?, ?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                topic = excluded.topic,
                question = excluded.question,
                spread_type = excluded.spread_type,
                updated_at = unixepoch()
            """,
            (user_id, topic, question, spread_type),
        )
        await db.commit()


async def get_pending_question(user_id: int) -> tuple[str | None, str | None] | None:
    """Return stored (topic, question) for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT topic, question FROM pending_questions WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        topic = str(row[0]) if row[0] else None
        question = str(row[1]) if row[1] else None
        return topic, question


async def get_pending_reading_context(
    user_id: int,
) -> tuple[str | None, str | None, str] | None:
    """Return stored (topic, question, spread_type) for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT topic, question, spread_type FROM pending_questions WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        topic = str(row[0]) if row[0] else None
        question = str(row[1]) if row[1] else None
        spread_type = str(row[2]) if len(row) > 2 and row[2] else "past_present_future"
        return topic, question, spread_type


async def clear_pending_question(user_id: int) -> None:
    """Delete pending topic/question record for user_id."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM pending_questions WHERE user_id = ?", (user_id,))
        await db.commit()


# ---------------------------------------------------------------------------
# Bot Settings (generic key-value runtime overrides)
# ---------------------------------------------------------------------------


async def get_bot_setting(key: str) -> str | None:
    """Return persisted setting string by key, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("SELECT value FROM bot_settings WHERE key = ? LIMIT 1", (key,))
        row = await cursor.fetchone()
        return str(row[0]) if row is not None and row[0] is not None else None


async def set_bot_setting(key: str, value: str) -> None:
    """Upsert a persisted setting value."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO bot_settings(key, value, updated_at)
            VALUES(?, ?, unixepoch())
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = unixepoch()
            """,
            (key, value),
        )
        await db.commit()


async def delete_bot_setting(key: str) -> None:
    """Delete a persisted setting by key."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM bot_settings WHERE key = ?", (key,))
        await db.commit()


# ---------------------------------------------------------------------------
# Traffic Attribution, Funnel Events & Retention Analytics
# ---------------------------------------------------------------------------


async def get_user_source(user_id: int) -> str | None:
    """Return first-touch attribution source for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT source FROM users WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cursor.fetchone()
        return str(row[0]) if row is not None and row[0] else None


async def log_analytics_event(
    user_id: int,
    event_name: str,
    *,
    source: str | None = None,
    meta: str | None = None,
    created_at: int | None = None,
) -> None:
    """Record a funnel event in analytics_events, resolving source from users if omitted."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO analytics_events(user_id, event_name, source, meta, created_at)
            VALUES(
                ?,
                ?,
                COALESCE(?, (SELECT source FROM users WHERE user_id = ? LIMIT 1)),
                ?,
                COALESCE(?, unixepoch())
            )
            """,
            (user_id, event_name, source, user_id, meta, created_at),
        )
        await db.commit()


async def get_referral_stats(referrer_id: int) -> tuple[int, int]:
    """Return (invited_count, activated_count) for a given referrer."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            SELECT COUNT(*), COALESCE(SUM(CASE WHEN activated = 1 THEN 1 ELSE 0 END), 0)
            FROM referrals
            WHERE referrer_id = ?
            """,
            (referrer_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return 0, 0
        return int(row[0] or 0), int(row[1] or 0)


async def get_source_attribution_stats(
    days: int | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Aggregate users, draws, invoices, payers, and Stars revenue by first-touch source."""
    cutoff = int(time.time()) - days * 86400 if (days is not None and days > 0) else None
    user_filter = "WHERE u.created_at >= ?" if cutoff is not None else ""
    params: list[Any] = ([cutoff] if cutoff is not None else []) + [max(1, limit)]

    query = f"""
        SELECT
            COALESCE(
                NULLIF(u.source, ''),
                CASE WHEN u.referrer_id IS NOT NULL THEN 'referral' ELSE 'organic' END
            ) AS src,
            COUNT(*) AS users_cnt,
            SUM(CASE WHEN COALESCE(r.draws, 0) > 0 THEN 1 ELSE 0 END) AS activated_cnt,
            SUM(CASE WHEN inv.user_id IS NOT NULL THEN 1 ELSE 0 END) AS invoice_cnt,
            SUM(
                CASE WHEN COALESCE(p.tx_count, 0) > 0 OR COALESCE(r.has_paid_reading, 0) = 1
                THEN 1 ELSE 0 END
            ) AS paying_cnt,
            COALESCE(SUM(COALESCE(p.stars_sum, 0)), 0) AS stars_sum
        FROM users u
        LEFT JOIN (
            SELECT
                user_id,
                COUNT(*) AS draws,
                MAX(CASE WHEN paid = 1 THEN 1 ELSE 0 END) AS has_paid_reading
            FROM readings
            GROUP BY user_id
        ) r ON r.user_id = u.user_id
        LEFT JOIN (
            SELECT DISTINCT user_id
            FROM analytics_events
            WHERE event_name = 'invoice_sent'
        ) inv ON inv.user_id = u.user_id
        LEFT JOIN (
            SELECT
                user_id,
                COUNT(*) AS tx_count,
                COALESCE(SUM(amount_stars), 0) AS stars_sum
            FROM payments
            WHERE status IN ('completed', 'compensated', 'processing')
            GROUP BY user_id
        ) p ON p.user_id = u.user_id
        {user_filter}
        GROUP BY src
        ORDER BY users_cnt DESC, stars_sum DESC, src ASC
        LIMIT ?
    """

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(query, params)
        rows = await cursor.fetchall()

    return [
        {
            "source": str(row[0]),
            "users": int(row[1] or 0),
            "activated_users": int(row[2] or 0),
            "invoice_users": int(row[3] or 0),
            "paying_users": int(row[4] or 0),
            "stars": int(row[5] or 0),
        }
        for row in rows
    ]


async def get_funnel_and_retention_stats(days: int | None = 30) -> dict[str, Any]:
    """Compute product funnel, real D1/D7 calendar retention, and referral totals."""
    now_ts = int(time.time())
    cutoff = now_ts - days * 86400 if (days is not None and days > 0) else None
    p1: tuple[Any, ...] = (cutoff,) if cutoff is not None else ()
    p2: tuple[Any, ...] = (cutoff, cutoff) if cutoff is not None else ()
    p3: tuple[Any, ...] = (cutoff, cutoff, cutoff) if cutoff is not None else ()

    u_cond = "WHERE created_at >= ?" if cutoff is not None else ""
    t_and = "AND created_at >= ?" if cutoff is not None else ""
    u_ret_and = "AND u.created_at >= ?" if cutoff is not None else ""

    d1_max = now_ts - 86400
    d7_max = now_ts - 7 * 86400

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(f"SELECT COUNT(*) FROM users {u_cond}", p1)
        users_total = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"SELECT COUNT(DISTINCT user_id) FROM analytics_events WHERE event_name = 'start' {t_and}",
            p1,
        )
        starts = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"""
            SELECT COUNT(DISTINCT user_id) FROM (
                SELECT user_id FROM analytics_events WHERE event_name = 'card_of_day' {t_and}
                UNION
                SELECT user_id FROM readings WHERE spread = 'card_of_the_day' {t_and}
            )
            """,
            p2,
        )
        card_draws = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"SELECT COUNT(DISTINCT user_id) FROM analytics_events "
            f"WHERE event_name = 'topic_selected' {t_and}",
            p1,
        )
        topic_selected = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"SELECT COUNT(DISTINCT user_id) FROM analytics_events "
            f"WHERE event_name = 'invoice_sent' {t_and}",
            p1,
        )
        invoices = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"""
            SELECT COUNT(DISTINCT user_id) FROM (
                SELECT user_id FROM analytics_events WHERE event_name = 'payment_success' {t_and}
                UNION
                SELECT user_id FROM payments
                WHERE status IN ('completed', 'compensated', 'processing') {t_and}
                UNION
                SELECT user_id FROM readings WHERE paid = 1 {t_and}
            )
            """,
            p3,
        )
        paid_users = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"SELECT COALESCE(SUM(amount_stars), 0) FROM payments "
            f"WHERE status IN ('completed', 'compensated', 'processing') {t_and}",
            p1,
        )
        stars_total = int(((await cur.fetchone()) or (0,))[0] or 0)

        d1_params: tuple[Any, ...] = (d1_max, cutoff) if cutoff is not None else (d1_max,)
        cur = await db.execute(
            f"SELECT COUNT(*) FROM users u WHERE u.created_at > 0 AND u.created_at <= ? {u_ret_and}",
            d1_params,
        )
        d1_cohort = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"""
            SELECT COUNT(DISTINCT u.user_id)
            FROM users u
            JOIN readings r ON r.user_id = u.user_id
            WHERE u.created_at > 0
              AND u.created_at <= ?
              {u_ret_and}
              AND r.created_at > 0
              AND date(r.created_at, 'unixepoch') = date(u.created_at, 'unixepoch', '+1 day')
            """,
            d1_params,
        )
        d1_retained = int(((await cur.fetchone()) or (0,))[0] or 0)

        d7_params: tuple[Any, ...] = (d7_max, cutoff) if cutoff is not None else (d7_max,)
        cur = await db.execute(
            f"SELECT COUNT(*) FROM users u WHERE u.created_at > 0 AND u.created_at <= ? {u_ret_and}",
            d7_params,
        )
        d7_cohort = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"""
            SELECT COUNT(DISTINCT u.user_id)
            FROM users u
            JOIN readings r ON r.user_id = u.user_id
            WHERE u.created_at > 0
              AND u.created_at <= ?
              {u_ret_and}
              AND r.created_at > 0
              AND date(r.created_at, 'unixepoch') BETWEEN
                  date(u.created_at, 'unixepoch', '+7 days') AND
                  date(u.created_at, 'unixepoch', '+13 days')
            """,
            d7_params,
        )
        d7_retained = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            """
            SELECT COUNT(*), COALESCE(SUM(CASE WHEN activated = 1 THEN 1 ELSE 0 END), 0)
            FROM referrals
            """
        )
        ref_row = await cur.fetchone()
        referrals_total = int(ref_row[0] or 0) if ref_row else 0
        referrals_activated = int(ref_row[1] or 0) if ref_row else 0

    return {
        "days": days,
        "users_total": users_total,
        "starts": starts,
        "card_draws": card_draws,
        "topic_selected": topic_selected,
        "invoices": invoices,
        "paid_users": paid_users,
        "stars_total": stars_total,
        "d1_cohort": d1_cohort,
        "d1_retained": d1_retained,
        "d7_cohort": d7_cohort,
        "d7_retained": d7_retained,
        "referrals_total": referrals_total,
        "referrals_activated": referrals_activated,
    }


async def get_daily_sales_series(days: int = 7) -> list[tuple[str, int]]:
    """Return chronological list of `(MM-DD, paid_count)` for the last `days` UTC dates."""
    safe_days = max(1, days)
    today = datetime.now(UTC).date()
    date_list = [today - timedelta(days=i) for i in range(safe_days - 1, -1, -1)]
    start_ts = int(datetime.combine(date_list[0], datetime.min.time(), tzinfo=UTC).timestamp())

    counts: dict[str, int] = {}
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cur = await db.execute(
                """
                SELECT date(created_at, 'unixepoch') AS day, COUNT(*) AS cnt
                FROM payments
                WHERE status IN ('completed', 'compensated', 'processing')
                  AND created_at >= ?
                GROUP BY day
                """,
                (start_ts,),
            )
            for day_str, cnt in await cur.fetchall():
                if day_str:
                    counts[str(day_str)] = int(cnt or 0)
        except Exception:
            counts = {}

        if not counts:
            try:
                cur = await db.execute(
                    """
                    SELECT date(created_at, 'unixepoch') AS day, COUNT(*) AS cnt
                    FROM readings
                    WHERE paid = 1 AND created_at >= ?
                    GROUP BY day
                    """,
                    (start_ts,),
                )
                for day_str, cnt in await cur.fetchall():
                    if day_str:
                        counts[str(day_str)] = int(cnt or 0)
            except Exception:
                counts = {}

    return [(d.strftime("%m-%d"), counts.get(d.strftime("%Y-%m-%d"), 0)) for d in date_list]
