"""Runtime Stars pricing service (.env default + SQLite bot_settings override)."""

from __future__ import annotations

import logging

from bot import config as bot_config
from bot.database import delete_bot_setting, get_bot_setting, set_bot_setting

DEFAULT_SKU = "full_reading"
_SKU_DEFAULTS: dict[str, tuple[str, int]] = {
    DEFAULT_SKU: ("READING_PRICE_STARS", 69),
    "yes_no": ("YES_NO_PRICE_STARS", 29),
    "choice_ab": ("CHOICE_PRICE_STARS", 69),
    "love_deep": ("LOVE_DEEP_PRICE_STARS", 119),
    "pack_3": ("PACK_3_PRICE_STARS", 169),
    "pack_10": ("PACK_10_PRICE_STARS", 490),
    "followup": ("FOLLOWUP_PRICE_STARS", 25),
    "year_2027": ("YEAR_2027_PRICE_STARS", 199),
    "pair_deep": ("PAIR_DEEP_PRICE_STARS", 99),
    "gift_spread": ("GIFT_SPREAD_PRICE_STARS", 69),
}
SUPPORTED_SKUS: tuple[str, ...] = tuple(_SKU_DEFAULTS.keys())
MIN_PRICE_STARS = 1
MAX_PRICE_STARS = 10000
_SETTING_PREFIX = "price:"

_price_overrides: dict[str, int] = {}


def get_default_price(sku: str = DEFAULT_SKU) -> int:
    """Return configured base price in Stars from bot.config for the requested SKU."""
    if sku not in _SKU_DEFAULTS:
        raise ValueError(f"Unsupported SKU: {sku}")
    attr_name, fallback = _SKU_DEFAULTS[sku]
    raw = getattr(bot_config, attr_name, fallback)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return fallback
    return val if MIN_PRICE_STARS <= val <= MAX_PRICE_STARS else fallback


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
