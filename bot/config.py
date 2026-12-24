# bot/config.py
from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

load_dotenv()

# Telegram
TELEGRAM_TOKEN: str = os.getenv("TELEGRAM_TOKEN", "")
ADMIN_ID: int = int(os.getenv("ADMIN_ID", "0"))
SUPPORT_CONTACT: str = os.getenv("SUPPORT_CONTACT", "").strip()
# Канал для автопостинга сайта (seo-конвейер): бот должен быть его админом;
# хендлер post:ok в admin.py публикует туда одобренный черновик.
CHANNEL_ID: str = os.getenv("CHANNEL_ID", "").strip()

# LLM — LiteLLM model string (OpenRouter or any LiteLLM-compatible provider)
# Example: "openrouter/google/gemini-2.5-flash-lite"
LLM_MODEL: str = os.getenv("LLM_MODEL", "openrouter/google/gemini-2.5-flash-lite")

# Per-SKU model tiers (optional pins; empty = follow LLM_MODEL / runtime /setmodel).
# LITE — free & cheap SKUs: Card of the Day, Yes/No, clarifier, weekly, pair/gift teasers.
# PREMIUM — paid deep readings: Past•Present•Future, Choice A/B, Deep Love, pair deep, 2027.
LLM_MODEL_LITE: str = os.getenv("LLM_MODEL_LITE", "").strip()
LLM_MODEL_PREMIUM: str = os.getenv("LLM_MODEL_PREMIUM", "").strip()

# Tarot determinism salt — change to rotate card assignments across all users
DEFAULT_TAROT_SALT: str = "TAROT_GOVERNANCE_SALT_2026"
TAROT_SALT: str = os.getenv("TAROT_SALT", DEFAULT_TAROT_SALT)

# Optional Fernet encryption key for secrets persisted in SQLite (llm_providers.api_key).
# Generate via: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
DB_ENCRYPTION_KEY: str = os.getenv("DB_ENCRYPTION_KEY", "").strip()


def _int_env(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


# Pricing (Telegram Stars) — can be overridden live via SQLite + /setprice
READING_PRICE_STARS: int = _int_env("READING_PRICE_STARS", 69, minimum=1)
YES_NO_PRICE_STARS: int = _int_env("YES_NO_PRICE_STARS", 29, minimum=1)
CHOICE_PRICE_STARS: int = _int_env("CHOICE_PRICE_STARS", 69, minimum=1)
LOVE_DEEP_PRICE_STARS: int = _int_env("LOVE_DEEP_PRICE_STARS", 119, minimum=1)
PACK_3_PRICE_STARS: int = _int_env("PACK_3_PRICE_STARS", 169, minimum=1)
PACK_10_PRICE_STARS: int = _int_env("PACK_10_PRICE_STARS", 490, minimum=1)
FOLLOWUP_PRICE_STARS: int = _int_env("FOLLOWUP_PRICE_STARS", 25, minimum=1)
YEAR_2027_PRICE_STARS: int = _int_env("YEAR_2027_PRICE_STARS", 199, minimum=1)
PAIR_DEEP_PRICE_STARS: int = _int_env("PAIR_DEEP_PRICE_STARS", 99, minimum=1)
GIFT_SPREAD_PRICE_STARS: int = _int_env("GIFT_SPREAD_PRICE_STARS", 69, minimum=1)

# Retention (Daily opt-in reminders & streak bonus)
REMINDER_ENABLED: bool = os.getenv("REMINDER_ENABLED", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
REMINDER_POLL_SECONDS: int = _int_env("REMINDER_POLL_SECONDS", 60, minimum=10)
STREAK_REWARD_DAYS: int = _int_env("STREAK_REWARD_DAYS", 7, minimum=2)
EVENING_CHECKIN_HOUR: int = min(23, _int_env("EVENING_CHECKIN_HOUR", 21, minimum=0))
REENGAGE_AFTER_HOURS: int = _int_env("REENGAGE_AFTER_HOURS", 48, minimum=1)
VALUE_FIRST_TEASER_ENABLED: bool = os.getenv(
    "VALUE_FIRST_TEASER_ENABLED", "true"
).strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Production hardening (per-user LLM rate limiting & rotating log file)
LLM_RATE_LIMIT_MAX: int = _int_env("LLM_RATE_LIMIT_MAX", 5, minimum=1)
LLM_RATE_LIMIT_WINDOW_SECONDS: int = _int_env("LLM_RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1)
# Inline mode throttle: inline queries are public (any chat can summon the bot),
# so they get their own pool, separate from the expensive LLM flows.
INLINE_RATE_LIMIT_MAX: int = _int_env("INLINE_RATE_LIMIT_MAX", 20, minimum=1)
INLINE_RATE_LIMIT_WINDOW_SECONDS: int = _int_env("INLINE_RATE_LIMIT_WINDOW_SECONDS", 60, minimum=1)
LOG_FILE: str = os.getenv("LOG_FILE", "bot.log").strip() or "bot.log"
LOG_MAX_BYTES: int = _int_env("LOG_MAX_BYTES", 5 * 1024 * 1024, minimum=65536)
LOG_BACKUP_COUNT: int = _int_env("LOG_BACKUP_COUNT", 3, minimum=1)
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO"

# DB
default_db = "/app/data/tarot.db" if os.path.isdir("/app/data") else "data/tarot.db"
DB_PATH: str = os.getenv("DB_PATH", default_db)

# Validation — skip when running under pytest
if not TELEGRAM_TOKEN and "pytest" not in sys.modules:
    raise ValueError("TELEGRAM_TOKEN not found in .env")

# Multi-provider LLM configuration (initial .env seed; runtime overrides stored in SQLite)
OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "") or os.getenv("GOOGLE_API_KEY", "")
CEREBRAS_API_KEY: str = os.getenv("CEREBRAS_API_KEY", "")
ZAI_API_KEY: str = os.getenv("ZAI_API_KEY", "")

LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.7"))
LLM_MAX_TOKENS: int = int(os.getenv("LLM_MAX_TOKENS", "2048"))
LLM_TIMEOUT: float = float(os.getenv("LLM_TIMEOUT", "45.0"))

# LLM health monitor: probe = real 1-token completion on each provider's active model.
LLM_HEALTH_INTERVAL: float = float(os.getenv("LLM_HEALTH_INTERVAL", "600"))  # sec, 0 = off
LLM_HEALTH_PROBE: bool = os.getenv("LLM_HEALTH_PROBE", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
LLM_AUTO_MODEL_FAILOVER: bool = os.getenv("LLM_AUTO_MODEL_FAILOVER", "true").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
LLM_HEALTH_FAIL_THRESHOLD: int = _int_env("LLM_HEALTH_FAIL_THRESHOLD", 2, minimum=1)
LLM_HEALTH_ALERT_COOLDOWN: int = _int_env("LLM_HEALTH_ALERT_COOLDOWN", 3600, minimum=60)

# Legacy compatibility flag
USE_OPENROUTER: bool = os.getenv("USE_OPENROUTER", "true").lower() == "true"

# Migration notice: point users of THIS bot to its successor (handlers/migration.py).
# MIGRATION_ENABLED=true turns the old bot into a tombstone — every non-admin
# message/callback gets the migration notice with a button to MIGRATION_NEW_BOT;
# /announce_migration broadcasts the notice to all users.
MIGRATION_ENABLED: bool = os.getenv("MIGRATION_ENABLED", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
MIGRATION_NEW_BOT: str = (
    os.getenv("MIGRATION_NEW_BOT", "@destiny_oracle_bot").strip() or "@destiny_oracle_bot"
)
# Deep link is t.me/<new_bot>?start=src_<MIGRATION_LINK_TAG> — the tag shows up
# in the new bot's /sources attribution funnel, so migration uptake is measurable.
MIGRATION_LINK_TAG: str = os.getenv("MIGRATION_LINK_TAG", "migration").strip() or "migration"
MIGRATION_NOTICE_COOLDOWN_HOURS: float = float(
    os.getenv("MIGRATION_NOTICE_COOLDOWN_HOURS", "12") or "12"
)
