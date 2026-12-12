"""7-Day Weekly Tarot Wrapped archetype calculation & synthesis service."""

from __future__ import annotations

import datetime
import logging
from collections import Counter
from typing import Any

from bot.services.llm_client import Message, llm_client
from bot.services.model_tiers import model_for_sku
from bot.services.prompt_style import clean_llm_output, sections_block, system_prompt
from bot.services.seasonal_viral import MAJOR_ARCANA_RU
from bot.services.spreads import SPREAD_WEEKLY
from bot.services.tarot_prompts import language_instruction, normalize_lang
from bot.tools.tarot_tools import CARD_FILES, FULL_DECK, MAJOR_ARCANA

MIN_WEEKLY_CARDS = 3
MAX_WEEKLY_CARDS = 7

_MAJOR_INDEX: dict[str, int] = {name.lower(): idx for idx, name in enumerate(MAJOR_ARCANA)}
_DECK_INDEX: dict[str, int] = {name.lower(): idx for idx, name in enumerate(FULL_DECK)}

__all__ = [
    "MAX_WEEKLY_CARDS",
    "MIN_WEEKLY_CARDS",
    "current_iso_week_key",
    "generate_weekly_wrapped_text",
    "pick_dominant_archetype",
]


def current_iso_week_key(ref_date: datetime.date | None = None) -> str:
    """Return canonical ISO week string like '2026-W50' for caching."""
    target = ref_date if ref_date is not None else datetime.date.today()
    iso_year, iso_week, _ = target.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def _clean_base_card_name(raw_name: str) -> str:
    return raw_name.strip().removesuffix(" (Reversed)").strip()


def pick_dominant_archetype(
    cards: list[dict[str, Any]],
    lang: str = "ru",
) -> tuple[str, str | None]:
    """Choose the dominant Major Arcana (or fallback to most frequent/latest card) for Wrapped."""
    norm = normalize_lang(lang)
    if not cards:
        fallback = MAJOR_ARCANA_RU[17] if norm == "ru" else MAJOR_ARCANA[17]
        return fallback, CARD_FILES[17]

    cleaned_entries: list[tuple[str, str | None]] = []
    major_counts: Counter[int] = Counter()
    all_counts: Counter[str] = Counter()

    for row in cards:
        base = _clean_base_card_name(str(row.get("card_name") or ""))
        cfile_raw = row.get("card_file")
        cfile = str(cfile_raw) if isinstance(cfile_raw, str) and cfile_raw else None
        if not base:
            continue
        cleaned_entries.append((base, cfile))
        all_counts[base] += 1
        m_idx = _MAJOR_INDEX.get(base.lower())
        if m_idx is not None:
            major_counts[m_idx] += 1

    if major_counts:
        top_major_idx, _ = major_counts.most_common(1)[0]
        label = MAJOR_ARCANA_RU[top_major_idx] if norm == "ru" else MAJOR_ARCANA[top_major_idx]
        return label, CARD_FILES[top_major_idx]

    if cleaned_entries:
        top_name, _ = all_counts.most_common(1)[0]
        matched_file: str | None = None
        deck_idx = _DECK_INDEX.get(top_name.lower())
        if deck_idx is not None:
            matched_file = CARD_FILES[deck_idx]
        else:
            for name, cfile in reversed(cleaned_entries):
                if name == top_name and cfile:
                    matched_file = cfile
                    break
        return top_name, matched_file

    fallback = MAJOR_ARCANA_RU[0] if norm == "ru" else MAJOR_ARCANA[0]
    return fallback, CARD_FILES[0]


async def generate_weekly_wrapped_text(
    *,
    cards: list[dict[str, Any]],
    archetype: str,
    language: str = "ru",
) -> str:
    """Synthesize up to 7 recent daily cards into a Spotify-Wrapped-style weekly summary."""
    norm = normalize_lang(language)
    timeline_lines = [
        f"• {row.get('execution_date', '')}: {row.get('card_name', '')}"
        for row in cards[:MAX_WEEKLY_CARDS]
    ]
    timeline_text = "\n".join(timeline_lines)
    prompt = (
        "Create a weekly 'Tarot Wrapped'.\n"
        f"Dominant Archetype of the Week: {archetype}\n"
        f"Drawn Daily Cards ({len(timeline_lines)}):\n{timeline_text}\n\n"
        "Write a vivid, cohesive ~160-230 word weekly synthesis:\n"
        f"{sections_block('weekly', norm)}\n\n"
        f"Respond strictly in {language_instruction(norm)}."
    )
    try:
        resp = await llm_client.chat_with_fallback(
            model=model_for_sku(SPREAD_WEEKLY),
            messages=[
                Message(role="system", content=system_prompt(norm)),
                Message(role="user", content=prompt),
            ],
        )
        cleaned = clean_llm_output(resp.content)
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[weekly] wrapped fallback: {exc}")

    if norm == "ru":
        return (
            f"✨ Главный вектор недели задаёт архетип {archetype}: последние карты "
            "последовательно возвращали ваше внимание к осознанным границам и честному темпу.\n\n"
            "🪞 Скрытый паттерн: меньше спешки в решениях — больше опоры на факты и внутреннее спокойствие.\n\n"
            "🧭 Фокус следующей недели: закрепите одну привычку или решение, которое принесло ясность."
        )
    return (
        f"✨ Your week centered around {archetype}: the sequence highlights steady clarity "
        "and deliberate pacing.\n\n"
        "🪞 Hidden Pattern: choosing grounded consistency over rushed reactions.\n\n"
        "🧭 Next-Week Focus: carry forward the one boundary or priority that served you best."
    )
