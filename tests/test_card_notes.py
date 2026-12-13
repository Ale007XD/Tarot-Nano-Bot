from __future__ import annotations

from bot.services.card_notes import _load, build_card_notes
from bot.tools.tarot_tools import FULL_DECK, draw_custom_spread


def test_upright_and_reversed_use_matching_meaning() -> None:
    note = _load()["The Tower"]
    assert note["upright"] in build_card_notes(["The Tower"])
    reversed_block = build_card_notes(["The Tower (Reversed)"])
    assert note["reversed"] in reversed_block
    assert note["upright"] not in reversed_block


def test_full_deck_coverage_and_unknown_card_yields_empty_block() -> None:
    assert set(FULL_DECK) == set(_load())
    assert build_card_notes(["The Nonexistent Card"]) == ""


def test_corpus_is_well_formed() -> None:
    for name, note in _load().items():
        assert name in FULL_DECK
        assert set(note) == {"scene", "upright", "reversed"}
        assert all(value and "$" not in value for value in note.values())


def test_draw_tool_exposes_notes_separately_from_history_text() -> None:
    result = draw_custom_spread(spread_type="past_present_future")
    assert "card_notes" in result
    assert "Scene:" not in str(result["cards_text"])
