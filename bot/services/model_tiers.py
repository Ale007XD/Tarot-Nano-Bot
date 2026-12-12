"""Per-SKU LLM model tiers: cheap models for light content, strong models for paid readings.

Semantics:
- `LLM_MODEL_LITE` — pinned model for free/cheap SKUs (Card of the Day, Yes/No, clarifier,
  weekly synthesis, pair/gift teasers). Empty → callers fall back to their default model
  (`LLM_MODEL` / runtime `/setmodel`), preserving legacy behavior.
- `LLM_MODEL_PREMIUM` — pinned model for paid deep readings (full 3-card, Choice A/B,
  Deep Love, pair deep, 2027 forecast). Empty → same fallback.

A pinned model string must carry a LiteLLM provider prefix (e.g. `openrouter/<model>`);
for other providers the client automatically falls back to its active model, so
cross-provider failover keeps working.
"""

from __future__ import annotations

from bot import config as bot_config
from bot.services.spreads import (
    SPREAD_CARD_OF_DAY,
    SPREAD_CHOICE,
    SPREAD_CLASSIC,
    SPREAD_FOLLOWUP,
    SPREAD_LOVE_DEEP,
    SPREAD_PAIR,
    SPREAD_PAIR_DEEP,
    SPREAD_WEEKLY,
    SPREAD_YEAR_2027,
    SPREAD_YES_NO,
)

TIER_LITE = "lite"
TIER_PREMIUM = "premium"

# Light, free or cheap SKUs → LITE; paid deep readings → PREMIUM; unknown → PREMIUM (safer).
_TIER_BY_SPREAD: dict[str, str] = {
    SPREAD_CARD_OF_DAY: TIER_LITE,
    SPREAD_YES_NO: TIER_LITE,
    SPREAD_FOLLOWUP: TIER_LITE,
    SPREAD_WEEKLY: TIER_LITE,
    SPREAD_PAIR: TIER_LITE,
    SPREAD_CLASSIC: TIER_PREMIUM,
    SPREAD_CHOICE: TIER_PREMIUM,
    SPREAD_LOVE_DEEP: TIER_PREMIUM,
    SPREAD_PAIR_DEEP: TIER_PREMIUM,
    SPREAD_YEAR_2027: TIER_PREMIUM,
}


def tier_for_sku(spread_key: str | None) -> str:
    """Return the model tier for a spread key (unknown keys map to PREMIUM)."""
    return _TIER_BY_SPREAD.get(spread_key or "", TIER_PREMIUM)


def model_for_tier(tier: str, default: str | None = None) -> str | None:
    """Resolve the model string for a tier; empty tier pins fall back to `default`.

    `default` is what the caller would have passed before tiers existed
    (typically `LLM_MODEL` or None → provider's runtime active model).
    """
    if tier == TIER_LITE:
        pinned = str(getattr(bot_config, "LLM_MODEL_LITE", "") or "").strip()
    else:
        pinned = str(getattr(bot_config, "LLM_MODEL_PREMIUM", "") or "").strip()
    if pinned:
        return pinned
    if default is not None:
        return default
    return str(getattr(bot_config, "LLM_MODEL", "") or "").strip() or None


def model_for_sku(spread_key: str | None, default: str | None = None) -> str | None:
    """Resolve the model string for a spread key (SKU) with legacy `default` fallback."""
    return model_for_tier(tier_for_sku(spread_key), default=default)
