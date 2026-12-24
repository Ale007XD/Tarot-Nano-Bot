"""Zero-LLM Value-First teaser cards and 1-sentence glimpse before payment paywall."""

from __future__ import annotations

import secrets
from typing import Any

from bot.services.spreads import get_spread
from bot.services.tarot_prompts import normalize_lang
from bot.tools.tarot_tools import CARD_FILES, FULL_DECK

_RNG = secrets.SystemRandom()

_MAJOR_GLIMPSES: dict[str, tuple[str, str]] = {
    "The Fool": (
        "Открывается свежее начало — сейчас важнее смелый первый шаг, чем идеальный план.",
        "A fresh beginning opens — taking one honest step matters more than overplanning.",
    ),
    "The Magician": (
        "Все нужные ресурсы уже у вас в руках: время перевести идею в конкретное действие.",
        "Every tool you need is already within reach — turn intention into action now.",
    ),
    "The High Priestess": (
        "Главный ответ скрыт под поверхностью — не торопитесь, прислушайтесь к тихой интуиции.",
        "The deeper truth sits beneath the surface — pause and trust quiet intuition.",
    ),
    "The Empress": (
        "Период мягкого роста и плодородия: бережная забота о себе усилит результат.",
        "A season of steady growth and nourishment — tending the roots brings abundance.",
    ),
    "The Emperor": (
        "Опора на чёткие границы, порядок и дисциплину стабилизирует ситуацию.",
        "Clear boundaries, structure, and calm leadership anchor this situation.",
    ),
    "The Hierophant": (
        "Проверьте, какие правила и ценности действительно ваши, а какие пора обновить.",
        "Notice which traditions serve you and which shared values truly fit now.",
    ),
    "The Lovers": (
        "Ситуация требует честного выбора сердцем — без половинчатых компромиссов.",
        "A choice calls for wholehearted alignment rather than half-measures.",
    ),
    "The Chariot": (
        "Движение набирает скорость: соберите фокус в одну точку и держите курс.",
        "Momentum builds fast — gather scattered energy and steer toward one clear aim.",
    ),
    "Strength": (
        "Мягкая внутренняя устойчивость окажется сильнее давления и спешки.",
        "Gentle inner steadiness accomplishes far more here than force or urgency.",
    ),
    "The Hermit": (
        "Небольшая пауза наедине с собой прояснит то, что теряется в чужих мнениях.",
        "Quiet reflection away from outside noise reveals the answer you are seeking.",
    ),
    "Wheel of Fortune": (
        "Обстоятельства входят в поворотную фазу — ловите меняющийся ритм гибко.",
        "Circumstances are turning — stay flexible as timing shifts in your favor.",
    ),
    "Justice": (
        "Ключ в объективном взгляде на факты и честном балансе «давать и брать».",
        "Fairness, clear facts, and balanced accountability guide the best next move.",
    ),
    "The Hanged Man": (
        "Временная пауза нужна для смены угла зрения — старый способ здесь не сработает.",
        "A brief pause invites a new perspective where forcing progress stalls.",
    ),
    "Death": (
        "Завершается отживший этап, освобождая пространство для живого обновления.",
        "An outdated chapter is closing to clear space for genuine renewal.",
    ),
    "Temperance": (
        "Спокойный темп и золотая середина помогут мягко соединить противоположности.",
        "Patience and measured balance blend competing priorities smoothly.",
    ),
    "The Devil": (
        "Присмотритесь к скрытой привязанности или страху, которые забирают вашу свободу.",
        "Notice where an old habit, fear, or attachment quietly limits your freedom.",
    ),
    "The Tower": (
        "Резкая ясность разрушает иллюзию — за ней остаётся честный и прочный фундамент.",
        "Sudden clarity clears fragile illusions so real ground can emerge.",
    ),
    "The Star": (
        "После напряжения возвращаются надежда, чистое дыхание и верный ориентир.",
        "Calm hope and a steady guiding light return after recent strain.",
    ),
    "The Moon": (
        "Не всё сейчас видно до конца — проверяйте догадки, прежде чем делать выводы.",
        "Not every detail is illuminated yet — verify impressions before deciding.",
    ),
    "The Sun": (
        "В ситуации появляется тепло, ясность и открытый ресурс для заметного шага.",
        "Warmth, clarity, and open vitality illuminate a confident path forward.",
    ),
    "Judgement": (
        "Момент честного подведения итогов и готовности откликнуться на новый уровень.",
        "An awakening moment to release regret and answer what calls you forward.",
    ),
    "The World": (
        "Большой цикл складывается в цельную картину — вы на пороге завершённости.",
        "A meaningful cycle is coming full circle toward completion and mastery.",
    ),
}

_SUIT_GLIMPSES: dict[str, tuple[str, str]] = {
    "Wands": (
        "Вспыхивает импульс действия и живой мотивации — важно направить его в нужное русло.",
        "A spark of drive and initiative calls for focused creative action.",
    ),
    "Cups": (
        "На первый план выходят искренние чувства, близость и эмоциональный отклик.",
        "Emotional resonance, heartfelt connection, and intuition take center stage.",
    ),
    "Swords": (
        "Требуется ясная мысль и честный разговор без самообмана.",
        "Sharp mental clarity and honest truth cut through lingering confusion.",
    ),
    "Pentacles": (
        "Ставка на практичность, устойчивый шаг и реальный материальный результат.",
        "Grounded practicality and steady, tangible effort build real results.",
    ),
}

_REVERSED_SUFFIX_RU = " (в перевёрнутой позиции энергия просит сначала внутренней настройки)."
_REVERSED_SUFFIX_EN = " (Reversed, this energy points first toward an inward adjustment)."

__all__ = [
    "card_glimpse",
    "draw_teaser_preview",
]


def card_glimpse(card_name: str, lang: str = "ru") -> str:
    """Return a zero-LLM 1-sentence preview glimpse for a Rider-Waite card."""
    norm = normalize_lang(lang)
    is_rev = "(Reversed)" in card_name
    base = card_name.replace("(Reversed)", "").strip()
    idx = 0 if norm == "ru" else 1

    text = ""
    if base in _MAJOR_GLIMPSES:
        text = _MAJOR_GLIMPSES[base][idx]
    else:
        for suit, pair in _SUIT_GLIMPSES.items():
            if f" of {suit}" in base:
                text = pair[idx]
                break
    if not text:
        text = (
            "Эта карта задаёт ключевой тон всему вашему запросу."
            if norm == "ru"
            else "This card sets the opening tone for your entire reading."
        )
    if is_rev:
        suffix = _REVERSED_SUFFIX_RU if norm == "ru" else _REVERSED_SUFFIX_EN
        return text.rstrip(".") + suffix
    return text


def draw_teaser_preview(spread_key: str, lang: str = "ru") -> dict[str, Any]:
    """Draw cards for a spread teaser + Card #1 glimpse with zero LLM calls."""
    norm = normalize_lang(lang)
    spec = get_spread(spread_key)
    count = max(1, spec.card_count)

    pool = list(range(len(FULL_DECK)))
    _RNG.shuffle(pool)
    chosen = pool[:count]
    rev_flags = [_RNG.choice([True, False]) for _ in range(count)]

    cards_list = [
        f"{FULL_DECK[idx]} (Reversed)" if rev else FULL_DECK[idx]
        for idx, rev in zip(chosen, rev_flags)
    ]
    card_files = [CARD_FILES[idx] for idx in chosen]
    positions = spec.positions_ru if norm == "ru" else spec.positions_en
    lines = [f"• {pos}: {card}" for pos, card in zip(positions[:count], cards_list, strict=False)]
    if len(lines) < len(cards_list):
        for i in range(len(lines), len(cards_list)):
            lines.append(f"• Card {i + 1}: {cards_list[i]}")

    first_card = cards_list[0]
    return {
        "cards_list": cards_list,
        "card_files": card_files,
        "positions_text": "\n".join(lines),
        "first_card": first_card,
        "first_glimpse": card_glimpse(first_card, norm),
        "card_count": count,
    }
