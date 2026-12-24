"""Генерация контентных страниц: python -m seo generate --type cards [--cards слаг …] [--langs ru] [--force].

Режимы по языку (движок никогда не должен молча писать мусор):
  • EN — шаблон: поля заметки переносятся на страницу как есть (сцены уже редакционные),
    LLM не вызывается. Это основной источник всех 78 EN-страниц карт.
  • RU — LLM-адаптация той же заметки (prompts.CARD_RU_SYSTEM). Без ключей/квоты RU
    пропускается с пояснением в логе — шаблонной кальки с английского не делаем.
  • Ничего не делать, если кэш свеж и --force не задан (--dry-run печатает план).

Расклады/гайды/сезонная страница авторские: их кэш коммитится руками, LLM не нужен.
Результат коммитится (site/generated/), поэтому квота free-тарифа расходуется только
на изменения. Данные пользователей в промпты не попадают.
"""

import argparse
import logging
from datetime import date
from typing import Any

from seo import generated, llm, prompts
from seo.config import Card, Config
from seo.config import load as load_config

logger = logging.getLogger(__name__)


def _trim_meta(text: str, limit: int) -> str:
    """Trim meta title/description cleanly at a word boundary without cutting mid-word."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-—")
    return (cut + ".") if cut and cut[-1] not in ".!?" else cut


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
    """EN-страница карты без LLM: детерминированно из полей card_notes.json + контексты и FAQ."""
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


def _generate_card_ru(cl, cfg: Config, card: Card) -> dict[str, Any] | None:
    """RU-страница карты через LLM; None — модель не справилась (наверх вызывающий решает)."""
    system = prompts.CARD_RU_SYSTEM
    user = prompts.card_ru_user(card.name_ru(), card.name, card.scene, card.upright, card.reversed_)
    data = llm.complete_json(cl, system, user, prompts.card_check)
    return {
        "card": card.slug,
        "lang": "ru",
        "generated_at": date.today().isoformat(),
        "scene": str(data["scene"]).strip(),
        "upright": str(data["upright"]).strip(),
        "reversed": str(data["reversed"]).strip(),
        "meta_title": str(data["meta_title"]).strip(),
        "meta_description": str(data["meta_description"]).strip(),
    }


def run(
    cfg: Config,
    cards: list[str] | None,
    langs: list[str] | None,
    *,
    force: bool = False,
    dry_run: bool = False,
    use_llm: bool = True,
) -> int:
    """Генерация страниц карт; возвращает число обновлённых файлов."""
    targets = [c for c in cfg.cards if not cards or c.slug in cards]
    langs = [lg for lg in (langs or list(cfg.langs)) if lg in ("ru", "en")]
    unknown = [c for c in (cards or []) if c not in [t.slug for t in targets]]
    if unknown:
        logger.warning("нет таких карт в card_notes.json: %s", ", ".join(unknown))
    cl = None
    if use_llm and "ru" in langs and not dry_run:
        cl = llm.client()
        if cl is None:
            logger.warning(
                "LLM недоступен (нет GEMINI_API_KEY/OPENROUTER_API_KEY) — RU пропускается"
            )
    made = 0
    for card in targets:
        for lang in langs:
            existing = generated.load("cards", lang, card.slug)
            if existing and not force:
                logger.info(
                    "кэш есть: %s/%s (%s), пропускаю", lang, card.slug, existing["generated_at"]
                )
                continue
            if dry_run:
                print(
                    f"план: сгенерировать {lang}/{card.slug} (кэш {'устарел' if force else 'отсутствует'})"
                )
                continue
            data: dict[str, Any] | None = None
            if lang == "en":
                data = template_card_en(card)  # детерминированно, LLM не нужен
                logger.info("шаблон: en/%s", card.slug)
            elif cl is not None:
                try:
                    data = _generate_card_ru(cl, cfg, card)
                    logger.info("LLM: ru/%s готов", card.slug)
                except llm.LLMError as e:
                    logger.warning("LLM не справился (ru/%s): %s", card.slug, e)
            if data is None:
                logger.warning(
                    "%s/%s: пропущен (нет ни LLM, ни шаблона для этого языка)", lang, card.slug
                )
                continue
            p = generated.save("cards", lang, card.slug, data)
            made += 1
            print(f"ok: {lang}/{card.slug} → {p.relative_to(generated.GENERATED_DIR)}")
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--type", choices=["cards"], default="cards", help="тип контента (v1: карты)"
    )
    parser.add_argument("--cards", nargs="*", help="слаги карт (по умолчанию все с заметками)")
    parser.add_argument("--langs", nargs="*", help="языки: ru en (по умолчанию ru,en)")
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
    )
    print(f"\nобновлено файлов: {made}" + ("" if made else " (всё было свежо)"))
    print("изменения коммитятся: PR с site/generated → после ревью merge запускает деплой")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
