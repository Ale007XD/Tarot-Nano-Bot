"""Runtime Stars pricing service (.env default + SQLite bot_settings override)."""

from __future__ import annotations

import logging

from bot import config as bot_config
from bot.database import delete_bot_setting, get_bot_setting, set_bot_setting

DEFAULT_SKU = "full_reading"
SUPPORTED_SKUS: tuple[str, ...] = (DEFAULT_SKU,)
MIN_PRICE_STARS = 1
MAX_PRICE_STARS = 10000
_SETTING_PREFIX = "price:"

_price_overrides: dict[str, int] = {}


def get_default_price(sku: str = DEFAULT_SKU) -> int:
    """Return configured base price in Stars from bot.config (fallback 69)."""
    if sku != DEFAULT_SKU:
        raise ValueError(f"Unsupported SKU: {sku}")
    raw = getattr(bot_config, "READING_PRICE_STARS", 69)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return 69
    return val if MIN_PRICE_STARS <= val <= MAX_PRICE_STARS else 69


def get_price_stars(sku: str = DEFAULT_SKU) -> int:
    """Return active price in Stars (live DB override if set, else .env default)."""
    if sku in _price_overrides:
        return _price_overrides[sku]
    return get_default_price(sku)


def has_price_override(sku: str = DEFAULT_SKU) -> bool:
    """Return True if a live DB/runtime override is currently active for sku."""
    return sku in _price_overrides


def clear_price_cache() -> None:
    """Clear in-memory runtime price overrides (for tests/reset)."""
    _price_overrides.clear()


async def load_prices_from_db() -> dict[str, int]:
    """Load persisted Stars prices from SQLite bot_settings into memory."""
    for sku in SUPPORTED_SKUS:
        try:
            raw = await get_bot_setting(f"{_SETTING_PREFIX}{sku}")
        except Exception as e:
            logging.debug(f"[pricing] load skipped for {sku}: {e}")
            continue

        if raw is None:
            _price_overrides.pop(sku, None)
            continue

        try:
            val = int(raw.strip())
        except ValueError:
            logging.warning(f"[pricing] ignoring invalid stored price for {sku}: {raw!r}")
            continue

        if MIN_PRICE_STARS <= val <= MAX_PRICE_STARS:
            _price_overrides[sku] = val

    return {sku: get_price_stars(sku) for sku in SUPPORTED_SKUS}


async def set_price_stars(
    amount: int,
    sku: str = DEFAULT_SKU,
    *,
    persist: bool = True,
) -> int:
    """Update active Stars price and optionally persist in SQLite bot_settings."""
    if sku not in SUPPORTED_SKUS:
        raise ValueError(f"Unsupported SKU: {sku}")
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise ValueError("Price must be an integer")
    if not (MIN_PRICE_STARS <= amount <= MAX_PRICE_STARS):
        raise ValueError(f"Price must be between {MIN_PRICE_STARS} and {MAX_PRICE_STARS}")

    _price_overrides[sku] = amount
    if persist:
        await set_bot_setting(f"{_SETTING_PREFIX}{sku}", str(amount))
    return amount


async def reset_price_stars(
    sku: str = DEFAULT_SKU,
    *,
    persist: bool = True,
) -> int:
    """Remove persisted override and revert active price to .env default."""
    if sku not in SUPPORTED_SKUS:
        raise ValueError(f"Unsupported SKU: {sku}")

    _price_overrides.pop(sku, None)
    if persist:
        await delete_bot_setting(f"{_SETTING_PREFIX}{sku}")
    return get_default_price(sku)
