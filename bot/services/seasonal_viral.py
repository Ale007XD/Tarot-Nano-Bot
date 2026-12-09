"""Seasonal 'My 2027 Arcana', 4-sphere 2027 forecast, and channel Pick-a-Card 1-2-3 helpers."""

from __future__ import annotations

import datetime
import hashlib
import logging
import random
import re
from typing import Any

from bot import config as bot_config
from bot.services.llm_client import Message, llm_client
from bot.services.tarot_prompts import language_instruction, normalize_lang
from bot.tools.tarot_tools import CARD_FILES, FULL_DECK, MAJOR_ARCANA

YEAR_2027_SKU = "year_2027"
ARCANA_YEAR = 2027

MAJOR_ARCANA_RU: tuple[str, ...] = (
    "Шут (0)",
    "Маг (I)",
    "Верховная Жрица (II)",
    "Императрица (III)",
    "Император (IV)",
    "Иерофант (V)",
    "Влюблённые (VI)",
    "Колесница (VII)",
    "Сила (VIII)",
    "Отшельник (IX)",
    "Колесо Фортуны (X)",
    "Справедливость (XI)",
    "Повешенный (XII)",
    "Смерть (XIII)",
    "Умеренность (XIV)",
    "Дьявол (XV)",
    "Башня (XVI)",
    "Звезда (XVII)",
    "Луна (XVIII)",
    "Солнце (XIX)",
    "Суд (XX)",
    "Мир (XXI)",
)

assert len(MAJOR_ARCANA_RU) == len(MAJOR_ARCANA) == 22  # noqa: S101

YEAR_2027_SPHERES_EN: tuple[str, ...] = (
    "Love & Relationships",
    "Career & Money",
    "Inner Growth",
    "Turning Point of 2027",
)
YEAR_2027_SPHERES_RU: tuple[str, ...] = (
    "Любовь и отношения",
    "Карьера и деньги",
    "Внутренний рост",
    "Главный поворот 2027 года",
)

_DOB_RE = re.compile(r"^\s*(\d{1,2})[./\-\s](\d{1,2})(?:[./\-\s]\d{2,4})?\s*$")

__all__ = [
    "ARCANA_YEAR",
    "MAJOR_ARCANA_RU",
    "YEAR_2027_SKU",
    "YEAR_2027_SPHERES_EN",
    "YEAR_2027_SPHERES_RU",
    "draw_arcana_2027",
    "draw_pick_card",
    "draw_year_2027_spread",
    "format_dob_mmdd",
    "generate_arcana_2027_teaser",
    "generate_pick_card_insight",
    "generate_year_2027_forecast",
    "parse_birth_day_month",
    "parse_year_2027_dob",
]


def parse_birth_day_month(raw: str | None) -> tuple[int, int] | None:
    """Parse DD.MM (discarding optional year for privacy) and validate calendar day/month."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    match = _DOB_RE.match(raw)
    if match is None:
        return None
    day = int(match.group(1))
    month = int(match.group(2))
    try:
        # Validate against leap year 2024 so Feb 29 is accepted cleanly
        datetime.date(2024, month, day)
    except ValueError:
        return None
    return (day, month)


def format_dob_mmdd(day: int, month: int) -> str:
    """Format validated (day, month) as canonical DD.MM."""
    return f"{day:02d}.{month:02d}"


def parse_year_2027_dob(execution_id: str | None) -> str | None:
    """Extract canonical DD.MM from 'year2027:<dd.mm>:<ts>' payment execution_id."""
    if not isinstance(execution_id, str):
        return None
    parts = execution_id.strip().split(":")
    if len(parts) != 3 or parts[0] != "year2027":
        return None
    parsed = parse_birth_day_month(parts[1])
    if parsed is None:
        return None
    return format_dob_mmdd(parsed[0], parsed[1])


def draw_arcana_2027(
    dob_mmdd: str,
    *,
    salt: str | None = None,
    lang: str = "ru",
) -> dict[str, Any]:
    """Deterministically map DD.MM -> personal 2027 Major Arcana via SHA-256."""
    parsed = parse_birth_day_month(dob_mmdd)
    canonical = format_dob_mmdd(*parsed) if parsed is not None else dob_mmdd.strip()[:10]
    resolved_salt = salt if salt is not None else bot_config.TAROT_SALT
    payload = f"{canonical}:{ARCANA_YEAR}:{resolved_salt}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    arcana_idx = int(digest, 16) % len(MAJOR_ARCANA)
    card_en = MAJOR_ARCANA[arcana_idx]
    card_ru = MAJOR_ARCANA_RU[arcana_idx]
    is_ru = normalize_lang(lang) == "ru"
    return {
        "arcana_index": arcana_idx,
        "card_name_en": card_en,
        "card_name_ru": card_ru,
        "card_name": card_ru if is_ru else card_en,
        "card_file": CARD_FILES[arcana_idx],
        "seal_code": digest[:8].upper(),
        "digest": digest,
        "dob_mmdd": canonical,
    }


def draw_pick_card(
    slot: int,
    campaign: str,
    *,
    execution_date: str | None = None,
    salt: str | None = None,
) -> dict[str, Any]:
    """Deterministically draw card 1, 2, or 3 for a channel Pick-a-Card campaign."""
    if slot not in (1, 2, 3):
        raise ValueError(f"Unsupported pick slot: {slot!r}")
    today = (execution_date or "").strip() or datetime.date.today().isoformat()
    norm_campaign = (campaign or "general").strip().lower() or "general"
    resolved_salt = salt if salt is not None else bot_config.TAROT_SALT
    payload = f"pick:{slot}:{norm_campaign}:{today}:{resolved_salt}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    idx = int(digest, 16) % len(FULL_DECK)
    return {
        "slot": slot,
        "campaign": norm_campaign,
        "card_index": idx,
        "card_name": FULL_DECK[idx],
        "card_file": CARD_FILES[idx],
        "seal_code": digest[:8].upper(),
        "execution_date": today,
    }


def draw_year_2027_spread(arcana_index: int) -> dict[str, Any]:
    """Draw 4 unique Rider-Waite cards (excluding the year anchor arcana) for 2027 spheres."""
    pool = [idx for idx in range(len(FULL_DECK)) if idx != (arcana_index % len(FULL_DECK))]
    random.shuffle(pool)
    chosen = pool[:4]
    reversed_flags = [random.choice([True, False]) for _ in range(4)]
    cards = [
        f"{FULL_DECK[idx]} (Reversed)" if rev else FULL_DECK[idx]
        for idx, rev in zip(chosen, reversed_flags)
    ]
    card_files = [CARD_FILES[idx] for idx in chosen]
    cards_text = "\n".join(f"{sphere}: {card}" for sphere, card in zip(YEAR_2027_SPHERES_EN, cards))
    return {
        "cards": cards,
        "card_indices": chosen,
        "card_files": card_files,
        "cards_text": cards_text,
    }


async def generate_arcana_2027_teaser(
    *,
    dob_mmdd: str,
    card_name_en: str,
    card_name_ru: str,
    language: str = "ru",
) -> str:
    """Generate a concise, grounded 2027 Major Arcana teaser paragraph (with safe fallback)."""
    norm_lang = normalize_lang(language)
    prompt = (
        "You are a thoughtful, calm Rider-Waite Tarot guide.\n"
        f"A user whose birth day & month is {dob_mmdd} unlocked their personal Major Arcana "
        f"for {ARCANA_YEAR}: {card_name_en} ({card_name_ru}).\n\n"
        "Write one vivid, grounded preview paragraph (70-110 words) highlighting the core theme "
        "of their 2027 year and one practical reflection point.\n"
        "Rules: plain text only (NO ** or _ markdown), warm & honest tone, zero fatalism, "
        "no guaranteed wealth/love promises.\n"
        f"Respond strictly in {language_instruction(norm_lang)}."
    )
    try:
        response = await llm_client.chat_with_fallback(
            messages=[Message(role="user", content=prompt)]
        )
        cleaned = response.content.replace("**", "").strip()
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[seasonal] teaser fallback for {dob_mmdd}: {exc}")

    if norm_lang == "ru":
        return (
            f"Ваш ведущий Аркан 2027 года — {card_name_ru}. Главный фокус года связан "
            "с осознанными решениями и смелым обновлением привычных сценариев: когда вы "
            "перестаёте откладывать честный шаг, события начинают складываться точнее."
        )
    return (
        f"Your guiding 2027 Major Arcana is {card_name_en}. This year invites clear decisions "
        "and steady alignment: once you commit to what truly matters, momentum follows naturally."
    )


async def generate_year_2027_forecast(
    *,
    dob_mmdd: str,
    anchor_card_en: str,
    anchor_card_ru: str,
    cards_text: str,
    language: str = "ru",
) -> str:
    """Generate the full 4-sphere 2027 yearly Tarot forecast (raises on LLM failure)."""
    norm_lang = normalize_lang(language)
    prompt = (
        "You are an insightful, grounded Rider-Waite Tarot reader preparing a personal "
        f"{ARCANA_YEAR} yearly forecast.\n\n"
        f"Birth Day & Month: {dob_mmdd}\n"
        f"Anchor 2027 Major Arcana: {anchor_card_en} ({anchor_card_ru})\n"
        f"4-Sphere Spread Cards:\n{cards_text}\n\n"
        "Deliver a structured, practical 2027 forecast (~340-460 words). "
        "If a card is marked (Reversed), interpret its inward lesson, delay, "
        "boundary, or obstacle thoughtfully — never as doom.\n\n"
        "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
        "✨ Year Anchor — how the Major Arcana sets the tone of 2027\n"
        "❤️ Love & Relationships — key dynamic in closeness and boundaries\n"
        "💼 Career & Money — practical opportunities, risks, and steady moves\n"
        "🌱 Inner Growth — mindset shift that unlocks your best year\n"
        "🧭 Turning Point of 2027 — major crossroads and 2 concrete actions to take\n\n"
        "Rules: honor free will; avoid vague filler or medical/legal/guaranteed financial promises.\n"
        f"Respond strictly in {language_instruction(norm_lang)}."
    )
    response = await llm_client.chat_with_fallback(messages=[Message(role="user", content=prompt)])
    text = response.content.replace("**", "").strip()
    if not text:
        raise RuntimeError("Empty 2027 forecast interpretation")
    return text


async def generate_pick_card_insight(
    *,
    slot: int,
    card_name: str,
    language: str = "ru",
) -> str:
    """Generate concise Pick-a-Card channel reading insight (with safe fallback)."""
    norm_lang = normalize_lang(language)
    prompt = (
        "You are a concise, thoughtful Rider-Waite Tarot reader.\n"
        f"A reader picked Card #{slot} from a social interactive post and drew: {card_name}.\n\n"
        "Write 90-135 words with:\n"
        "✨ Key Signal — what this card highlights for the next 7 days\n"
        "🧭 Action Step — one concrete, grounded step to take right now\n"
        "Rules: plain text and emoji markers ONLY (do NOT use ** or _ markdown); zero filler or doom.\n"
        f"Respond strictly in {language_instruction(norm_lang)}."
    )
    try:
        response = await llm_client.chat_with_fallback(
            messages=[Message(role="user", content=prompt)]
        )
        cleaned = response.content.replace("**", "").strip()
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[seasonal] pick insight fallback for slot={slot}: {exc}")

    if norm_lang == "ru":
        return (
            f"✨ Ключевой сигнал карты {card_name}: ближайшие дни проверяют, где вы готовы "
            "действовать спокойно и без лишней спешки.\n\n"
            "🧭 Практический шаг: выберите одну отложенную задачу или разговор и сделайте первый "
            "конкретный шаг уже сегодня."
        )
    return (
        f"✨ Key Signal of {card_name}: this week rewards steady clarity over rushed moves.\n\n"
        "🧭 Action Step: pick one postponed priority or honest conversation and move it forward today."
    )
