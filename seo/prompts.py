"""Промпты SEO-движка. В промпты кладётся ТОЛЬКО контент репозитория (редакционные заметки
bot/content/card_notes.json, названия карт, тексты сайта) — правило scripts/ai/llm.py:
бесплатные endpoint'ы могут логировать запросы. Данных пользователей в контенте страниц нет
по построению.

Генератор поддерживает оба языка (RU и EN): для каждой карты LLM пишет уникальный
редакционный разбор сцены, прямого/перевёрнутого положения, контекстов (любовь, работа,
совет), конкретных парных сочетаний с другими картами колоды и 3 уникальных FAQ — без
шаблонного копирования формулировок между секциями.
"""

from __future__ import annotations

from typing import Any

CARD_RU_SYSTEM = (
    "Ты редактор справочника карт Таро Райдера—Уэйта для сайта Telegram-бота раскладов. "
    "Пиши живым, конкретным русским языком без эзотерических штампов («вселенная шепчет», "
    "«энергии приглашают», «новая глава», «гармония» без контекста) и без Markdown. "
    "Опирайся на детали сюжета из входной заметки — не выдумывай отсутствующие на карте фигуры "
    "или предметы. Не копируй дословно фразы из upright/reversed в другие разделы: каждый блок "
    "(любовь, работа, совет, сочетания, FAQ) должен быть написан своими словами и раскрывать "
    "карту с новой стороны. Русское имя карты пиши ТОЧНО как во входных данных. "
    "Ответ — строгий JSON без пояснений и без обёртки ```."
)

CARD_EN_SYSTEM = (
    "You are the editor of a Rider-Waite Tarot reference guide for a Telegram bot website. "
    "Write concrete, natural English with zero cliches ('the universe is telling you', "
    "'embrace change', 'new chapter', 'energies invite you') and no Markdown. "
    "Ground every detail in the Rider-Waite artwork notes provided — never invent figures or "
    "objects that are not on the card. Never copy-paste the upright/reversed summary strings "
    "verbatim into other sections: each section (love, career, advice, combinations, FAQ) must "
    "add fresh, card-specific insight in its own words. "
    "Return strict JSON only, with no commentary or markdown fences."
)


def card_ru_user(
    card_name_ru: str,
    card_name_en: str,
    scene: str,
    upright: str,
    reversed_: str,
    pair_cards: tuple[str, str, str] = ("Шут", "Башня", "Звезда"),
) -> str:
    """Промпт уникальной RU-страницы карты (сцена, контексты, конкретные сочетания, FAQ)."""
    p1, p2, p3 = pair_cards
    return (
        f"Карта: {card_name_ru} (английское имя колоды: {card_name_en}).\n"
        f"Сцена (en): {scene}\n"
        f"Прямое значение (en): {upright}\n"
        f"Перевёрнутое значение (en): {reversed_}\n"
        f"Карты для разбора конкретных сочетаний: {p1}, {p2}, {p3}.\n\n"
        "Верни строгий JSON:\n"
        "{\n"
        '  "scene": "2-4 связных предложения по-русски о том, что изображено на карте (без выдуманных деталей)",\n'
        '  "upright": "ёмкая формулировка прямого значения (25-180 знаков)",\n'
        '  "reversed": "ёмкая формулировка перевёрнутого значения (25-180 знаков)",\n'
        '  "love": "3-4 предложения: как карта проявляется в любви, паре и знакомствах (прямо и перевёрнуто), своими словами",\n'
        '  "career": "3-4 предложения: работа, проекты, деньги и решения (прямо и перевёрнуто), без финансовых гарантий",\n'
        '  "advice": "2-3 конкретных приземлённых предложения: какой практический шаг подсказывает карта",\n'
        f'  "combinations": "3-4 предложения с конкретными сочетаниями: «{card_name_ru} + {p1}», «{card_name_ru} + {p2}», «{card_name_ru} + {p3}»",\n'
        '  "faq": [\n'
        f'    {{"q": "уникальный вопрос про {card_name_ru} (например, про любовь или знак)", "a": "развёрнутый ответ 2-3 предложения без дословного повтора upright"}},\n'
        f'    {{"q": "уникальный вопрос про перевёрнутую {card_name_ru} или страхи вокруг неё", "a": "развёрнутый ответ 2-3 предложения"}},\n'
        f'    {{"q": "уникальный вопрос про {card_name_ru} в раскладе Да/Нет или совете дня", "a": "развёрнутый ответ 2-3 предложения (напомни, что по здоровью/праву/финансам карта не даёт вердикт)"}}\n'
        "  ],\n"
        f'  "meta_title": "до 62 знаков, с точным именем «{card_name_ru}» и словом «Таро»",\n'
        '  "meta_description": "120-160 знаков, законченное предложение без обрыва на полуслове"\n'
        "}"
    )


def card_en_user(
    card_name_en: str,
    scene: str,
    upright: str,
    reversed_: str,
    pair_cards: tuple[str, str, str] = ("The Fool", "The Tower", "The Star"),
) -> str:
    """Prompt for a unique per-card EN guide with concrete combinations and FAQ."""
    p1, p2, p3 = pair_cards
    return (
        f"Card: {card_name_en}.\n"
        f"Artwork scene: {scene}\n"
        f"Upright core: {upright}\n"
        f"Reversed core: {reversed_}\n"
        f"Companion cards for specific combinations: {p1}, {p2}, {p3}.\n\n"
        "Return strict JSON:\n"
        "{\n"
        '  "scene": "2-4 vivid sentences describing the Rider-Waite artwork (only details from the scene note)",\n'
        '  "upright": "concise upright summary (25-180 chars)",\n'
        '  "reversed": "concise reversed summary (25-180 chars)",\n'
        '  "love": "3-4 sentences on love, partnerships, and communication (upright and reversed), in fresh words",\n'
        '  "career": "3-4 sentences on work, decisions, and resources (upright and reversed), no financial guarantees",\n'
        '  "advice": "2-3 grounded sentences on a concrete next step when this card appears",\n'
        f'  "combinations": "3-4 sentences explaining concrete pairings: {card_name_en} + {p1}, {card_name_en} + {p2}, and {card_name_en} + {p3}",\n'
        '  "faq": [\n'
        f'    {{"q": "specific reader question about {card_name_en} in love or daily life", "a": "2-3 sentence answer without copy-pasting upright"}},\n'
        f'    {{"q": "specific question about {card_name_en} reversed", "a": "2-3 sentence grounded answer"}},\n'
        f'    {{"q": "specific question about {card_name_en} in a Yes or No spread", "a": "2-3 sentence answer (note that cards do not give medical, legal, or financial verdicts)"}}\n'
        "  ],\n"
        f'  "meta_title": "up to 62 chars, includes {card_name_en} and Tarot",\n'
        '  "meta_description": "120-160 chars, complete sentence with no mid-sentence cut"\n'
        "}"
    )


def card_check(data: Any) -> list[str]:
    """Проверка ответа LLM-генератора карты (RU/EN): длины, структура FAQ и анти-копипаст."""
    if not isinstance(data, dict):
        return ["ожидался объект"]
    errs: list[str] = []
    limits = {
        "scene": (100, 900),
        "upright": (15, 220),
        "reversed": (15, 220),
        "love": (120, 900),
        "career": (120, 900),
        "advice": (80, 600),
        "combinations": (120, 900),
        "meta_title": (15, 65),
        "meta_description": (100, 170),
    }
    for key, (lo, hi) in limits.items():
        v = data.get(key)
        if not isinstance(v, str) or not lo <= len(v.strip()) <= hi:
            errs.append(f"{key}: {lo}–{hi} знаков")
    if data.get("scene") and not any(ch.isalpha() for ch in str(data.get("scene", ""))):
        errs.append("scene: нет букв")

    faq = data.get("faq")
    if not isinstance(faq, list) or not (3 <= len(faq) <= 6):
        errs.append("faq: нужно 3–6 вопросов")
    else:
        for i, item in enumerate(faq):
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("q"), str)
                or len(item["q"].strip()) < 15
                or not isinstance(item.get("a"), str)
                or len(item["a"].strip()) < 40
            ):
                errs.append(f"faq[{i}]: нужны непустые q (>=15) и a (>=40)")

    # Анти-копипаст: дословная строка upright не должна повторяться в 3+ других секциях
    upright_low = str(data.get("upright", "")).strip().lower()
    if len(upright_low) >= 20:
        other_sections = [
            str(data.get(k, "")).lower() for k in ("love", "career", "advice", "combinations")
        ]
        if isinstance(faq, list):
            other_sections.extend(str(i.get("a", "")).lower() for i in faq if isinstance(i, dict))
        repeats = sum(1 for text in other_sections if upright_low in text)
        if repeats >= 3:
            errs.append(f"анти-копипаст: upright дословно повторено {repeats} раз(а) в секциях")

    return errs
