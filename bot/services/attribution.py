"""Traffic attribution payload parser and campaign link builder."""

from __future__ import annotations

import re
from dataclasses import dataclass

SOURCE_ORGANIC = "organic"
SOURCE_REFERRAL = "referral"
SOURCE_MINIAPP = "miniapp"
SOURCE_TG_AFFILIATE = "tg_affiliate"
SOURCE_SHARE_VIEW = "share_view"
SOURCE_PAIR = "pair"
SOURCE_GIFT = "gift"
RESERVED_SOURCES: frozenset[str] = frozenset(
    {
        SOURCE_ORGANIC,
        SOURCE_REFERRAL,
        SOURCE_MINIAPP,
        SOURCE_TG_AFFILIATE,
        SOURCE_SHARE_VIEW,
        SOURCE_PAIR,
        SOURCE_GIFT,
    }
)
MAX_SOURCE_LEN = 48
MAX_REF_SOURCE_LEN = 64

_DISALLOWED_TAG_RE = re.compile(r"[^a-z0-9_-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")
_DISALLOWED_REF_SOURCE_RE = re.compile(r"[^A-Za-z0-9_-]+")
_PICK_ARG_RE = re.compile(r"^pick_([123])(?:_([A-Za-z0-9_-]{1,40}))?$", re.IGNORECASE)
_VIEW_ARG_RE = re.compile(r"^view_([0-9a-fA-F]{8,64})$")
_PAIR_ARG_RE = re.compile(r"^pair_([0-9a-fA-F]{8,24})$")
_GIFT_ARG_RE = re.compile(r"^gift_([0-9a-fA-F]{8,24})$")


@dataclass(frozen=True)
class ParsedStartPayload:
    """Normalized attribution data parsed from a Telegram /start command."""

    source: str
    referrer_id: int | None
    raw_arg: str | None = None
    ref_source: str | None = None
    pick_slot: int | None = None
    pick_campaign: str | None = None
    view_hash: str | None = None
    pair_token: str | None = None
    gift_token: str | None = None


def sanitize_ref_source(raw: str | None) -> str | None:
    """Sanitize a first-touch /start or Mini App referral payload.

    Trims whitespace, keeps only `[A-Za-z0-9_-]`, caps at 64 chars, and
    preserves case as well as prefixes like `_tgr_` and `miniapp`. Returns
    None when nothing remains after sanitization.
    """
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _DISALLOWED_REF_SOURCE_RE.sub("", raw.strip())[:MAX_REF_SOURCE_LEN]
    return cleaned or None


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


def parse_start_args(args: str | None, current_user_id: int) -> ParsedStartPayload:
    """Parse `/start` args (`ref_`, `src_`, `utm_`, `_tgr_`, `miniapp`, `pick_`, `view_`)."""
    if not args or not isinstance(args, str):
        return ParsedStartPayload(
            source=SOURCE_ORGANIC,
            referrer_id=None,
            raw_arg=None,
            ref_source=None,
        )

    parts = args.strip().split()
    if not parts:
        return ParsedStartPayload(
            source=SOURCE_ORGANIC,
            referrer_id=None,
            raw_arg=None,
            ref_source=None,
        )

    raw_arg = parts[0].strip()
    ref_source = sanitize_ref_source(raw_arg)
    lower_arg = raw_arg.lower()

    if lower_arg.startswith("ref_"):
        try:
            ref_id = int(raw_arg[4:])
        except ValueError:
            return ParsedStartPayload(
                source=SOURCE_ORGANIC,
                referrer_id=None,
                raw_arg=raw_arg,
                ref_source=ref_source,
            )
        if ref_id <= 0 or ref_id == current_user_id:
            return ParsedStartPayload(
                source=SOURCE_ORGANIC,
                referrer_id=None,
                raw_arg=raw_arg,
                ref_source=ref_source,
            )
        return ParsedStartPayload(
            source=SOURCE_REFERRAL,
            referrer_id=ref_id,
            raw_arg=raw_arg,
            ref_source=ref_source,
        )

    pick_match = _PICK_ARG_RE.match(raw_arg)
    if pick_match is not None:
        slot = int(pick_match.group(1))
        raw_campaign = pick_match.group(2)
        campaign = normalize_source_tag(raw_campaign) or "general"
        src = normalize_source_tag(f"pick_{campaign}") or "pick"
        return ParsedStartPayload(
            source=src,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
            pick_slot=slot,
            pick_campaign=campaign,
        )

    view_match = _VIEW_ARG_RE.match(raw_arg)
    if view_match is not None:
        return ParsedStartPayload(
            source=SOURCE_SHARE_VIEW,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
            view_hash=view_match.group(1).lower(),
        )

    pair_match = _PAIR_ARG_RE.match(raw_arg)
    if pair_match is not None:
        return ParsedStartPayload(
            source=SOURCE_PAIR,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
            pair_token=pair_match.group(1).lower(),
        )

    gift_match = _GIFT_ARG_RE.match(raw_arg)
    if gift_match is not None:
        return ParsedStartPayload(
            source=SOURCE_GIFT,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
            gift_token=gift_match.group(1).lower(),
        )

    if lower_arg.startswith("_tgr_") and ref_source is not None:
        return ParsedStartPayload(
            source=SOURCE_TG_AFFILIATE,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
        )

    if lower_arg == SOURCE_MINIAPP and ref_source is not None:
        return ParsedStartPayload(
            source=SOURCE_MINIAPP,
            referrer_id=None,
            raw_arg=raw_arg,
            ref_source=ref_source,
        )

    if lower_arg.startswith(("src_", "utm_")):
        tag = normalize_source_tag(raw_arg)
        if tag:
            return ParsedStartPayload(
                source=tag,
                referrer_id=None,
                raw_arg=raw_arg,
                ref_source=ref_source,
            )

    return ParsedStartPayload(
        source=SOURCE_ORGANIC,
        referrer_id=None,
        raw_arg=raw_arg,
        ref_source=ref_source,
    )


def parse_start_payload(text: str | None, current_user_id: int) -> ParsedStartPayload:
    """Parse `/start [payload]` from full message text, rejecting self-referrals."""
    if not text or not isinstance(text, str):
        return parse_start_args(None, current_user_id)

    parts = text.split(maxsplit=1)
    if len(parts) <= 1:
        return parse_start_args(None, current_user_id)

    return parse_start_args(parts[1], current_user_id)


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


def build_pick_links(
    bot_username: str,
    raw_tag: str,
) -> tuple[str, list[tuple[int, str]]] | None:
    """Build 3 interactive deep links (`pick_1_<tag>` .. `pick_3_<tag>`) for channels."""
    tag = normalize_source_tag(raw_tag)
    if not tag or tag in RESERVED_SOURCES:
        return None
    safe_campaign = tag[:40].rstrip("_-")
    if not safe_campaign:
        return None
    uname = bot_username.strip().lstrip("@")
    if not uname:
        return None
    links = [
        (slot, f"https://t.me/{uname}?start=pick_{slot}_{safe_campaign}") for slot in (1, 2, 3)
    ]
    return safe_campaign, links


def build_view_link(bot_username: str, trace_hash: str | None) -> str | None:
    """Build public reading verification preview URL (`?start=view_<hash8>`)."""
    if not trace_hash or not isinstance(trace_hash, str):
        return None
    cleaned = trace_hash.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8,64}", cleaned):
        return None
    uname = bot_username.strip().lstrip("@")
    if not uname:
        return None
    return f"https://t.me/{uname}?start=view_{cleaned[:8]}"


def build_pair_link(bot_username: str, token: str | None) -> str | None:
    """Build dual-player pair reading invite URL (`?start=pair_<token>`)."""
    if not token or not isinstance(token, str):
        return None
    cleaned = token.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8,24}", cleaned):
        return None
    uname = bot_username.strip().lstrip("@")
    if not uname:
        return None
    return f"https://t.me/{uname}?start=pair_{cleaned}"


def build_gift_link(bot_username: str, token: str | None) -> str | None:
    """Build gift card / gift certificate URL (`?start=gift_<token>`)."""
    if not token or not isinstance(token, str):
        return None
    cleaned = token.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8,24}", cleaned):
        return None
    uname = bot_username.strip().lstrip("@")
    if not uname:
        return None
    return f"https://t.me/{uname}?start=gift_{cleaned}"
