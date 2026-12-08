"""Promo code normalization and validation bounds."""

from __future__ import annotations

import re

MIN_PROMO_CREDITS = 1
MAX_PROMO_CREDITS = 100
MIN_PROMO_USES = 1
MAX_PROMO_USES = 100000
MAX_PROMO_DAYS = 3650

_PROMO_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,31}$")


def normalize_promo_code(raw: str | None) -> str | None:
    """Normalize raw promo code string (strip, drop leading '#', uppercase) or return None."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lstrip("#").strip().upper()
    if _PROMO_CODE_RE.fullmatch(cleaned) is None:
        return None
    return cleaned
