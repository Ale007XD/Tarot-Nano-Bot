"""Scene and meaning notes for the drawn cards, injected into the reading prompts."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

_NOTES_PATH = Path(__file__).resolve().parent.parent / "content" / "card_notes.json"
_REVERSED = " (Reversed)"
_HEADER = (
    "Card notes (for the cards listed here, take imagery details only from these notes; "
    "do not add figures, objects or gestures that are not described):"
)


@lru_cache(maxsize=1)
def _load() -> dict[str, dict[str, str]]:
    cards: dict[str, dict[str, str]] = json.loads(_NOTES_PATH.read_text(encoding="utf-8"))["cards"]
    return cards


def build_card_notes(cards: Iterable[str]) -> str:
    """Return a prompt block for `cards`, or "" when none of them has notes.

    The block carries its own instruction and surrounding newlines: with "" the prompts
    render exactly as before, with no dangling header.
    """
    lines: list[str] = []
    for card in cards:
        name = card.removesuffix(_REVERSED)
        note = _load().get(name)
        if note is None:
            logger.warning("No card notes for %s", name)
            continue
        side = "reversed" if card.endswith(_REVERSED) else "upright"
        lines.append(f"- {card}. Scene: {note['scene']} Meaning: {note[side]}.")
    if not lines:
        return ""
    return "\n".join(["", _HEADER, *lines, ""])
