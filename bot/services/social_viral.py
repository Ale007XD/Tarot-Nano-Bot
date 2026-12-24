"""Dual-player Pair Reading ('Mirror of Bond') and Gift Cards / Certificates."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from typing import Any

from bot.services.followup import extract_drawn_card_names
from bot.services.llm_client import Message, llm_client
from bot.services.model_tiers import TIER_LITE, model_for_sku, model_for_tier
from bot.services.prompt_style import clean_llm_output, sections_block, system_prompt
from bot.services.spreads import SPREAD_PAIR, SPREAD_PAIR_DEEP
from bot.services.tarot_prompts import language_instruction, normalize_lang, sanitize_question
from bot.tools.tarot_tools import CARD_FILES, FULL_DECK

_RNG = secrets.SystemRandom()

PAIR_DEEP_SKU = "pair_deep"
GIFT_SPREAD_SKU = "gift_spread"

PAIR_MODES: tuple[str, ...] = ("love", "friends", "work")
GIFT_OCCASIONS: tuple[str, ...] = ("support", "exam", "new_year", "smile")

_PAIR_MODE_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        "love": "❤️ Любовь / пара",
        "friends": "🤝 Дружба",
        "work": "💼 Партнёрство / работа",
    },
    "en": {
        "love": "❤️ Love / Romance",
        "friends": "🤝 Friendship",
        "work": "💼 Work / Collaboration",
    },
}

_GIFT_OCCASION_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        "support": "🫂 Поддержка рядом",
        "exam": "🎯 Удача перед важным шагом",
        "new_year": "✨ Новогоднее напутствие",
        "smile": "🌷 Просто порадовать",
    },
    "en": {
        "support": "🫂 Warm Support",
        "exam": "🎯 Courage Before a Big Step",
        "new_year": "✨ New Year Blessing",
        "smile": "🌷 Just to Make You Smile",
    },
}

_PAIR_DEEP_TOKEN_RE = re.compile(r"^pairdeep:([0-9a-fA-F]{8,24}):\d+$")
_UNSAFE_NAME_CHARS_RE = re.compile(r"[*_`~<>]+")

__all__ = [
    "GIFT_OCCASIONS",
    "GIFT_SPREAD_SKU",
    "PAIR_DEEP_SKU",
    "PAIR_MODES",
    "draw_gift_card",
    "draw_pair_half",
    "generate_gift_message",
    "generate_pair_basic_synthesis",
    "generate_pair_deep_reading",
    "generate_pair_half_teaser",
    "gift_occasion_label",
    "pair_mode_label",
    "parse_pair_deep_token",
    "sanitize_person_name",
]


def generate_share_token(num_bytes: int = 6) -> str:
    """Return a URL-safe 12-char lowercase hex token for pair/gift deep links."""
    safe_bytes = max(4, min(12, num_bytes))
    return secrets.token_hex(safe_bytes)


def sanitize_person_name(raw: str | None, fallback: str) -> str:
    """Clean display name of Markdown, control chars, and excess whitespace (<= 40 chars)."""
    if not isinstance(raw, str):
        return fallback
    cleaned = "".join(ch for ch in raw if ord(ch) >= 32)
    cleaned = _UNSAFE_NAME_CHARS_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.split())[:40].strip()
    return cleaned or fallback


def pair_mode_label(mode: str, lang: str = "ru") -> str:
    """Return localized display label for pair mode."""
    norm = normalize_lang(lang)
    key = mode if mode in PAIR_MODES else "love"
    return _PAIR_MODE_LABELS[norm][key]


def gift_occasion_label(occasion: str, lang: str = "ru") -> str:
    """Return localized display label for gift card occasion."""
    norm = normalize_lang(lang)
    key = occasion if occasion in GIFT_OCCASIONS else "support"
    return _GIFT_OCCASION_LABELS[norm][key]


def parse_pair_deep_token(execution_id: str | None) -> str | None:
    """Extract hex pair token from 'pairdeep:<token>:<ts>' payment execution_id."""
    if not isinstance(execution_id, str):
        return None
    match = _PAIR_DEEP_TOKEN_RE.match(execution_id.strip())
    return match.group(1).lower() if match is not None else None


def draw_pair_half(exclude_cards: list[str] | str | None = None) -> dict[str, Any]:
    """Draw 2 unique Rider-Waite cards (with 50% Reversed), excluding any already-drawn names."""
    excluded_text = (
        "\n".join(exclude_cards) if isinstance(exclude_cards, list) else (exclude_cards or "")
    )
    excluded = extract_drawn_card_names(excluded_text)
    pool = [idx for idx, name in enumerate(FULL_DECK) if name not in excluded]
    if len(pool) < 2:
        pool = list(range(len(FULL_DECK)))
    _RNG.shuffle(pool)
    chosen = pool[:2]
    rev_flags = [_RNG.choice([True, False]) for _ in range(2)]
    cards = [
        f"{FULL_DECK[idx]} (Reversed)" if rev else FULL_DECK[idx]
        for idx, rev in zip(chosen, rev_flags)
    ]
    card_files = [CARD_FILES[idx] for idx in chosen]
    cards_text = f"Card 1: {cards[0]}\nCard 2: {cards[1]}"
    return {
        "cards": cards,
        "card_files": card_files,
        "cards_text": cards_text,
    }


def draw_gift_card(token: str) -> dict[str, Any]:
    """Deterministically draw one upright Rider-Waite card bound to a gift token."""
    clean = (token or "gift").strip().lower() or "gift"
    digest = hashlib.sha256(f"gift:{clean}".encode()).hexdigest()
    idx = int(digest, 16) % len(FULL_DECK)
    return {
        "card_index": idx,
        "card_name": FULL_DECK[idx],
        "card_file": CARD_FILES[idx],
    }


async def generate_pair_half_teaser(
    *,
    creator_name: str,
    mode: str,
    cards_text: str,
    topic: str | None = None,
    language: str = "ru",
) -> str:
    """Generate creator's personal 2-card preview before sharing the pair invite link."""
    norm = normalize_lang(language)
    clean_name = sanitize_person_name(creator_name, "Вы" if norm == "ru" else "You")
    clean_topic = sanitize_question(topic)
    prompt = (
        f"Participant 1 ({clean_name}) started a dual-player '{pair_mode_label(mode, 'en')}' "
        "spread and drew their first 2 cards:\n"
        f"{cards_text}\n"
        f"Optional context: {clean_topic or '(none)'}\n\n"
        "Write one concise paragraph (65-100 words) reflecting Participant 1's current energy "
        "and invite curiosity for how Participant 2's two cards will mirror or complete it.\n"
        "Rules: no section headers.\n"
        f"Respond strictly in {language_instruction(norm)}."
    )
    try:
        resp = await llm_client.chat_with_fallback(
            model=model_for_sku(SPREAD_PAIR),
            messages=[
                Message(role="system", content=system_prompt(norm)),
                Message(role="user", content=prompt),
            ],
        )
        cleaned = clean_llm_output(resp.content)
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[social] pair teaser fallback: {exc}")

    if norm == "ru":
        return (
            "Ваши две карты уже задали вектор этого союза: в них виден ваш внутренний запрос "
            "и то, какую динамику вы приносите в контакт. Осталось узнать две карты второго участника, "
            "чтобы увидеть общее зеркало вашей связи."
        )
    return (
        "Your two cards outline the energy and expectations you bring into this bond. "
        "Share the link so your partner can draw their two cards and reveal the full mirror between you."
    )


async def generate_pair_basic_synthesis(
    *,
    creator_name: str,
    partner_name: str,
    mode: str,
    cards_a: str,
    cards_b: str,
    topic: str | None = None,
    language: str = "ru",
) -> str:
    """Generate the free 3-paragraph shared synthesis once both participants have drawn."""
    norm = normalize_lang(language)
    safe_a = sanitize_person_name(creator_name, "Участник 1" if norm == "ru" else "Person A")
    safe_b = sanitize_person_name(partner_name, "Участник 2" if norm == "ru" else "Person B")
    clean_topic = sanitize_question(topic)
    prompt = (
        "Interpret a dual-player reading.\n"
        f"Mode: {pair_mode_label(mode, 'en')}\n"
        f"Context: {clean_topic or '(general relationship dynamics)'}\n\n"
        f"{safe_a}'s 2 cards:\n{cards_a}\n\n"
        f"{safe_b}'s 2 cards:\n{cards_b}\n\n"
        "Deliver a crisp 3-paragraph shared reading (~200-270 words). If any card is Reversed, "
        "treat it constructively as hesitation, inward tension, or growth edge.\n"
        f"{sections_block('pair_basic', norm)}\n\n"
        f"Respond strictly in {language_instruction(norm)}."
    )
    try:
        resp = await llm_client.chat_with_fallback(
            model=model_for_sku(SPREAD_PAIR),
            messages=[
                Message(role="system", content=system_prompt(norm)),
                Message(role="user", content=prompt),
            ],
        )
        cleaned = clean_llm_output(resp.content)
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[social] pair synthesis fallback: {exc}")

    if norm == "ru":
        return (
            f"✨ Сильная сторона союза ({safe_a} и {safe_b}): ваши карты дополняют друг друга — "
            "там, где один действует быстрее, второй добавляет глубину и устойчивость.\n\n"
            "🪞 Слепая зона: невысказанные ожидания легко превращаются в догадки. "
            "Важно сверяться напрямую, не читая мысли друг друга.\n\n"
            "🧭 Общий совет: выберите один честный разговор на этой неделе и назовите вслух, "
            "какой поддержки вы ждёте прямо сейчас."
        )
    return (
        f"✨ Strengths ({safe_a} & {safe_b}): your cards balance momentum with reflection.\n\n"
        "🪞 Blind Spot: unspoken assumptions can create avoidable friction.\n\n"
        "🧭 Shared Advice: share one honest check-in this week about what support helps most."
    )


async def generate_pair_deep_reading(
    *,
    creator_name: str,
    partner_name: str,
    mode: str,
    cards_a: str,
    cards_b: str,
    topic: str | None = None,
    language: str = "ru",
) -> str:
    """Generate paid 99-Star deep pair analysis (raises on failure for auto-compensation)."""
    norm = normalize_lang(language)
    safe_a = sanitize_person_name(creator_name, "Участник 1" if norm == "ru" else "Person A")
    safe_b = sanitize_person_name(partner_name, "Участник 2" if norm == "ru" else "Person B")
    clean_topic = sanitize_question(topic)
    prompt = (
        "Deliver a PREMIUM dual-player deep reading.\n"
        f"Mode: {pair_mode_label(mode, 'en')}\n"
        f"Context: {clean_topic or '(deep compatibility & 3-month trajectory)'}\n\n"
        f"{safe_a}'s Cards:\n{cards_a}\n\n"
        f"{safe_b}'s Cards:\n{cards_b}\n\n"
        "Deliver a structured, thorough deep analysis (~340-440 words).\n"
        "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
        f"💭 {safe_a} — Hidden Expectations & Boundaries\n"
        f"💞 {safe_b} — Unspoken Motives & Emotional Rhythm\n"
        "⚠️ 3-Month Friction Risks — what could test your dynamic and how to defuse it\n"
        "🌱 Closest Alignment Plan — 3 concrete steps that deepen trust for both of you\n\n"
        "Rules: respectful, grounded, never fatalistic.\n"
        f"Respond strictly in {language_instruction(norm)}."
    )
    resp = await llm_client.chat_with_fallback(
        model=model_for_sku(SPREAD_PAIR_DEEP),
        messages=[
            Message(role="system", content=system_prompt(norm)),
            Message(role="user", content=prompt),
        ],
    )
    text = clean_llm_output(resp.content)
    if not text:
        raise RuntimeError("Empty deep pair reading interpretation")
    return text


async def generate_gift_message(
    *,
    sender_name: str,
    recipient_name: str,
    occasion: str,
    card_name: str,
    language: str = "ru",
) -> str:
    """Generate warm 2-paragraph Tarot support blessing for a gifted friend."""
    norm = normalize_lang(language)
    safe_sender = sanitize_person_name(sender_name, "Друг" if norm == "ru" else "A friend")
    safe_recip = sanitize_person_name(recipient_name, "Тебе" if norm == "ru" else "Friend")
    prompt = (
        "Write a personal gift card note.\n"
        f"Sender: {safe_sender}\n"
        f"Recipient: {safe_recip}\n"
        f"Occasion: {gift_occasion_label(occasion, 'en')}\n"
        f"Gifted Support Card: {card_name}\n\n"
        "Write 2 uplifting, grounded paragraphs (~80-120 words total) explaining why this card "
        "supports the recipient right now, signed warmly from the sender.\n"
        "Rules: no section headers; address the recipient informally; sincere and encouraging.\n"
        f"Respond strictly in {language_instruction(norm)}."
    )
    try:
        resp = await llm_client.chat_with_fallback(
            model=model_for_tier(TIER_LITE),
            messages=[
                Message(role="system", content=system_prompt(norm)),
                Message(role="user", content=prompt),
            ],
        )
        cleaned = clean_llm_output(resp.content)
        if cleaned:
            return cleaned
    except Exception as exc:
        logging.debug(f"[social] gift message fallback: {exc}")

    if norm == "ru":
        return (
            f"{safe_recip}, карта {card_name} напоминает: у вас уже есть внутренняя опора, "
            "чтобы спокойно пройти этот этап и выбрать лучшее для себя.\n\n"
            f"Тёплая поддержка и вера в тебя от {safe_sender} ✨"
        )
    return (
        f"{safe_recip}, {card_name} brings a gentle reminder that you already carry the clarity "
        "and steadiness needed for your next step.\n\n"
        f"Sent with warm encouragement from {safe_sender} ✨"
    )
