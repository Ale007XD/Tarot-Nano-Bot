"""Генерация контентных страниц: python -m seo generate --type cards [--cards слаг …] [--langs ru en] [--force].

Режимы генерации:
  • LLM (основной режим для RU и EN при наличии GEMINI_API_KEY / OPENROUTER_API_KEY):
    для каждой карты генерируется уникальный разбор сцены, положений, любви, работы,
    совета, конкретных парных сочетаний с другими картами колоды и 3 уникальных FAQ.
  • Шаблон EN (--no-llm или без API-ключей): детерминированный fallback из card_notes.json.
    Для RU шаблонной кальки не делаем — без LLM RU пропускается.
  • Кэш коммитится (site/generated/), публикация через PR с ревью (seo-generate.yml).
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import date
from typing import Any

from seo import generated, llm, prompts
from seo.config import MAJOR_ARCANA, Card, Config, card_slug
from seo.config import load as load_config

logger = logging.getLogger(__name__)

_MAJOR_SLUGS: frozenset[str] = frozenset(card_slug(name) for name in MAJOR_ARCANA)

# Висячие предлоги и союзы, на которых нельзя обрывать meta_description / meta_title
_TRAILING_STOPWORDS: frozenset[str] = frozenset(
    {
        "и",
        "или",
        "но",
        "а",
        "в",
        "во",
        "на",
        "с",
        "со",
        "к",
        "ко",
        "по",
        "из",
        "от",
        "до",
        "для",
        "без",
        "про",
        "при",
        "о",
        "об",
        "у",
        "за",
        "под",
        "над",
        "не",
        "ни",
        "как",
        "что",
        "где",
        "and",
        "or",
        "but",
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "by",
        "at",
        "from",
        "as",
        "not",
        "nor",
    }
)


def _trim_meta(text: str, limit: int) -> str:
    """Trim meta title/description at a word boundary without trailing stop-words."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-—")
    while cut:
        parts = cut.rsplit(" ", 1)
        last_word = parts[-1].rstrip(".,;:!?—-").lower()
        if last_word in _TRAILING_STOPWORDS and len(parts) > 1:
            cut = parts[0].rstrip(" ,;:-—")
        else:
            break
    return (cut + ".") if cut and cut[-1] not in ".!?" else cut


def _companion_cards(cfg: Config, card: Card, lang: str) -> tuple[str, str, str]:
    """Pick 3 deterministic, distinct companion cards for concrete pair combinations."""
    all_cards = list(cfg.cards)
    idx = next((i for i, c in enumerate(all_cards) if c.slug == card.slug), 0)
    n = len(all_cards)
    if n < 4:
        fallback = (
            ("Шут", "Башня", "Звезда") if lang == "ru" else ("The Fool", "The Tower", "The Star")
        )
        return fallback
    # Deterministic spread across Major + contrasting suits (offsets 7, 19, 37 mod 78)
    picks = [all_cards[(idx + offset) % n] for offset in (7, 19, 37)]
    names = [c.name_ru() if lang == "ru" else c.name for c in picks]
    return names[0], names[1], names[2]


def _card_arcana_context_en(name: str) -> tuple[str, str, str]:
    """Return (arcana_label, suit_focus, pair_hint) tailored to the card's suit or Major Arcana."""
    if " of Wands" in name:
        return (
            "Minor Arcana (Wands, Fire)",
            "initiative, momentum, creative ambition, and personal drive",
            "Alongside Cups it turns feeling into visible action; beside Pentacles it asks for a realistic pace; next to Swords it sharpens bold ideas into clear decisions.",
        )
    if " of Cups" in name:
        return (
            "Minor Arcana (Cups, Water)",
            "emotion, attachment, intuition, and closeness between people",
            "Paired with Wands it adds warmth and initiative to feelings; beside Swords it tests whether heart and facts align; next to Pentacles it grounds affection in steady everyday care.",
        )
    if " of Swords" in name:
        return (
            "Minor Arcana (Swords, Air)",
            "clarity, boundaries, honest speech, and mental tension",
            "Beside Cups it balances emotion with clear thinking; next to Pentacles it turns analysis into a concrete plan; paired with Wands it accelerates a decisive conversation or move.",
        )
    if " of Pentacles" in name:
        return (
            "Minor Arcana (Pentacles, Earth)",
            "tangible work, daily habits, reliability, and material resources",
            "Alongside Wands it gives energy a durable form; beside Cups it turns care into dependable support; next to Swords it helps weigh practical trade-offs without guesswork.",
        )
    return (
        "Major Arcana",
        "a wider turning point, core values, and long-term direction",
        "When surrounded by Minor Arcana cards, this Major Arcana sets the main theme of the spread while neighboring cards show the concrete area of daily life where it plays out.",
    )


def template_card_en(card: Card) -> dict[str, Any]:
    """EN fallback template without LLM (used only with --no-llm or missing API keys)."""
    name = card.name
    arcana_label, suit_focus, pair_hint = _card_arcana_context_en(name)
    meta_title = _trim_meta(f"{name}: Tarot Card Meaning, Upright & Reversed", 64)
    meta_description = _trim_meta(
        f"{name} tarot meaning. Upright: {card.upright}. Reversed: {card.reversed_}. "
        f"Rider-Waite imagery, love, career, advice, and FAQ.",
        165,
    )
    love = (
        f"In love and relationship readings, {name} upright highlights {card.upright}. "
        f"Because this card belongs to the {arcana_label}, it points toward {suit_focus} in how two people "
        f"relate and communicate. Reversed, it draws attention to {card.reversed_} — a signal to slow down, "
        f"check assumptions openly, and speak plainly rather than reading silence as certainty."
    )
    career = (
        f"For career, study, and practical decisions, {name} upright reflects {card.upright}. "
        f"Look closely at where {suit_focus} can move your current task forward without overpromising. "
        f"Reversed, it flags {card.reversed_}, inviting you to review commitments, clarify expectations, "
        f"and adjust the plan before investing more time or resources."
    )
    advice = (
        f"When {name} appears as advice, use the visual anchor of the Rider-Waite scene to stay grounded. "
        f"Lean into {card.upright}, while watching for the shadow side of {card.reversed_}. "
        f"Pick one small, concrete action you can test in real life this week rather than waiting for an ideal sign."
    )
    combinations = (
        f"In a three-card Past / Present / Future or Choice A / B spread, {name} frames the position through "
        f"{card.upright} (or {card.reversed_} when reversed). {pair_hint}"
    )
    faq = [
        {
            "q": f"What does {name} mean upright in a Tarot reading?",
            "a": f"Upright, {name} points to {card.upright}. In the Rider-Waite deck it belongs to the {arcana_label} and speaks directly to {suit_focus}.",
        },
        {
            "q": f"What does {name} reversed mean?",
            "a": f"Reversed, {name} is not doom or a fixed sentence; it indicates {card.reversed_}, showing a delay, an inner block, or a habit worth revisiting.",
        },
        {
            "q": f"How should I read {name} in a Yes or No spread?",
            "a": f"In a Yes / No spread, {name} upright leans toward its core theme ({card.upright}), while reversed suggests pausing around {card.reversed_}. For high-stakes medical, legal, or financial choices, cards cannot replace real-world facts or qualified advice.",
        },
    ]
    return {
        "card": card.slug,
        "lang": "en",
        "generated_at": date.today().isoformat(),
        "scene": card.scene,
        "upright": card.upright,
        "reversed": card.reversed_,
        "love": love,
        "career": career,
        "advice": advice,
        "combinations": combinations,
        "faq": faq,
        "meta_title": meta_title,
        "meta_description": meta_description,
    }


def _generate_card_llm(cl: Any, cfg: Config, card: Card, lang: str) -> dict[str, Any]:
    """Per-card unique RU or EN guide via LLM with concrete combinations and FAQ."""
    companions = _companion_cards(cfg, card, lang)
    if lang == "ru":
        system = prompts.CARD_RU_SYSTEM
        user = prompts.card_ru_user(
            card.name_ru(), card.name, card.scene, card.upright, card.reversed_, companions
        )
    else:
        system = prompts.CARD_EN_SYSTEM
        user = prompts.card_en_user(card.name, card.scene, card.upright, card.reversed_, companions)
    data = llm.complete_json(cl, system, user, prompts.card_check)
    faq = [{"q": str(item["q"]).strip(), "a": str(item["a"]).strip()} for item in data["faq"][:6]]
    return {
        "card": card.slug,
        "lang": lang,
        "generated_at": date.today().isoformat(),
        "scene": str(data["scene"]).strip(),
        "upright": str(data["upright"]).strip(),
        "reversed": str(data["reversed"]).strip(),
        "love": str(data["love"]).strip(),
        "career": str(data["career"]).strip(),
        "advice": str(data["advice"]).strip(),
        "combinations": str(data["combinations"]).strip(),
        "faq": faq,
        "meta_title": _trim_meta(str(data["meta_title"]).strip(), 64),
        "meta_description": _trim_meta(str(data["meta_description"]).strip(), 165),
    }


def _generate_card_ru(cl: Any, cfg: Config, card: Card) -> dict[str, Any]:
    """Backward-compatible wrapper for RU card LLM generation."""
    return _generate_card_llm(cl, cfg, card, "ru")


def run(
    cfg: Config,
    cards: list[str] | None,
    langs: list[str] | None,
    *,
    force: bool = False,
    dry_run: bool = False,
    use_llm: bool = True,
    major_only: bool = False,
    delay: float = 0.0,
    batch: int = 0,
) -> int:
    """Генерация страниц карт; возвращает число обновлённых файлов."""
    targets = [c for c in cfg.cards if not cards or c.slug in cards]
    if major_only:
        targets = [c for c in targets if c.slug in _MAJOR_SLUGS]
    langs = [lg for lg in (langs or list(cfg.langs)) if lg in ("ru", "en")]
    unknown = [c for c in (cards or []) if c not in [t.slug for t in targets]]
    if unknown and not major_only:
        logger.warning("нет таких карт в card_notes.json: %s", ", ".join(unknown))
    cl = None
    if use_llm and not dry_run:
        cl = llm.client()
        if cl is None:
            logger.warning(
                "LLM недоступен (нет GEMINI_API_KEY/OPENROUTER_API_KEY) — RU пропускается, EN идёт по шаблону"
            )
    made = 0
    consecutive_errors = 0
    had_errors = False
    for card in targets:
        for lang in langs:
            if batch > 0 and made >= batch:
                return made
            existing = generated.load("cards", lang, card.slug)
            if existing and not force:
                logger.info(
                    "кэш есть: %s/%s (%s), пропускаю", lang, card.slug, existing["generated_at"]
                )
                continue
            if dry_run:
                mode = "LLM" if use_llm else ("шаблон" if lang == "en" else "пропуск")
                print(
                    f"план: сгенерировать {lang}/{card.slug} ({mode}, кэш {'устарел' if force else 'отсутствует'})"
                )
                continue
            data: dict[str, Any] | None = None
            if cl is not None:
                try:
                    data = _generate_card_llm(cl, cfg, card, lang)
                    logger.info("LLM: %s/%s готов", lang, card.slug)
                    consecutive_errors = 0
                    if delay > 0:
                        time.sleep(delay)
                except llm.QuotaExhausted as e:
                    logger.error(
                        "Квота LLM исчерпана (%s/%s): %s — останавливаю прогон", lang, card.slug, e
                    )
                    return made
                except llm.LLMError as e:
                    had_errors = True
                    consecutive_errors += 1
                    logger.warning("LLM не справился (%s/%s): %s", lang, card.slug, e)
                    if made == 0 and consecutive_errors >= 3:
                        logger.error("3 ошибки LLM подряд при 0 готовых карт — останавливаю прогон")
                        return made
            elif lang == "en":
                data = template_card_en(card)
                logger.info("шаблон: en/%s", card.slug)
            if data is None:
                logger.warning(
                    "%s/%s: пропущен (нет ни LLM, ни шаблона для этого языка)", lang, card.slug
                )
                continue
            p = generated.save("cards", lang, card.slug, data)
            made += 1
            print(f"ok: {lang}/{card.slug} → {p.relative_to(generated.GENERATED_DIR)}")
    if had_errors and made == 0:
        logger.error("Ни одна карта не была сгенерирована из-за ошибок LLM")
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--type", choices=["cards"], default="cards", help="тип контента (v1: карты)"
    )
    parser.add_argument("--cards", nargs="*", help="слаги карт (по умолчанию все с заметками)")
    parser.add_argument("--langs", nargs="*", help="языки: ru en (по умолчанию ru,en)")
    parser.add_argument(
        "--major-only",
        action="store_true",
        help="генерировать только 22 Старших Аркана",
    )
    parser.add_argument(
        "--batch",
        type=int,
        default=0,
        help="ограничить число файлов за один запуск (0 — без лимита)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="пауза в секундах между LLM-запросами",
    )
    parser.add_argument(
        "--force", action="store_true", help="перегенерировать даже при свежем кэше"
    )
    parser.add_argument("--dry-run", action="store_true", help="показать план, ничего не писать")
    parser.add_argument("--no-llm", action="store_true", help="без LLM (тогда RU пропускается)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    made = run(
        load_config(),
        args.cards,
        args.langs,
        force=args.force,
        dry_run=args.dry_run,
        use_llm=not args.no_llm,
        major_only=args.major_only,
        delay=args.delay,
        batch=args.batch,
    )
    print(f"\nобновлено файлов: {made}" + ("" if made else " (всё было свежо)"))
    print("изменения коммитятся: PR с site/generated → после ревью merge запускает деплой")
    if made == 0 and args.force and not args.dry_run and not args.no_llm:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
