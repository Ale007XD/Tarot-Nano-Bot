# bot/database.py
from __future__ import annotations

import json
import os
import time
from datetime import UTC, date, datetime, timedelta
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
    "migrate_plaintext_provider_keys",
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
    "get_user_ref_source",
    "get_user_source",
    "log_analytics_event",
    "get_referral_stats",
    "get_source_attribution_stats",
    "get_funnel_and_retention_stats",
    "get_growth_and_monetization_stats",
    "get_daily_sales_series",
    "record_daily_draw_streak",
    "get_user_streak",
    "get_user_reminder",
    "upsert_user_reminder",
    "get_enabled_reminders",
    "has_drawn_card_on_dates",
    "mark_reminder_sent",
    "get_retention_stats",
    "create_promo_code",
    "redeem_promo_code",
    "list_promo_codes",
    "deactivate_promo_code",
    "get_reading_by_id",
    "get_latest_reading_id",
    "save_pending_followup",
    "get_pending_followup",
    "clear_pending_followup",
    "upsert_reading_feedback",
    "get_user_feedback_for_reading",
    "set_feedback_reason",
    "FEEDBACK_REASONS",
    "get_feedback_stats",
    "get_broadcast_recipients",
    "set_user_language",
    "get_user_language",
    "load_user_languages_from_db",
    "get_latest_cached_card_of_day",
    "get_cached_arcana_2027",
    "save_arcana_2027_cache",
    "save_pending_arcana_2027",
    "get_pending_arcana_2027",
    "clear_pending_arcana_2027",
    "get_cached_pick_card",
    "save_pick_card_cache",
    "get_public_reading_by_hash_prefix",
    "get_user_free_followups",
    "increment_free_followups",
    "consume_free_followup",
    "create_pair_reading",
    "get_pair_reading",
    "complete_pair_reading",
    "mark_pair_deep_unlocked",
    "create_gift_card",
    "get_gift_card",
    "claim_gift_card",
    "save_pending_gift",
    "get_pending_gift",
    "clear_pending_gift",
    "save_card_checkin",
    "get_card_checkin",
    "mark_evening_checkin_sent",
    "mark_reengage_sent",
    "get_user_last_reading_ts",
    "get_recent_daily_cards",
    "get_cached_weekly_summary",
    "save_weekly_summary_cache",
]

from bot import config as bot_config
from bot.config import DB_PATH
from bot.i18n import load_user_lang_cache, normalize_lang_code, set_cached_user_lang
from bot.services.attribution import sanitize_ref_source
from bot.services.promos import (
    MAX_PROMO_CREDITS,
    MAX_PROMO_DAYS,
    MAX_PROMO_USES,
    MIN_PROMO_CREDITS,
    MIN_PROMO_USES,
    normalize_promo_code,
)
from bot.services.retention import (
    DEFAULT_REMINDER_HOUR,
    DEFAULT_REMINDER_MINUTE,
    clamp_tz_offset,
    compute_streak_transition,
    default_tz_for_lang,
)
from bot.services.secrets import decrypt_secret, encrypt_secret, is_encrypted_secret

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
                user_id         INTEGER PRIMARY KEY,
                username        TEXT,
                referrer_id     INTEGER,
                free_spreads    INTEGER DEFAULT 1,
                source          TEXT,
                language        TEXT,
                created_at      INTEGER NOT NULL DEFAULT 0,
                ref_source      TEXT DEFAULT NULL,
                language_manual INTEGER NOT NULL DEFAULT 0,
                free_followups  INTEGER NOT NULL DEFAULT 0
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

        await db.execute("""
            CREATE TABLE IF NOT EXISTS terms_acceptance(
                user_id     INTEGER PRIMARY KEY,
                version     INTEGER NOT NULL,
                accepted_at INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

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
        if "ref_source" not in user_cols:
            await db.execute("ALTER TABLE users ADD COLUMN ref_source TEXT DEFAULT NULL")
        if "language_manual" not in user_cols:
            await db.execute(
                "ALTER TABLE users ADD COLUMN language_manual INTEGER NOT NULL DEFAULT 0"
            )
        if "free_followups" not in user_cols:
            await db.execute(
                "ALTER TABLE users ADD COLUMN free_followups INTEGER NOT NULL DEFAULT 0"
            )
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
        await db.execute("CREATE INDEX IF NOT EXISTS idx_users_ref_source ON users(ref_source)")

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

        # Daily Card of the Day streak state & milestone rewards
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_streaks(
                user_id            INTEGER PRIMARY KEY,
                current_streak     INTEGER NOT NULL DEFAULT 0,
                longest_streak     INTEGER NOT NULL DEFAULT 0,
                last_draw_date     TEXT,
                total_draw_days    INTEGER NOT NULL DEFAULT 0,
                last_reward_streak INTEGER NOT NULL DEFAULT 0,
                updated_at         INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Opt-in daily Card of the Day reminder settings
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_reminders(
                user_id            INTEGER PRIMARY KEY,
                enabled            INTEGER NOT NULL DEFAULT 0,
                hour_local         INTEGER NOT NULL DEFAULT 9,
                minute_local       INTEGER NOT NULL DEFAULT 0,
                tz_offset_min      INTEGER NOT NULL DEFAULT 180,
                language           TEXT NOT NULL DEFAULT 'en',
                last_sent_date     TEXT,
                last_checkin_date  TEXT,
                last_reengage_ts   INTEGER NOT NULL DEFAULT 0,
                updated_at         INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)
        rem_cursor = await db.execute("PRAGMA table_info(user_reminders)")
        rem_cols = {row[1] for row in await rem_cursor.fetchall()}
        if "last_checkin_date" not in rem_cols:
            await db.execute("ALTER TABLE user_reminders ADD COLUMN last_checkin_date TEXT")
        if "last_reengage_ts" not in rem_cols:
            await db.execute(
                "ALTER TABLE user_reminders ADD COLUMN last_reengage_ts INTEGER NOT NULL DEFAULT 0"
            )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_enabled ON user_reminders(enabled)"
        )

        # Marketing & referral promo codes and per-user redemption ledger
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_codes(
                code       TEXT PRIMARY KEY,
                credits    INTEGER NOT NULL,
                max_uses   INTEGER NOT NULL,
                used_count INTEGER NOT NULL DEFAULT 0,
                expires_at INTEGER,
                active     INTEGER NOT NULL DEFAULT 1,
                created_by INTEGER,
                note       TEXT,
                created_at INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_redemptions(
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                code        TEXT NOT NULL,
                user_id     INTEGER NOT NULL,
                credits     INTEGER NOT NULL,
                redeemed_at INTEGER NOT NULL DEFAULT (unixepoch()),
                UNIQUE(code, user_id)
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_promo_redemptions_user "
            "ON promo_redemptions(user_id, redeemed_at DESC)"
        )

        # User quality feedback (👍 / 👎) per reading
        await db.execute("""
            CREATE TABLE IF NOT EXISTS reading_feedback(
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                reading_id INTEGER NOT NULL,
                user_id    INTEGER NOT NULL,
                spread     TEXT NOT NULL,
                rating     INTEGER NOT NULL CHECK (rating IN (-1, 1)),
                created_at INTEGER NOT NULL DEFAULT (unixepoch()),
                updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
                UNIQUE(reading_id, user_id)
            )
        """)
        # Migration: optional reason for a thumbs-down vote
        fb_cursor = await db.execute("PRAGMA table_info(reading_feedback)")
        if "reason" not in {row[1] for row in await fb_cursor.fetchall()}:
            await db.execute("ALTER TABLE reading_feedback ADD COLUMN reason TEXT")
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_reading_feedback_created "
            "ON reading_feedback(created_at DESC)"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_reading_feedback_spread "
            "ON reading_feedback(spread, rating)"
        )

        # Transient follow-up clarifier context preserved while Stars invoice is open
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_followups(
                user_id    INTEGER PRIMARY KEY,
                reading_id INTEGER NOT NULL,
                question   TEXT,
                updated_at INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Seasonal 'My 2027 Arcana' deterministic teaser cache & pre-invoice DOB state
        await db.execute("""
            CREATE TABLE IF NOT EXISTS arcana_2027_cache(
                user_id      INTEGER NOT NULL,
                dob_mmdd     TEXT NOT NULL,
                language     TEXT NOT NULL DEFAULT 'en',
                arcana_index INTEGER NOT NULL,
                card_name    TEXT NOT NULL,
                card_file    TEXT NOT NULL,
                seal_code    TEXT NOT NULL,
                teaser       TEXT NOT NULL,
                created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
                PRIMARY KEY (user_id, dob_mmdd, language)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_arcana_2027(
                user_id      INTEGER PRIMARY KEY,
                dob_mmdd     TEXT NOT NULL,
                arcana_index INTEGER NOT NULL,
                updated_at   INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Channel interactive Pick-a-Card (pick_1..3) cache
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pick_card_cache(
                campaign       TEXT NOT NULL,
                slot           INTEGER NOT NULL,
                execution_date TEXT NOT NULL,
                language       TEXT NOT NULL DEFAULT 'en',
                card_name      TEXT NOT NULL,
                card_file      TEXT NOT NULL,
                seal_code      TEXT NOT NULL,
                interpretation TEXT NOT NULL,
                created_at     INTEGER NOT NULL DEFAULT (unixepoch()),
                PRIMARY KEY (campaign, slot, execution_date, language)
            )
        """)

        # Sprint 15: Dual-player Pair Reading ('Mirror of Bond')
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pair_readings(
                token        TEXT PRIMARY KEY,
                creator_id   INTEGER NOT NULL,
                creator_name TEXT NOT NULL,
                partner_id   INTEGER,
                partner_name TEXT,
                mode         TEXT NOT NULL DEFAULT 'love',
                topic        TEXT,
                language     TEXT NOT NULL DEFAULT 'ru',
                cards_a      TEXT NOT NULL,
                card_files_a TEXT NOT NULL,
                cards_b      TEXT,
                card_files_b TEXT,
                basic_result TEXT,
                deep_result  TEXT,
                deep_paid_by INTEGER,
                status       TEXT NOT NULL DEFAULT 'waiting',
                created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
                completed_at INTEGER
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_pair_readings_creator "
            "ON pair_readings(creator_id, created_at DESC)"
        )

        # Sprint 15: Gift Cards & Gift Certificates
        await db.execute("""
            CREATE TABLE IF NOT EXISTS gift_cards(
                token          TEXT PRIMARY KEY,
                sender_id      INTEGER NOT NULL,
                sender_name    TEXT NOT NULL,
                recipient_name TEXT NOT NULL,
                occasion       TEXT NOT NULL DEFAULT 'support',
                language       TEXT NOT NULL DEFAULT 'ru',
                card_name      TEXT NOT NULL,
                card_file      TEXT NOT NULL,
                message_text   TEXT NOT NULL,
                bonus_spreads  INTEGER NOT NULL DEFAULT 0,
                paid           INTEGER NOT NULL DEFAULT 0,
                claimed_by     INTEGER,
                claimed_at     INTEGER,
                created_at     INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_gift_cards_sender "
            "ON gift_cards(sender_id, created_at DESC)"
        )
        await db.execute("""
            CREATE TABLE IF NOT EXISTS pending_gifts(
                user_id        INTEGER PRIMARY KEY,
                recipient_name TEXT NOT NULL,
                occasion       TEXT NOT NULL DEFAULT 'support',
                updated_at     INTEGER NOT NULL DEFAULT (unixepoch())
            )
        """)

        # Sprint 15: Evening Check-in & 7-Day Weekly Wrapped Cache
        await db.execute("""
            CREATE TABLE IF NOT EXISTS card_checkins(
                user_id        INTEGER NOT NULL,
                execution_date TEXT NOT NULL,
                card_name      TEXT NOT NULL,
                score          TEXT NOT NULL,
                created_at     INTEGER NOT NULL DEFAULT (unixepoch()),
                PRIMARY KEY (user_id, execution_date)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS weekly_wrapped_cache(
                user_id      INTEGER NOT NULL,
                week_key     TEXT NOT NULL,
                language     TEXT NOT NULL DEFAULT 'ru',
                archetype    TEXT NOT NULL,
                summary_text TEXT NOT NULL,
                cards_json   TEXT NOT NULL,
                created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
                PRIMARY KEY (user_id, week_key, language)
            )
        """)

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
    ref_source: str | None = None,
) -> bool:
    """Insert user if not exists. Returns True only if a new user was created.

    First-touch attribution (`source`, `ref_source`, `referrer_id`, `created_at`) is
    immutable once set; returning users only refresh `username` and `language` when provided.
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
    resolved_ref_source = sanitize_ref_source(ref_source)

    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT OR IGNORE INTO users(
                user_id, username, referrer_id, source, language, created_at, ref_source
            )
            VALUES(?, ?, ?, ?, ?, unixepoch(), ?)
            """,
            (
                user_id,
                username,
                safe_referrer,
                resolved_source,
                resolved_lang,
                resolved_ref_source,
            ),
        )
        created = (cursor.rowcount or 0) > 0
        if not created and (username is not None or resolved_lang is not None):
            await db.execute(
                """
                UPDATE users
                SET username = COALESCE(?, username),
                    language = CASE
                        WHEN COALESCE(language_manual, 0) = 1 THEN language
                        ELSE COALESCE(?, language)
                    END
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

    Grants +1 free spread to referrer and +1 free clarifying card to invited user
    exactly once, returning referrer_id or None.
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
        await db.execute(
            "UPDATE users SET free_followups = COALESCE(free_followups, 0) + 1 WHERE user_id = ?",
            (invited_id,),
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
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "INSERT INTO readings"
            "(user_id, spread, cards, interpretation, paid, execution_id, trace_hash)"
            " VALUES(?,?,?,?,?,?,?)",
            (user_id, spread, cards, interpretation, paid, execution_id, trace_hash),
        )
        reading_id = int(cursor.lastrowid or 0)
        await db.commit()
        return reading_id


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
        "api_key": decrypt_secret(str(row[1] or "")),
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
    stored_key = encrypt_secret(final_key)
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
            (name, stored_key, final_model, final_priority, final_enabled, final_custom),
        )
        await db.commit()


async def migrate_plaintext_provider_keys() -> int:
    """Encrypt any legacy plaintext ``llm_providers.api_key`` rows when ``DB_ENCRYPTION_KEY`` is set.

    Returns the number of migrated rows (0 if encryption key is unset or all rows are already encrypted).
    """
    if not str(getattr(bot_config, "DB_ENCRYPTION_KEY", "") or "").strip():
        return 0
    migrated = 0
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT name, api_key FROM llm_providers WHERE api_key IS NOT NULL AND api_key != ''"
        )
        rows = await cursor.fetchall()
        for name, raw_key in rows:
            key_str = str(raw_key or "")
            if not key_str or is_encrypted_secret(key_str):
                continue
            encrypted = encrypt_secret(key_str)
            if encrypted != key_str:
                await db.execute(
                    "UPDATE llm_providers SET api_key = ?, updated_at = unixepoch() WHERE name = ?",
                    (encrypted, str(name)),
                )
                migrated += 1
        if migrated:
            await db.commit()
    return migrated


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


async def get_accepted_terms_version(user_id: int) -> int:
    """Latest Terms version the user accepted, 0 if none."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT version FROM terms_acceptance WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
    return int(row[0]) if row is not None else 0


async def record_terms_acceptance(user_id: int, version: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO terms_acceptance(user_id, version) VALUES(?, ?)",
            (user_id, version),
        )
        await db.commit()


async def get_processing_payments() -> list[tuple[str, int, int, str, int]]:
    """Unfinished payments as (charge_id, user_id, amount_stars, sku, created_at)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT telegram_payment_charge_id, user_id, amount_stars, sku, created_at"
            " FROM payments WHERE status = 'processing' ORDER BY created_at"
        )
        rows = await cursor.fetchall()
    return [(str(r[0]), int(r[1]), int(r[2]), str(r[3]), int(r[4])) for r in rows]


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


async def get_user_ref_source(user_id: int) -> str | None:
    """Return first-touch raw sanitized ref_source for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT ref_source FROM users WHERE user_id = ? LIMIT 1",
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


async def get_growth_and_monetization_stats(days: int | None = 30) -> dict[str, Any]:
    """Compute SKU revenue breakdown, repeat payers, AOV/ARPPU, teaser/upsell & feature metrics."""
    now_ts = int(time.time())
    cutoff = now_ts - days * 86400 if (days is not None and days > 0) else None
    p1: tuple[Any, ...] = (cutoff,) if cutoff is not None else ()
    t_and = "AND created_at >= ?" if cutoff is not None else ""
    w_cond = "WHERE created_at >= ?" if cutoff is not None else ""

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"""
            SELECT sku, COUNT(*) AS cnt, COALESCE(SUM(amount_stars), 0) AS stars_sum
            FROM payments
            WHERE status IN ('completed', 'compensated', 'processing') {t_and}
            GROUP BY sku
            ORDER BY stars_sum DESC, cnt DESC, sku ASC
            """,
            p1,
        )
        sku_rows = await cur.fetchall()
        sku_breakdown = [
            {
                "sku": str(r[0] or "full_reading"),
                "count": int(r[1] or 0),
                "stars": int(r[2] or 0),
            }
            for r in sku_rows
        ]

        cur = await db.execute(
            f"""
            SELECT
                COUNT(*) AS total_payments,
                COUNT(DISTINCT user_id) AS unique_payers,
                COALESCE(SUM(amount_stars), 0) AS stars_total
            FROM payments
            WHERE status IN ('completed', 'compensated', 'processing') {t_and}
            """,
            p1,
        )
        pay_row = await cur.fetchone()
        total_payments = int(pay_row[0] or 0) if pay_row else 0
        unique_payers = int(pay_row[1] or 0) if pay_row else 0
        stars_total = int(pay_row[2] or 0) if pay_row else 0

        cur = await db.execute(
            f"""
            SELECT COUNT(*) FROM (
                SELECT user_id
                FROM payments
                WHERE status IN ('completed', 'compensated', 'processing') {t_and}
                GROUP BY user_id
                HAVING COUNT(*) >= 2
            )
            """,
            p1,
        )
        repeat_payers = int(((await cur.fetchone()) or (0,))[0] or 0)

        async def _count_event(event_name: str) -> int:
            ev_params: tuple[Any, ...] = (
                (event_name, cutoff) if cutoff is not None else (event_name,)
            )
            ev_cur = await db.execute(
                f"SELECT COUNT(*) FROM analytics_events WHERE event_name = ? {t_and}",
                ev_params,
            )
            return int(((await ev_cur.fetchone()) or (0,))[0] or 0)

        teasers_shown = await _count_event("paywall_teaser_shown")
        stars_guide_views = await _count_event("stars_guide_opened")
        upsell_shown = await _count_event("post_purchase_upsell_shown")
        inline_chosen = await _count_event("inline_card_chosen")
        weekly_generated = await _count_event("weekly_wrapped_generated")

        cur = await db.execute(
            f"SELECT COUNT(*) FROM readings WHERE spread = 'year_2027' {t_and}",
            p1,
        )
        arcana2027_readings = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            f"""
            SELECT
                COUNT(*) AS created_cnt,
                COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0) AS done_cnt
            FROM pair_readings
            {w_cond}
            """,
            p1,
        )
        pair_row = await cur.fetchone()
        pair_created = int(pair_row[0] or 0) if pair_row else 0
        pair_completed = int(pair_row[1] or 0) if pair_row else 0

        cur = await db.execute(
            f"""
            SELECT
                COUNT(*) AS created_cnt,
                COALESCE(SUM(CASE WHEN claimed_by IS NOT NULL THEN 1 ELSE 0 END), 0) AS claimed_cnt
            FROM gift_cards
            {w_cond}
            """,
            p1,
        )
        gift_row = await cur.fetchone()
        gift_created = int(gift_row[0] or 0) if gift_row else 0
        gift_claimed = int(gift_row[1] or 0) if gift_row else 0

        cur = await db.execute(
            f"""
            SELECT
                COUNT(*) AS total_cnt,
                COALESCE(SUM(CASE WHEN score = 'hit' THEN 1 ELSE 0 END), 0) AS hit_cnt
            FROM card_checkins
            {w_cond}
            """,
            p1,
        )
        chk_row = await cur.fetchone()
        checkin_total = int(chk_row[0] or 0) if chk_row else 0
        checkin_hits = int(chk_row[1] or 0) if chk_row else 0

    return {
        "days": days,
        "total_payments": total_payments,
        "unique_payers": unique_payers,
        "repeat_payers": repeat_payers,
        "stars_total": stars_total,
        "aov_stars": (stars_total / total_payments) if total_payments > 0 else 0.0,
        "arppu_stars": (stars_total / unique_payers) if unique_payers > 0 else 0.0,
        "sku_breakdown": sku_breakdown,
        "teasers_shown": teasers_shown,
        "stars_guide_views": stars_guide_views,
        "upsell_shown": upsell_shown,
        "arcana2027_readings": arcana2027_readings,
        "pair_created": pair_created,
        "pair_completed": pair_completed,
        "gift_created": gift_created,
        "gift_claimed": gift_claimed,
        "inline_chosen": inline_chosen,
        "weekly_generated": weekly_generated,
        "checkin_total": checkin_total,
        "checkin_hits": checkin_hits,
        "checkin_hit_rate": (checkin_hits / checkin_total) if checkin_total > 0 else 0.0,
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


# ---------------------------------------------------------------------------
# Retention: Daily Card of the Day Streaks & Opt-in Reminders
# ---------------------------------------------------------------------------


async def record_daily_draw_streak(
    user_id: int,
    draw_date: str,
    reward_interval: int | None = None,
) -> dict[str, int | bool | str]:
    """Atomically record a daily draw streak step and credit +1 free spread at milestones."""
    cfg_days = getattr(bot_config, "STREAK_REWARD_DAYS", 7)
    raw_interval = reward_interval if reward_interval is not None else cfg_days
    try:
        interval = max(2, int(raw_interval))
    except (TypeError, ValueError):
        interval = 7

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """
            SELECT current_streak, longest_streak, last_draw_date, total_draw_days, last_reward_streak
            FROM user_streaks
            WHERE user_id = ?
            LIMIT 1
            """,
            (user_id,),
        )
        row = await cur.fetchone()
        if row is None:
            prev_current = 0
            prev_longest = 0
            prev_last_date: str | None = None
            prev_total_days = 0
            prev_last_reward = 0
        else:
            prev_current = int(row[0] or 0)
            prev_longest = int(row[1] or 0)
            prev_last_date = str(row[2]) if row[2] else None
            prev_total_days = int(row[3] or 0)
            prev_last_reward = int(row[4] or 0)

        update = compute_streak_transition(
            prev_current=prev_current,
            prev_longest=prev_longest,
            prev_last_date=prev_last_date,
            prev_total_days=prev_total_days,
            prev_last_reward=prev_last_reward,
            draw_date=draw_date,
            reward_interval=interval,
        )

        day3_bonus_granted = bool(
            update.advanced and update.current_streak == 3 and prev_current < 3
        )
        if update.advanced:
            await db.execute(
                """
                INSERT INTO user_streaks(
                    user_id,
                    current_streak,
                    longest_streak,
                    last_draw_date,
                    total_draw_days,
                    last_reward_streak,
                    updated_at
                )
                VALUES(?, ?, ?, ?, ?, ?, unixepoch())
                ON CONFLICT(user_id) DO UPDATE SET
                    current_streak = excluded.current_streak,
                    longest_streak = excluded.longest_streak,
                    last_draw_date = excluded.last_draw_date,
                    total_draw_days = excluded.total_draw_days,
                    last_reward_streak = excluded.last_reward_streak,
                    updated_at = unixepoch()
                """,
                (
                    user_id,
                    update.current_streak,
                    update.longest_streak,
                    update.last_draw_date,
                    update.total_draw_days,
                    update.last_reward_streak,
                ),
            )
            if update.reward_granted:
                await db.execute(
                    "UPDATE users SET free_spreads = free_spreads + 1 WHERE user_id = ?",
                    (user_id,),
                )
            if day3_bonus_granted:
                await db.execute(
                    "UPDATE users SET free_followups = COALESCE(free_followups, 0) + 1 WHERE user_id = ?",
                    (user_id,),
                )
        await db.commit()

    return {
        "current_streak": update.current_streak,
        "longest_streak": update.longest_streak,
        "total_draw_days": update.total_draw_days,
        "last_draw_date": update.last_draw_date,
        "advanced": update.advanced,
        "reward_granted": update.reward_granted,
        "day3_bonus_granted": day3_bonus_granted,
        "next_reward_in": update.next_reward_in,
        "reward_interval": interval,
    }


async def get_user_streak(user_id: int) -> dict[str, int | str | None]:
    """Return persisted streak counters for user_id (zeroed if no draws yet)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT current_streak, longest_streak, last_draw_date, total_draw_days
            FROM user_streaks
            WHERE user_id = ?
            LIMIT 1
            """,
            (user_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return {
            "current_streak": 0,
            "longest_streak": 0,
            "last_draw_date": None,
            "total_draw_days": 0,
        }
    return {
        "current_streak": int(row[0] or 0),
        "longest_streak": int(row[1] or 0),
        "last_draw_date": str(row[2]) if row[2] else None,
        "total_draw_days": int(row[3] or 0),
    }


async def get_user_reminder(user_id: int) -> dict[str, Any] | None:
    """Return user's opt-in reminder configuration dict, or None if never configured."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT user_id, enabled, hour_local, minute_local, tz_offset_min, language, last_sent_date
            FROM user_reminders
            WHERE user_id = ?
            LIMIT 1
            """,
            (user_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return {
        "user_id": int(row[0]),
        "enabled": bool(row[1]),
        "hour_local": int(row[2]),
        "minute_local": int(row[3]),
        "tz_offset_min": int(row[4]),
        "language": str(row[5] or "en"),
        "last_sent_date": str(row[6]) if row[6] else None,
    }


async def upsert_user_reminder(
    user_id: int,
    *,
    enabled: bool | None = None,
    hour_local: int | None = None,
    minute_local: int | None = None,
    tz_offset_min: int | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """Create or update user's opt-in reminder settings, preserving omitted fields."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT enabled, hour_local, minute_local, tz_offset_min, language, last_sent_date
            FROM user_reminders
            WHERE user_id = ?
            LIMIT 1
            """,
            (user_id,),
        )
        existing = await cur.fetchone()

        if language is not None and language.strip():
            norm_lang = "ru" if language.strip().lower().startswith("ru") else "en"
        elif existing is not None and existing[4]:
            norm_lang = "ru" if str(existing[4]).strip().lower().startswith("ru") else "en"
        else:
            u_cur = await db.execute(
                "SELECT language FROM users WHERE user_id = ? LIMIT 1",
                (user_id,),
            )
            u_row = await u_cur.fetchone()
            raw_u_lang = str(u_row[0]) if (u_row is not None and u_row[0]) else "en"
            norm_lang = "ru" if raw_u_lang.strip().lower().startswith("ru") else "en"

        final_enabled = (
            bool(enabled)
            if enabled is not None
            else (bool(existing[0]) if existing is not None else False)
        )
        raw_h = (
            hour_local
            if hour_local is not None
            else (int(existing[1]) if existing is not None else DEFAULT_REMINDER_HOUR)
        )
        raw_m = (
            minute_local
            if minute_local is not None
            else (int(existing[2]) if existing is not None else DEFAULT_REMINDER_MINUTE)
        )
        raw_tz = (
            tz_offset_min
            if tz_offset_min is not None
            else (int(existing[3]) if existing is not None else default_tz_for_lang(norm_lang))
        )

        final_h = max(0, min(23, int(raw_h)))
        final_m = max(0, min(59, int(raw_m)))
        final_tz = clamp_tz_offset(int(raw_tz))
        last_sent_date = str(existing[5]) if (existing is not None and existing[5]) else None

        await db.execute(
            """
            INSERT INTO user_reminders(
                user_id,
                enabled,
                hour_local,
                minute_local,
                tz_offset_min,
                language,
                updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                enabled = excluded.enabled,
                hour_local = excluded.hour_local,
                minute_local = excluded.minute_local,
                tz_offset_min = excluded.tz_offset_min,
                language = excluded.language,
                updated_at = unixepoch()
            """,
            (user_id, 1 if final_enabled else 0, final_h, final_m, final_tz, norm_lang),
        )
        await db.commit()

    return {
        "user_id": user_id,
        "enabled": final_enabled,
        "hour_local": final_h,
        "minute_local": final_m,
        "tz_offset_min": final_tz,
        "language": norm_lang,
        "last_sent_date": last_sent_date,
    }


async def get_enabled_reminders() -> list[dict[str, Any]]:
    """Return all enabled reminder rows enriched with language and streak metadata."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT
                r.user_id,
                r.hour_local,
                r.minute_local,
                r.tz_offset_min,
                COALESCE(NULLIF(r.language, ''), u.language, 'en') AS lang,
                r.last_sent_date,
                COALESCE(s.current_streak, 0) AS current_streak,
                s.last_draw_date,
                r.last_checkin_date,
                COALESCE(r.last_reengage_ts, 0) AS last_reengage_ts
            FROM user_reminders r
            LEFT JOIN user_streaks s ON s.user_id = r.user_id
            LEFT JOIN users u ON u.user_id = r.user_id
            WHERE r.enabled = 1
            ORDER BY r.user_id ASC
            """
        )
        rows = await cur.fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        raw_lang = str(row[4] or "en").strip().lower()
        results.append(
            {
                "user_id": int(row[0]),
                "hour_local": int(row[1]),
                "minute_local": int(row[2]),
                "tz_offset_min": int(row[3]),
                "language": "ru" if raw_lang.startswith("ru") else "en",
                "last_sent_date": str(row[5]) if row[5] else None,
                "current_streak": int(row[6] or 0),
                "last_draw_date": str(row[7]) if row[7] else None,
                "last_checkin_date": str(row[8]) if row[8] else None,
                "last_reengage_ts": int(row[9] or 0),
            }
        )
    return results


async def has_drawn_card_on_dates(user_id: int, dates: set[str]) -> bool:
    """Return True if user already drew Card of the Day on any ISO date in dates."""
    clean_dates = sorted({d.strip() for d in dates if isinstance(d, str) and d.strip()})
    if not clean_dates:
        return False

    placeholders = ", ".join("?" for _ in clean_dates)
    params: tuple[Any, ...] = (user_id, *clean_dates)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"SELECT 1 FROM card_of_day_cache WHERE user_id = ? AND execution_date IN ({placeholders}) LIMIT 1",
            params,
        )
        if await cur.fetchone() is not None:
            return True

        cur = await db.execute(
            f"SELECT 1 FROM user_streaks WHERE user_id = ? AND last_draw_date IN ({placeholders}) LIMIT 1",
            params,
        )
        return await cur.fetchone() is not None


async def mark_reminder_sent(user_id: int, local_date: str) -> None:
    """Record last_sent_date on user's reminder row to enforce once-per-day delivery."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE user_reminders SET last_sent_date = ?, updated_at = unixepoch() WHERE user_id = ?",
            (local_date, user_id),
        )
        await db.commit()


async def get_retention_stats(reference_date: str | None = None) -> dict[str, int]:
    """Return aggregate counts of enabled reminders, active streaks, and max streak."""
    ref_date = reference_date or datetime.now(UTC).date().isoformat()
    yesterday = (date.fromisoformat(ref_date) - timedelta(days=1)).isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM user_reminders WHERE enabled = 1")
        active_reminders = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute(
            """
            SELECT COUNT(*)
            FROM user_streaks
            WHERE current_streak > 0
              AND last_draw_date >= ?
            """,
            (yesterday,),
        )
        active_streaks = int(((await cur.fetchone()) or (0,))[0] or 0)

        cur = await db.execute("SELECT COALESCE(MAX(longest_streak), 0) FROM user_streaks")
        max_streak = int(((await cur.fetchone()) or (0,))[0] or 0)

    return {
        "active_reminders": active_reminders,
        "active_streaks": active_streaks,
        "max_streak": max_streak,
    }


# ---------------------------------------------------------------------------
# Promo Codes (Marketing & Partner Campaigns)
# ---------------------------------------------------------------------------


async def create_promo_code(
    raw_code: str,
    credits: int,
    max_uses: int,
    *,
    expires_days: int | None = None,
    created_by: int | None = None,
    note: str | None = None,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Create a new promo code if normalized format and numeric bounds are valid."""
    code = normalize_promo_code(raw_code)
    if code is None:
        return {"ok": False, "reason": "invalid_code"}
    if not (MIN_PROMO_CREDITS <= credits <= MAX_PROMO_CREDITS):
        return {"ok": False, "reason": "invalid_credits"}
    if not (MIN_PROMO_USES <= max_uses <= MAX_PROMO_USES):
        return {"ok": False, "reason": "invalid_max_uses"}
    if expires_days is not None and not (1 <= expires_days <= MAX_PROMO_DAYS):
        return {"ok": False, "reason": "invalid_days"}

    now = now_ts if now_ts is not None else int(time.time())
    expires_at = (now + expires_days * 86400) if expires_days is not None else None
    clean_note = note.strip()[:200] if isinstance(note, str) and note.strip() else None

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT OR IGNORE INTO promo_codes(
                code, credits, max_uses, used_count, expires_at, active, created_by, note, created_at
            )
            VALUES(?, ?, ?, 0, ?, 1, ?, ?, ?)
            """,
            (code, credits, max_uses, expires_at, created_by, clean_note, now),
        )
        await db.commit()
        if (cur.rowcount or 0) == 0:
            return {"ok": False, "reason": "exists", "code": code}

    return {
        "ok": True,
        "code": code,
        "credits": credits,
        "max_uses": max_uses,
        "expires_at": expires_at,
    }


async def redeem_promo_code(
    user_id: int,
    raw_code: str,
    *,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Atomically validate and redeem a promo code once per user, crediting free_spreads."""
    code = normalize_promo_code(raw_code)
    if code is None:
        return {"ok": False, "reason": "invalid_format"}

    now = now_ts if now_ts is not None else int(time.time())

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """
            SELECT credits, max_uses, used_count, expires_at, active
            FROM promo_codes
            WHERE code = ?
            LIMIT 1
            """,
            (code,),
        )
        promo_row = await cur.fetchone()
        if promo_row is None:
            await db.commit()
            return {"ok": False, "reason": "not_found"}

        credits = int(promo_row[0])
        max_uses = int(promo_row[1])
        used_count = int(promo_row[2])
        expires_at = int(promo_row[3]) if promo_row[3] is not None else None
        active = bool(promo_row[4])

        if not active:
            await db.commit()
            return {"ok": False, "reason": "inactive"}
        if expires_at is not None and now >= expires_at:
            await db.commit()
            return {"ok": False, "reason": "expired"}

        dup_cur = await db.execute(
            "SELECT 1 FROM promo_redemptions WHERE code = ? AND user_id = ? LIMIT 1",
            (code, user_id),
        )
        if await dup_cur.fetchone() is not None:
            await db.commit()
            return {"ok": False, "reason": "already_used"}

        if used_count >= max_uses:
            await db.commit()
            return {"ok": False, "reason": "exhausted"}

        await db.execute(
            """
            INSERT OR IGNORE INTO users(user_id, username, source, created_at)
            VALUES(?, NULL, 'organic', ?)
            """,
            (user_id, now),
        )
        await db.execute(
            """
            INSERT INTO promo_redemptions(code, user_id, credits, redeemed_at)
            VALUES(?, ?, ?, ?)
            """,
            (code, user_id, credits, now),
        )
        await db.execute(
            "UPDATE promo_codes SET used_count = used_count + 1 WHERE code = ?",
            (code,),
        )
        await db.execute(
            "UPDATE users SET free_spreads = free_spreads + ? WHERE user_id = ?",
            (credits, user_id),
        )
        bal_cur = await db.execute(
            "SELECT free_spreads FROM users WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        bal_row = await bal_cur.fetchone()
        balance = int(bal_row[0]) if bal_row is not None else credits
        await db.commit()

    return {
        "ok": True,
        "code": code,
        "credits": credits,
        "balance": balance,
    }


async def list_promo_codes(limit: int = 20) -> list[dict[str, Any]]:
    """Return promo codes ordered by active status and creation time descending."""
    safe_limit = max(1, min(100, int(limit)))
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT code, credits, max_uses, used_count, expires_at, active, note, created_at
            FROM promo_codes
            ORDER BY active DESC, created_at DESC
            LIMIT ?
            """,
            (safe_limit,),
        )
        rows = await cur.fetchall()

    return [
        {
            "code": str(r[0]),
            "credits": int(r[1]),
            "max_uses": int(r[2]),
            "used_count": int(r[3]),
            "expires_at": int(r[4]) if r[4] is not None else None,
            "active": bool(r[5]),
            "note": str(r[6]) if r[6] else None,
            "created_at": int(r[7]),
        }
        for r in rows
    ]


async def deactivate_promo_code(raw_code: str) -> bool:
    """Deactivate an existing active promo code; return True if deactivated."""
    code = normalize_promo_code(raw_code)
    if code is None:
        return False
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE promo_codes SET active = 0 WHERE code = ? AND active = 1",
            (code,),
        )
        await db.commit()
        return (cur.rowcount or 0) > 0


# ---------------------------------------------------------------------------
# Follow-up Clarifier Context & Reading Quality Feedback
# ---------------------------------------------------------------------------


async def get_reading_by_id(reading_id: int) -> dict[str, Any] | None:
    """Return a single reading row as a dict by primary key id, or None."""
    if reading_id <= 0:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT id, user_id, spread, cards, interpretation, paid, execution_id, trace_hash, created_at
            FROM readings
            WHERE id = ?
            LIMIT 1
            """,
            (reading_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return {
            "id": int(row[0]),
            "user_id": int(row[1]),
            "spread": str(row[2]),
            "cards": str(row[3]),
            "interpretation": str(row[4]),
            "paid": int(row[5]),
            "execution_id": str(row[6]) if row[6] else None,
            "trace_hash": str(row[7]) if row[7] else None,
            "created_at": int(row[8]) if row[8] is not None else 0,
        }


async def get_latest_reading_id(user_id: int, spread: str | None = None) -> int | None:
    """Return most recent reading id for user_id (optionally filtered by spread), or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        if isinstance(spread, str) and spread.strip():
            cur = await db.execute(
                "SELECT id FROM readings WHERE user_id = ? AND spread = ? ORDER BY id DESC LIMIT 1",
                (user_id, spread.strip()),
            )
        else:
            cur = await db.execute(
                "SELECT id FROM readings WHERE user_id = ? ORDER BY id DESC LIMIT 1",
                (user_id,),
            )
        row = await cur.fetchone()
        return int(row[0]) if row is not None else None


async def save_pending_followup(
    user_id: int,
    reading_id: int,
    question: str | None,
) -> None:
    """Persist pending parent reading_id and optional follow-up question while invoice is open."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pending_followups(user_id, reading_id, question, updated_at)
            VALUES(?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                reading_id = excluded.reading_id,
                question = excluded.question,
                updated_at = unixepoch()
            """,
            (user_id, reading_id, question),
        )
        await db.commit()


async def get_pending_followup(user_id: int) -> tuple[int, str | None] | None:
    """Return pending (reading_id, question) for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT reading_id, question FROM pending_followups WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        question = str(row[1]) if row[1] else None
        return int(row[0]), question


async def clear_pending_followup(user_id: int) -> None:
    """Remove any pending follow-up clarifier context for user_id."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM pending_followups WHERE user_id = ?", (user_id,))
        await db.commit()


FEEDBACK_REASONS: tuple[str, ...] = ("generic", "offtopic", "other")


async def upsert_reading_feedback(
    reading_id: int,
    user_id: int,
    spread: str,
    rating: int,
) -> dict[str, Any]:
    """Create or update a user's thumbs-up (1) / thumbs-down (-1) vote for a reading."""
    if isinstance(rating, bool) or rating not in (-1, 1):
        raise ValueError("rating must be 1 or -1")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "SELECT rating FROM reading_feedback WHERE reading_id = ? AND user_id = ? LIMIT 1",
            (reading_id, user_id),
        )
        existing = await cur.fetchone()
        prev = int(existing[0]) if existing is not None else None

        await db.execute(
            """
            INSERT INTO reading_feedback(
                reading_id, user_id, spread, rating, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, unixepoch(), unixepoch())
            ON CONFLICT(reading_id, user_id) DO UPDATE SET
                spread = excluded.spread,
                rating = excluded.rating,
                reason = CASE WHEN excluded.rating = -1 THEN reading_feedback.reason END,
                updated_at = unixepoch()
            """,
            (reading_id, user_id, spread, rating),
        )
        await db.commit()

    return {
        "ok": True,
        "reading_id": reading_id,
        "rating": rating,
        "previous_rating": prev,
        "changed": prev != rating,
    }


async def set_feedback_reason(reading_id: int, user_id: int, reason: str) -> bool:
    """Attach a reason to the user's thumbs-down vote; True only if the stored value changed."""
    if reason not in FEEDBACK_REASONS:
        raise ValueError(f"unknown feedback reason: {reason!r}")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE reading_feedback SET reason = ? "
            "WHERE reading_id = ? AND user_id = ? AND rating = -1 AND reason IS NOT ?",
            (reason, reading_id, user_id, reason),
        )
        await db.commit()
        return cur.rowcount > 0


async def get_user_feedback_for_reading(user_id: int, reading_id: int) -> int | None:
    """Return user's existing vote (1 or -1) for reading_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT rating FROM reading_feedback WHERE reading_id = ? AND user_id = ? LIMIT 1",
            (reading_id, user_id),
        )
        row = await cur.fetchone()
        return int(row[0]) if row is not None else None


async def get_feedback_stats(
    days: int | None = None,
    recent_negative_limit: int = 5,
) -> dict[str, Any]:
    """Aggregate reading feedback (likes/dislikes/CSAT by spread) and recent negative votes."""
    safe_limit = max(1, min(50, int(recent_negative_limit)))
    since_ts = int(time.time()) - int(days) * 86400 if days is not None else None

    async with aiosqlite.connect(DB_PATH) as db:
        if since_ts is not None:
            agg_cur = await db.execute(
                """
                SELECT spread,
                       COALESCE(SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END), 0) AS likes,
                       COALESCE(SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                       COUNT(*) AS total
                FROM reading_feedback
                WHERE updated_at >= ?
                GROUP BY spread
                ORDER BY total DESC, spread ASC
                """,
                (since_ts,),
            )
            neg_cur = await db.execute(
                """
                SELECT f.reading_id, f.user_id, f.spread, COALESCE(r.cards, ''), f.updated_at,
                       f.reason
                FROM reading_feedback f
                LEFT JOIN readings r ON r.id = f.reading_id
                WHERE f.rating = -1 AND f.updated_at >= ?
                ORDER BY f.updated_at DESC
                LIMIT ?
                """,
                (since_ts, safe_limit),
            )
        else:
            agg_cur = await db.execute(
                """
                SELECT spread,
                       COALESCE(SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END), 0) AS likes,
                       COALESCE(SUM(CASE WHEN rating = -1 THEN 1 ELSE 0 END), 0) AS dislikes,
                       COUNT(*) AS total
                FROM reading_feedback
                GROUP BY spread
                ORDER BY total DESC, spread ASC
                """
            )
            neg_cur = await db.execute(
                """
                SELECT f.reading_id, f.user_id, f.spread, COALESCE(r.cards, ''), f.updated_at,
                       f.reason
                FROM reading_feedback f
                LEFT JOIN readings r ON r.id = f.reading_id
                WHERE f.rating = -1
                ORDER BY f.updated_at DESC
                LIMIT ?
                """,
                (safe_limit,),
            )

        agg_rows = await agg_cur.fetchall()
        neg_rows = await neg_cur.fetchall()
        reason_cur = await db.execute(
            """
            SELECT reason, COUNT(*)
            FROM reading_feedback
            WHERE rating = -1 AND reason IS NOT NULL AND updated_at >= ?
            GROUP BY reason
            """,
            (since_ts or 0,),
        )
        reason_rows = await reason_cur.fetchall()

    total_likes = 0
    total_dislikes = 0
    by_spread: list[dict[str, Any]] = []
    for row in agg_rows:
        likes = int(row[1] or 0)
        dislikes = int(row[2] or 0)
        sub_total = int(row[3] or 0)
        total_likes += likes
        total_dislikes += dislikes
        by_spread.append(
            {
                "spread": str(row[0]),
                "likes": likes,
                "dislikes": dislikes,
                "total": sub_total,
                "positive_rate": (likes / sub_total) if sub_total > 0 else 0.0,
            }
        )

    total = total_likes + total_dislikes
    recent_negative = [
        {
            "reading_id": int(r[0]),
            "user_id": int(r[1]),
            "spread": str(r[2]),
            "cards": str(r[3]),
            "updated_at": int(r[4]) if r[4] is not None else 0,
            "reason": str(r[5]) if r[5] is not None else None,
        }
        for r in neg_rows
    ]
    return {
        "likes": total_likes,
        "dislikes": total_dislikes,
        "total": total,
        "positive_rate": (total_likes / total) if total > 0 else 0.0,
        "by_spread": by_spread,
        "reasons": {str(r[0]): int(r[1]) for r in reason_rows},
        "recent_negative": recent_negative,
    }


async def get_broadcast_recipients(segment: str = "all") -> list[int]:
    """Return ordered recipient user IDs matching the given broadcast segment."""
    seg = segment.strip().lower()
    if seg not in ("all", "ru", "en", "unpaid", "reminders"):
        raise ValueError(f"Unsupported broadcast segment: {segment!r}")

    query_map = {
        "all": "SELECT user_id FROM users ORDER BY user_id ASC",
        "ru": (
            "SELECT user_id FROM users "
            "WHERE LOWER(COALESCE(language, '')) LIKE 'ru%' "
            "ORDER BY user_id ASC"
        ),
        "en": (
            "SELECT user_id FROM users "
            "WHERE LOWER(COALESCE(language, '')) LIKE 'en%' "
            "ORDER BY user_id ASC"
        ),
        "unpaid": """
            SELECT u.user_id
            FROM users u
            WHERE NOT EXISTS (
                SELECT 1 FROM readings r WHERE r.user_id = u.user_id AND r.paid = 1
            )
              AND NOT EXISTS (
                SELECT 1
                FROM payments p
                WHERE p.user_id = u.user_id
                  AND p.status IN ('completed', 'compensated', 'processing')
            )
            ORDER BY u.user_id ASC
        """,
        "reminders": """
            SELECT u.user_id
            FROM users u
            INNER JOIN user_reminders ur ON ur.user_id = u.user_id
            WHERE ur.enabled = 1
            ORDER BY u.user_id ASC
        """,
    }

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(query_map[seg])
        rows = await cur.fetchall()
    return [int(row[0]) for row in rows]


async def set_user_language(user_id: int, language: str, *, manual: bool = True) -> str:
    """Persist user language preference (and manual override flag), syncing cache and reminders."""
    normalized = normalize_lang_code(language)
    if normalized is None:
        raise ValueError(f"Unsupported language code: {language!r}")
    manual_flag = 1 if manual else 0

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users(user_id, language, language_manual, created_at)
            VALUES(?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                language = excluded.language,
                language_manual = excluded.language_manual
            """,
            (user_id, normalized, manual_flag),
        )
        await db.execute(
            """
            UPDATE user_reminders
            SET language = ?, updated_at = unixepoch()
            WHERE user_id = ?
            """,
            (normalized, user_id),
        )
        await db.commit()

    if manual_flag:
        set_cached_user_lang(user_id, normalized)
    else:
        set_cached_user_lang(user_id, None)
    return normalized


async def get_user_language(user_id: int) -> tuple[str | None, bool]:
    """Return (normalized_language, is_manual) for user_id from DB."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT language, COALESCE(language_manual, 0) FROM users WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return (None, False)
    lang = normalize_lang_code(str(row[0])) if row[0] else None
    return (lang, bool(row[1]))


async def load_user_languages_from_db() -> int:
    """Hydrate in-memory manual language override cache from users table at startup."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT user_id, language
            FROM users
            WHERE COALESCE(language_manual, 0) = 1
              AND language IS NOT NULL
            """
        )
        rows = await cur.fetchall()
    mapping = {int(row[0]): str(row[1]) for row in rows if row[1]}
    return load_user_lang_cache(mapping)


async def get_latest_cached_card_of_day(
    user_id: int,
    execution_date: str,
    preferred_language: str | None = None,
) -> tuple[str, str, str | None, str | None, str] | None:
    """Return (card_name, interpretation, card_file, trace_hash, cache_lang) for today's COTD.

    Checks preferred_language first (if given), then falls back to the latest entry for
    (user_id, execution_date) so switching /lang after drawing still finds today's card.
    """
    pref = normalize_lang_code(preferred_language) if preferred_language else None
    async with aiosqlite.connect(DB_PATH) as db:
        row = None
        if pref is not None:
            cur = await db.execute(
                """
                SELECT card_name, interpretation, card_file, trace_hash, language
                FROM card_of_day_cache
                WHERE user_id = ? AND execution_date = ? AND language = ?
                LIMIT 1
                """,
                (user_id, execution_date, pref),
            )
            row = await cur.fetchone()
        if row is None:
            cur = await db.execute(
                """
                SELECT card_name, interpretation, card_file, trace_hash, language
                FROM card_of_day_cache
                WHERE user_id = ? AND execution_date = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (user_id, execution_date),
            )
            row = await cur.fetchone()
    if row is None:
        return None
    card_file = str(row[2]) if row[2] else None
    trace_hash = str(row[3]) if row[3] else None
    return (str(row[0]), str(row[1]), card_file, trace_hash, str(row[4]))


async def get_cached_arcana_2027(
    user_id: int,
    dob_mmdd: str,
    language: str = "en",
) -> tuple[int, str, str, str, str] | None:
    """Return cached (arcana_index, card_name, card_file, seal_code, teaser) for 2027 Arcana."""
    norm_lang = normalize_lang_code(language) or "en"
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT arcana_index, card_name, card_file, seal_code, teaser
            FROM arcana_2027_cache
            WHERE user_id = ? AND dob_mmdd = ? AND language = ?
            LIMIT 1
            """,
            (user_id, dob_mmdd, norm_lang),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return (int(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4]))


async def save_arcana_2027_cache(
    user_id: int,
    dob_mmdd: str,
    language: str,
    arcana_index: int,
    card_name: str,
    card_file: str,
    seal_code: str,
    teaser: str,
) -> None:
    """Cache personal 2027 Arcana teaser for (user_id, dob_mmdd, language)."""
    norm_lang = normalize_lang_code(language) or "en"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO arcana_2027_cache(
                user_id, dob_mmdd, language, arcana_index,
                card_name, card_file, seal_code, teaser
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, dob_mmdd, language) DO UPDATE SET
                arcana_index = excluded.arcana_index,
                card_name = excluded.card_name,
                card_file = excluded.card_file,
                seal_code = excluded.seal_code,
                teaser = excluded.teaser,
                created_at = unixepoch()
            """,
            (user_id, dob_mmdd, norm_lang, arcana_index, card_name, card_file, seal_code, teaser),
        )
        await db.commit()


async def save_pending_arcana_2027(
    user_id: int,
    dob_mmdd: str,
    arcana_index: int,
) -> None:
    """Store user's validated DD.MM before opening the 2027 forecast Stars invoice."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pending_arcana_2027(user_id, dob_mmdd, arcana_index, updated_at)
            VALUES(?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                dob_mmdd = excluded.dob_mmdd,
                arcana_index = excluded.arcana_index,
                updated_at = unixepoch()
            """,
            (user_id, dob_mmdd, arcana_index),
        )
        await db.commit()


async def get_pending_arcana_2027(user_id: int) -> tuple[str, int] | None:
    """Return pending (dob_mmdd, arcana_index) for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT dob_mmdd, arcana_index FROM pending_arcana_2027 WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return (str(row[0]), int(row[1]))


async def clear_pending_arcana_2027(user_id: int) -> None:
    """Remove pending 2027 forecast state once payment completes or is cancelled."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM pending_arcana_2027 WHERE user_id = ?", (user_id,))
        await db.commit()


async def get_cached_pick_card(
    campaign: str,
    slot: int,
    execution_date: str,
    language: str = "en",
) -> tuple[str, str, str, str] | None:
    """Return cached (card_name, card_file, seal_code, interpretation) for a pick campaign."""
    norm_lang = normalize_lang_code(language) or "en"
    norm_campaign = (campaign or "general").strip().lower() or "general"
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT card_name, card_file, seal_code, interpretation
            FROM pick_card_cache
            WHERE campaign = ? AND slot = ? AND execution_date = ? AND language = ?
            LIMIT 1
            """,
            (norm_campaign, slot, execution_date, norm_lang),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return (str(row[0]), str(row[1]), str(row[2]), str(row[3]))


async def save_pick_card_cache(
    campaign: str,
    slot: int,
    execution_date: str,
    language: str,
    card_name: str,
    card_file: str,
    seal_code: str,
    interpretation: str,
) -> None:
    """Persist Pick-a-Card result per (campaign, slot, execution_date, language)."""
    norm_lang = normalize_lang_code(language) or "en"
    norm_campaign = (campaign or "general").strip().lower() or "general"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pick_card_cache(
                campaign, slot, execution_date, language,
                card_name, card_file, seal_code, interpretation
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(campaign, slot, execution_date, language) DO UPDATE SET
                card_name = excluded.card_name,
                card_file = excluded.card_file,
                seal_code = excluded.seal_code,
                interpretation = excluded.interpretation,
                created_at = unixepoch()
            """,
            (
                norm_campaign,
                slot,
                execution_date,
                norm_lang,
                card_name,
                card_file,
                seal_code,
                interpretation,
            ),
        )
        await db.commit()


async def get_public_reading_by_hash_prefix(hash_prefix: str) -> dict[str, Any] | None:
    """Return privacy-safe reading proof by 8..64 hex char trace_hash prefix.

    Never exposes `user_id` or full `interpretation` (nor any private question).
    """
    if not isinstance(hash_prefix, str):
        return None
    clean = hash_prefix.strip().lower()
    if len(clean) < 8 or len(clean) > 64 or not all(c in "0123456789abcdef" for c in clean):
        return None

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT id, spread, cards, trace_hash, created_at
            FROM readings
            WHERE trace_hash IS NOT NULL
              AND LOWER(trace_hash) LIKE ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (f"{clean}%",),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": int(row[0]),
        "spread": str(row[1]),
        "cards": str(row[2]),
        "trace_hash": str(row[3]),
        "created_at": int(row[4]),
    }


# ---------------------------------------------------------------------------
# Sprint 15: Free Clarifier Balance, Pair Readings, Gift Cards & Wrapped
# ---------------------------------------------------------------------------


async def get_user_free_followups(user_id: int) -> int:
    """Return user's available free clarifying card balance."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COALESCE(free_followups, 0) FROM users WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
    return max(0, int(row[0] or 0)) if row is not None else 0


async def increment_free_followups(user_id: int, amount: int = 1) -> None:
    """Credit free clarifying card allowance to user_id."""
    if amount <= 0:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET free_followups = COALESCE(free_followups, 0) + ? WHERE user_id = ?",
            (int(amount), user_id),
        )
        await db.commit()


async def consume_free_followup(user_id: int) -> bool:
    """Atomically decrement user's free_followups by 1 if > 0; return True if consumed."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """
            UPDATE users
            SET free_followups = free_followups - 1
            WHERE user_id = ? AND COALESCE(free_followups, 0) > 0
            """,
            (user_id,),
        )
        consumed = (cur.rowcount or 0) > 0
        await db.commit()
    return consumed


def _pair_row_to_dict(row: Any) -> dict[str, Any]:
    raw_files_a = str(row[9]) if row[9] else "[]"
    raw_files_b = str(row[11]) if row[11] else "[]"
    try:
        files_a = [str(x) for x in json.loads(raw_files_a)]
    except (ValueError, TypeError):
        files_a = []
    try:
        files_b = [str(x) for x in json.loads(raw_files_b)]
    except (ValueError, TypeError):
        files_b = []
    return {
        "token": str(row[0]),
        "creator_id": int(row[1]),
        "creator_name": str(row[2]),
        "partner_id": int(row[3]) if row[3] is not None else None,
        "partner_name": str(row[4]) if row[4] is not None else None,
        "mode": str(row[5]),
        "topic": str(row[6]) if row[6] is not None else None,
        "language": str(row[7] or "ru"),
        "cards_a": str(row[8]),
        "card_files_a": files_a,
        "cards_b": str(row[10]) if row[10] is not None else None,
        "card_files_b": files_b,
        "basic_result": str(row[12]) if row[12] is not None else None,
        "deep_result": str(row[13]) if row[13] is not None else None,
        "deep_paid_by": int(row[14]) if row[14] is not None else None,
        "status": str(row[15] or "waiting"),
        "created_at": int(row[16] or 0),
        "completed_at": int(row[17]) if row[17] is not None else None,
    }


async def create_pair_reading(
    *,
    token: str,
    creator_id: int,
    creator_name: str,
    mode: str,
    topic: str | None,
    language: str,
    cards_a: str,
    card_files_a: list[str],
) -> None:
    """Persist half 1 of a dual-player 'Mirror of Bond' spread."""
    clean_token = token.strip().lower()
    norm_lang = normalize_lang_code(language) or "ru"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pair_readings(
                token, creator_id, creator_name, mode, topic, language,
                cards_a, card_files_a, status
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'waiting')
            """,
            (
                clean_token,
                creator_id,
                creator_name,
                mode,
                topic,
                norm_lang,
                cards_a,
                json.dumps(list(card_files_a)),
            ),
        )
        await db.commit()


async def get_pair_reading(token: str) -> dict[str, Any] | None:
    """Fetch a dual-player pair reading by token, or None."""
    if not isinstance(token, str) or not token.strip():
        return None
    clean_token = token.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT
                token, creator_id, creator_name, partner_id, partner_name,
                mode, topic, language, cards_a, card_files_a,
                cards_b, card_files_b, basic_result, deep_result,
                deep_paid_by, status, created_at, completed_at
            FROM pair_readings
            WHERE token = ?
            LIMIT 1
            """,
            (clean_token,),
        )
        row = await cur.fetchone()
    return _pair_row_to_dict(row) if row is not None else None


async def complete_pair_reading(
    *,
    token: str,
    partner_id: int,
    partner_name: str,
    cards_b: str,
    card_files_b: list[str],
    basic_result: str,
) -> bool:
    """Atomically finalize a waiting pair reading with Partner 2's draw & shared synthesis."""
    clean_token = token.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """
            UPDATE pair_readings
            SET partner_id = ?,
                partner_name = ?,
                cards_b = ?,
                card_files_b = ?,
                basic_result = ?,
                status = 'completed',
                completed_at = unixepoch()
            WHERE token = ? AND status = 'waiting' AND creator_id != ?
            """,
            (
                partner_id,
                partner_name,
                cards_b,
                json.dumps(list(card_files_b)),
                basic_result,
                clean_token,
                partner_id,
            ),
        )
        updated = (cur.rowcount or 0) > 0
        await db.commit()
    return updated


async def mark_pair_deep_unlocked(
    token: str,
    paid_by: int,
    deep_result: str,
) -> bool:
    """Store paid 99-Star deep pair analysis on an existing pair reading."""
    clean_token = token.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE pair_readings
            SET deep_result = ?, deep_paid_by = ?
            WHERE token = ?
            """,
            (deep_result, paid_by, clean_token),
        )
        updated = (cur.rowcount or 0) > 0
        await db.commit()
    return updated


def _gift_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "token": str(row[0]),
        "sender_id": int(row[1]),
        "sender_name": str(row[2]),
        "recipient_name": str(row[3]),
        "occasion": str(row[4]),
        "language": str(row[5] or "ru"),
        "card_name": str(row[6]),
        "card_file": str(row[7]),
        "message_text": str(row[8]),
        "bonus_spreads": int(row[9] or 0),
        "paid": bool(row[10]),
        "claimed_by": int(row[11]) if row[11] is not None else None,
        "claimed_at": int(row[12]) if row[12] is not None else None,
        "created_at": int(row[13] or 0),
    }


async def create_gift_card(
    *,
    token: str,
    sender_id: int,
    sender_name: str,
    recipient_name: str,
    occasion: str,
    language: str,
    card_name: str,
    card_file: str,
    message_text: str,
    bonus_spreads: int = 0,
    paid: int = 0,
) -> None:
    """Persist a free or paid gift card / gift certificate."""
    clean_token = token.strip().lower()
    norm_lang = normalize_lang_code(language) or "ru"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO gift_cards(
                token, sender_id, sender_name, recipient_name, occasion, language,
                card_name, card_file, message_text, bonus_spreads, paid
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_token,
                sender_id,
                sender_name,
                recipient_name,
                occasion,
                norm_lang,
                card_name,
                card_file,
                message_text,
                max(0, int(bonus_spreads)),
                1 if paid else 0,
            ),
        )
        await db.commit()


async def get_gift_card(token: str) -> dict[str, Any] | None:
    """Return a gift card record by token, or None."""
    if not isinstance(token, str) or not token.strip():
        return None
    clean_token = token.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT
                token, sender_id, sender_name, recipient_name, occasion, language,
                card_name, card_file, message_text, bonus_spreads, paid,
                claimed_by, claimed_at, created_at
            FROM gift_cards
            WHERE token = ?
            LIMIT 1
            """,
            (clean_token,),
        )
        row = await cur.fetchone()
    return _gift_row_to_dict(row) if row is not None else None


async def claim_gift_card(token: str, claimer_id: int) -> dict[str, Any] | None:
    """Atomically claim a gift card once for claimer_id (sender sees preview without claiming)."""
    if not isinstance(token, str) or not token.strip():
        return None
    clean_token = token.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            """
            SELECT
                token, sender_id, sender_name, recipient_name, occasion, language,
                card_name, card_file, message_text, bonus_spreads, paid,
                claimed_by, claimed_at, created_at
            FROM gift_cards
            WHERE token = ?
            LIMIT 1
            """,
            (clean_token,),
        )
        row = await cur.fetchone()
        if row is None:
            await db.commit()
            return None

        gift = _gift_row_to_dict(row)
        if int(gift["sender_id"]) == claimer_id:
            await db.commit()
            gift["is_sender"] = True
            gift["already_claimed"] = False
            gift["bonus_granted"] = 0
            return gift

        if gift["claimed_by"] is not None:
            await db.commit()
            gift["is_sender"] = False
            gift["already_claimed"] = True
            gift["bonus_granted"] = 0
            return gift

        upd = await db.execute(
            """
            UPDATE gift_cards
            SET claimed_by = ?, claimed_at = unixepoch()
            WHERE token = ? AND claimed_by IS NULL
            """,
            (claimer_id, clean_token),
        )
        claimed_now = (upd.rowcount or 0) > 0
        bonus = int(gift["bonus_spreads"] or 0) if claimed_now else 0
        if bonus > 0:
            await db.execute(
                "UPDATE users SET free_spreads = free_spreads + ? WHERE user_id = ?",
                (bonus, claimer_id),
            )
        await db.commit()

    gift["claimed_by"] = claimer_id if claimed_now else gift["claimed_by"]
    gift["is_sender"] = False
    gift["already_claimed"] = not claimed_now
    gift["bonus_granted"] = bonus
    return gift


async def save_pending_gift(user_id: int, recipient_name: str, occasion: str) -> None:
    """Persist sender's gift recipient & occasion while Stars certificate invoice is open."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO pending_gifts(user_id, recipient_name, occasion, updated_at)
            VALUES(?, ?, ?, unixepoch())
            ON CONFLICT(user_id) DO UPDATE SET
                recipient_name = excluded.recipient_name,
                occasion = excluded.occasion,
                updated_at = unixepoch()
            """,
            (user_id, recipient_name, occasion),
        )
        await db.commit()


async def get_pending_gift(user_id: int) -> tuple[str, str] | None:
    """Return pending (recipient_name, occasion) for user_id, or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT recipient_name, occasion FROM pending_gifts WHERE user_id = ? LIMIT 1",
            (user_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return (str(row[0]), str(row[1]))


async def clear_pending_gift(user_id: int) -> None:
    """Remove pending gift state after payment completes or cancels."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM pending_gifts WHERE user_id = ?", (user_id,))
        await db.commit()


async def save_card_checkin(
    user_id: int,
    execution_date: str,
    card_name: str,
    score: str,
) -> None:
    """Persist user's evening reflection score ('hit' / 'partial' / 'miss') for a date."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO card_checkins(user_id, execution_date, card_name, score)
            VALUES(?, ?, ?, ?)
            ON CONFLICT(user_id, execution_date) DO UPDATE SET
                card_name = excluded.card_name,
                score = excluded.score,
                created_at = unixepoch()
            """,
            (user_id, execution_date, card_name, score),
        )
        await db.commit()


async def get_card_checkin(user_id: int, execution_date: str) -> dict[str, Any] | None:
    """Fetch stored evening check-in for (user_id, execution_date), or None."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT user_id, execution_date, card_name, score, created_at
            FROM card_checkins
            WHERE user_id = ? AND execution_date = ?
            LIMIT 1
            """,
            (user_id, execution_date),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return {
        "user_id": int(row[0]),
        "execution_date": str(row[1]),
        "card_name": str(row[2]),
        "score": str(row[3]),
        "created_at": int(row[4] or 0),
    }


async def mark_evening_checkin_sent(user_id: int, local_date: str) -> None:
    """Record last_checkin_date on user_reminders to prevent duplicate evening pushes."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE user_reminders SET last_checkin_date = ?, updated_at = unixepoch() WHERE user_id = ?",
            (local_date, user_id),
        )
        await db.commit()


async def mark_reengage_sent(user_id: int, now_ts: int) -> None:
    """Record last_reengage_ts timestamp on user_reminders to enforce cooldown."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE user_reminders SET last_reengage_ts = ?, updated_at = unixepoch() WHERE user_id = ?",
            (int(now_ts), user_id),
        )
        await db.commit()


async def get_user_last_reading_ts(user_id: int) -> int:
    """Return latest Unix timestamp (seconds) of reading or analytics activity for user_id."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur1 = await db.execute(
            "SELECT COALESCE(MAX(created_at), 0) FROM readings WHERE user_id = ?",
            (user_id,),
        )
        r1 = await cur1.fetchone()
        max_read = int(r1[0] or 0) if r1 is not None else 0

        cur2 = await db.execute(
            "SELECT COALESCE(MAX(created_at), 0) FROM card_of_day_cache WHERE user_id = ?",
            (user_id,),
        )
        r2 = await cur2.fetchone()
        max_cache = int(r2[0] or 0) if r2 is not None else 0
    return max(max_read, max_cache)


async def get_recent_daily_cards(user_id: int, limit: int = 7) -> list[dict[str, Any]]:
    """Return up to `limit` distinct daily Card of the Day draws ordered oldest-to-newest."""
    cap = max(1, min(14, int(limit)))
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT execution_date, card_name, MAX(card_file) AS card_file
            FROM card_of_day_cache
            WHERE user_id = ?
            GROUP BY execution_date
            ORDER BY execution_date DESC
            LIMIT ?
            """,
            (user_id, cap),
        )
        rows = await cur.fetchall()
        if not rows:
            cur_r = await db.execute(
                """
                SELECT date(created_at, 'unixepoch') AS exec_date, cards
                FROM readings
                WHERE user_id = ? AND spread = 'card_of_the_day'
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, cap),
            )
            r_rows = await cur_r.fetchall()
            cards_list = [
                {
                    "execution_date": str(rr[0] or ""),
                    "card_name": str(rr[1] or ""),
                    "card_file": None,
                }
                for rr in r_rows
                if rr[1]
            ]
            cards_list.reverse()
            return cards_list

    items = [
        {
            "execution_date": str(row[0]),
            "card_name": str(row[1]),
            "card_file": str(row[2]) if row[2] else None,
        }
        for row in rows
    ]
    items.reverse()
    return items


async def get_cached_weekly_summary(
    user_id: int,
    week_key: str,
    language: str = "ru",
) -> tuple[str, str, list[str]] | None:
    """Return cached (archetype, summary_text, cards_list) for (user_id, week_key, language)."""
    norm_lang = normalize_lang_code(language) or "ru"
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT archetype, summary_text, cards_json
            FROM weekly_wrapped_cache
            WHERE user_id = ? AND week_key = ? AND language = ?
            LIMIT 1
            """,
            (user_id, week_key, norm_lang),
        )
        row = await cur.fetchone()
    if row is None:
        return None
    try:
        cards_list = [str(c) for c in json.loads(str(row[2] or "[]"))]
    except (ValueError, TypeError):
        cards_list = []
    return (str(row[0]), str(row[1]), cards_list)


async def save_weekly_summary_cache(
    *,
    user_id: int,
    week_key: str,
    language: str,
    archetype: str,
    summary_text: str,
    cards_list: list[str],
) -> None:
    """Cache weekly Tarot Wrapped synthesis for (user_id, week_key, language)."""
    norm_lang = normalize_lang_code(language) or "ru"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO weekly_wrapped_cache(
                user_id, week_key, language, archetype, summary_text, cards_json
            )
            VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, week_key, language) DO UPDATE SET
                archetype = excluded.archetype,
                summary_text = excluded.summary_text,
                cards_json = excluded.cards_json,
                created_at = unixepoch()
            """,
            (
                user_id,
                week_key,
                norm_lang,
                archetype,
                summary_text,
                json.dumps(list(cards_list)),
            ),
        )
        await db.commit()
