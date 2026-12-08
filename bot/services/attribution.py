"""Traffic attribution payload parser and campaign link builder."""

from __future__ import annotations

import re
from dataclasses import dataclass

SOURCE_ORGANIC = "organic"
SOURCE_REFERRAL = "referral"
RESERVED_SOURCES: frozenset[str] = frozenset({SOURCE_ORGANIC, SOURCE_REFERRAL})
MAX_SOURCE_LEN = 48

_DISALLOWED_TAG_RE = re.compile(r"[^a-z0-9_-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


@dataclass(frozen=True)
class ParsedStartPayload:
    """Normalized attribution data parsed from a Telegram /start command."""

    source: str
    referrer_id: int | None
    raw_arg: str | None = None


def normalize_source_tag(raw: str | None) -> str | None:
    """Normalize a source/campaign tag (strips optional src_/utm_ prefix).

    Returns lowercase `[a-z0-9_-]` tag capped at MAX_SOURCE_LEN, or None if empty.
    """
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    if cleaned.startswith(("src_", "utm_")):
        cleaned = cleaned[4:]
    cleaned = _DISALLOWED_TAG_RE.sub("_", cleaned)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).strip("_-")
    if len(cleaned) > MAX_SOURCE_LEN:
        cleaned = cleaned[:MAX_SOURCE_LEN].rstrip("_-")
    return cleaned or None


def parse_start_payload(text: str | None, current_user_id: int) -> ParsedStartPayload:
    """Parse `/start [ref_<uid> | src_<tag> | utm_<tag>]`, rejecting self-referrals."""
    if not text or not isinstance(text, str):
        return ParsedStartPayload(source=SOURCE_ORGANIC, referrer_id=None, raw_arg=None)

    parts = text.split()
    if len(parts) <= 1:
        return ParsedStartPayload(source=SOURCE_ORGANIC, referrer_id=None, raw_arg=None)

    raw_arg = parts[1].strip()
    lower_arg = raw_arg.lower()

    if lower_arg.startswith("ref_"):
        try:
            ref_id = int(raw_arg[4:])
        except ValueError:
            return ParsedStartPayload(source=SOURCE_ORGANIC, referrer_id=None, raw_arg=raw_arg)
        if ref_id <= 0 or ref_id == current_user_id:
            return ParsedStartPayload(source=SOURCE_ORGANIC, referrer_id=None, raw_arg=raw_arg)
        return ParsedStartPayload(source=SOURCE_REFERRAL, referrer_id=ref_id, raw_arg=raw_arg)

    if lower_arg.startswith(("src_", "utm_")):
        tag = normalize_source_tag(raw_arg)
        if tag:
            return ParsedStartPayload(source=tag, referrer_id=None, raw_arg=raw_arg)

    return ParsedStartPayload(source=SOURCE_ORGANIC, referrer_id=None, raw_arg=raw_arg)


def build_source_link(bot_username: str, raw_tag: str) -> tuple[str, str] | None:
    """Build a Telegram `?start=src_<tag>` attribution link for campaigns.

    Returns `(normalized_tag, url)` or None if the tag is empty or reserved.
    """
    tag = normalize_source_tag(raw_tag)
    if not tag or tag in RESERVED_SOURCES:
        return None
    uname = bot_username.strip().lstrip("@")
    if not uname:
        return None
    return tag, f"https://t.me/{uname}?start=src_{tag}"
