"""Spread catalog and metadata for Destiny Oracle Tarot formats."""

from __future__ import annotations

from dataclasses import dataclass

SPREAD_CARD_OF_DAY = "card_of_the_day"
SPREAD_CLASSIC = "past_present_future"
SPREAD_YES_NO = "yes_no"
SPREAD_CHOICE = "choice_ab"
SPREAD_LOVE_DEEP = "love_deep"
SPREAD_FOLLOWUP = "followup"
SPREAD_YEAR_2027 = "year_2027"
SPREAD_PAIR = "pair_mirror"
SPREAD_PAIR_DEEP = "pair_mirror_deep"
SPREAD_WEEKLY = "weekly_wrapped"

SPREAD_ORDER: tuple[str, ...] = (
    SPREAD_YES_NO,
    SPREAD_CLASSIC,
    SPREAD_CHOICE,
    SPREAD_LOVE_DEEP,
)


@dataclass(frozen=True)
class SpreadSpec:
    """Definition of a Tarot spread format, its SKU, cards, and prompt rules."""

    key: str
    sku: str
    emoji: str
    card_count: int
    allow_free: bool
    positions_en: tuple[str, ...]
    positions_ru: tuple[str, ...]
    title_en: str
    title_ru: str
    short_desc_en: str
    short_desc_ru: str
    question_prompt_en: str
    question_prompt_ru: str
    default_question_en: str
    default_question_ru: str
    prompt_instructions: str


_SPREADS: dict[str, SpreadSpec] = {
    SPREAD_YES_NO: SpreadSpec(
        key=SPREAD_YES_NO,
        sku="yes_no",
        emoji="⚡",
        card_count=1,
        allow_free=True,
        positions_en=("Direct Answer",),
        positions_ru=("Прямой ответ",),
        title_en="Yes / No (1 card)",
        title_ru="Да / Нет (1 карта)",
        short_desc_en="Quick 1-card Yes/No/Conditional answer with key reason and action step",
        short_desc_ru="Быстрый ответ Да/Нет/При условии по 1 карте с ключевой причиной и советом",
        question_prompt_en=(
            "⚡ Yes / No (1 card)\n\n"
            "Send a question that can be answered Yes or No "
            "(up to 300 characters), or tap below to run a general check:"
        ),
        question_prompt_ru=(
            "⚡ Расклад «Да / Нет» (1 карта)\n\n"
            "Напишите вопрос, на который нужен чёткий ответ «Да» или «Нет» "
            "(до 300 символов), или нажмите кнопку ниже:"
        ),
        default_question_en="Should I move forward with my main plan right now?",
        default_question_ru="Стоит ли мне сейчас двигаться вперёд с главным текущим планом?",
        prompt_instructions=(
            "Give a focused, decisive 1-card answer (~140-210 words). "
            "If the card is marked (Reversed), interpret its inward lesson, delay, "
            "shadow aspect, or block thoughtfully — never as doom.\n\n"
            "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
            "⚡ Verdict — start with a clear YES, NO, or CONDITIONAL YES/NO and one-sentence essence\n"
            "🃏 Card Meaning — how this card (and orientation) drives that answer\n"
            "🧭 Practical Advice — 1 concrete next step"
        ),
    ),
    SPREAD_CLASSIC: SpreadSpec(
        key=SPREAD_CLASSIC,
        sku="full_reading",
        emoji="🔮",
        card_count=3,
        allow_free=True,
        positions_en=("Past", "Present", "Future"),
        positions_ru=("Прошлое", "Настоящее", "Будущее"),
        title_en="Past • Present • Future (3 cards)",
        title_ru="Прошлое • Настоящее • Будущее (3 карты)",
        short_desc_en=(
            "3-card spread (Past • Present • Future) tailored to your topic or personal question"
        ),
        short_desc_ru=(
            "Расклад из 3 карт (Прошлое • Настоящее • Будущее) под вашу тему или личный вопрос"
        ),
        question_prompt_en=(
            "🔮 Past • Present • Future (3 cards)\n\n"
            "Send your personal question (up to 300 characters) or tap below:"
        ),
        question_prompt_ru=(
            "🔮 Расклад «Прошлое • Настоящее • Будущее» (3 карты)\n\n"
            "Напишите свой вопрос (до 300 символов) или нажмите кнопку ниже:"
        ),
        default_question_en="What core energy and key developments are shaping my near future?",
        default_question_ru="Какая главная динамика и ключевые тенденции ждут меня в ближайший период?",
        prompt_instructions=(
            "Interpret every card in direct connection to the seeker's topic and question "
            "(~260-360 words). If a card is marked (Reversed), interpret its inward lesson, "
            "delay, shadow aspect, or block thoughtfully — never as doom.\n\n"
            "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
            "🕰 Past — root causes behind this situation\n"
            "✨ Present — active dynamic, tension, or resource right now\n"
            "🌅 Future — likely trajectory if the current course continues\n"
            "🔮 Synthesis — weave all 3 cards together into a clear answer to the question\n"
            "🧭 Practical Advice — 2 concrete, realistic steps the seeker can take"
        ),
    ),
    SPREAD_CHOICE: SpreadSpec(
        key=SPREAD_CHOICE,
        sku="choice_ab",
        emoji="⚖️",
        card_count=3,
        allow_free=True,
        positions_en=("Option A", "Option B", "Hidden Factor"),
        positions_ru=("Вариант А", "Вариант Б", "Скрытый фактор"),
        title_en="Choice A vs B (3 cards)",
        title_ru="Выбор А или Б (3 карты)",
        short_desc_en="3-card comparison of Option A, Option B, and the Hidden Factor between them",
        short_desc_ru="Сравнение вариантов А и Б по 3 картам плюс скрытый фактор выбора",
        question_prompt_en=(
            "⚖️ Choice A vs B (3 cards)\n\n"
            "Describe the two options you are choosing between (e.g. Option A vs Option B, "
            "up to 300 characters), or tap below:"
        ),
        question_prompt_ru=(
            "⚖️ Расклад «Выбор А или Б» (3 карты)\n\n"
            "Опишите два варианта, между которыми выбираете (например, «остаться или уйти», "
            "до 300 символов), или нажмите кнопку ниже:"
        ),
        default_question_en="What separates Option A and Option B right now, and what should guide my choice?",
        default_question_ru="В чём ключевая разница между вариантом А и вариантом Б и на что опереться при выборе?",
        prompt_instructions=(
            "Analyze the decision across all 3 cards in direct connection to the seeker's choice "
            "(~260-360 words). If a card is marked (Reversed), interpret its inward lesson, delay, "
            "shadow aspect, or risk thoughtfully — never as doom.\n\n"
            "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
            "🅰️ Option A — likely energy, gains, and trade-offs of path A\n"
            "🅱️ Option B — likely energy, gains, and trade-offs of path B\n"
            "👁 Hidden Factor — unseen motive, blind spot, or external influence\n"
            "⚖️ Synthesis — clear comparison pointing out which path aligns best and why\n"
            "🧭 Practical Advice — 2 concrete steps before committing"
        ),
    ),
    SPREAD_LOVE_DEEP: SpreadSpec(
        key=SPREAD_LOVE_DEEP,
        sku="love_deep",
        emoji="❤️",
        card_count=5,
        allow_free=False,
        positions_en=(
            "Your Feelings",
            "Their Feelings",
            "The Bond",
            "Main Obstacle",
            "Near Outlook",
        ),
        positions_ru=(
            "Ваши чувства",
            "Чувства партнёра",
            "Связь между вами",
            "Главное препятствие",
            "Перспектива",
        ),
        title_en="Deep Love (5 cards)",
        title_ru="Глубокий разбор любви (5 карт)",
        short_desc_en="Deep 5-card relationship spread: your feelings, theirs, bond, obstacle & outlook",
        short_desc_ru="Глубокий расклад из 5 карт: ваши чувства, партнёр, связь, барьер и перспектива",
        question_prompt_en=(
            "❤️ Deep Love (5 cards • Stars only)\n\n"
            "Share brief context or your question about the relationship (up to 300 characters), "
            "or tap below to start:"
        ),
        question_prompt_ru=(
            "❤️ Глубокий разбор любви (5 карт • только за Stars)\n\n"
            "Напишите ваш вопрос или контекст про отношения (до 300 символов), "
            "либо нажмите кнопку ниже:"
        ),
        default_question_en=(
            "What is truly happening between us right now, what blocks closeness, and where is this heading?"
        ),
        default_question_ru=(
            "Что на самом деле происходит между нами, что мешает сближению и какова ближайшая перспектива?"
        ),
        prompt_instructions=(
            "Deliver a nuanced, empathetic 5-card relationship reading (~340-460 words). "
            "If a card is marked (Reversed), interpret its inward lesson, hesitation, "
            "vulnerability, or emotional block thoughtfully — never as doom.\n\n"
            "Use plain text and emoji section markers ONLY (do NOT use ** or _ markdown):\n"
            "💗 Your Feelings — what you genuinely seek or hold back\n"
            "💞 Their Feelings — their inner stance, expectations, and emotional signal\n"
            "🔗 The Bond — the core dynamic connecting you two\n"
            "🧱 Main Obstacle — friction pattern or unspoken fear to address\n"
            "🌅 Near Outlook — how the connection develops if current patterns stay\n"
            "🔮 Synthesis — unified takeaway answering the seeker's question\n"
            "🧭 Practical Advice — 2 grounded steps for healthy clarity and action"
        ),
    ),
}

_SKU_TO_SPREAD: dict[str, str] = {spec.sku: spec.key for spec in _SPREADS.values()}

_LEGACY_DISPLAY_NAMES: dict[str, dict[str, str]] = {
    SPREAD_CARD_OF_DAY: {"ru": "Карта дня", "en": "Card of the Day"},
    SPREAD_FOLLOWUP: {"ru": "Доп. карта-уточнение", "en": "Clarifying Card"},
    SPREAD_YEAR_2027: {
        "ru": "Прогноз на 2027 год (4 сферы)",
        "en": "2027 Year Forecast (4 Spheres)",
    },
    SPREAD_PAIR: {
        "ru": "Зеркало связи (парный расклад)",
        "en": "Mirror of Bond (Pair Reading)",
    },
    SPREAD_PAIR_DEEP: {
        "ru": "Глубокий парный расклад",
        "en": "Deep Pair Reading",
    },
    SPREAD_WEEKLY: {
        "ru": "Итог недели (7 карт)",
        "en": "Weekly Tarot Wrapped (7 cards)",
    },
}


def is_valid_spread(spread_key: str | None) -> bool:
    return isinstance(spread_key, str) and spread_key in _SPREADS


def get_spread(spread_key: str | None) -> SpreadSpec:
    if isinstance(spread_key, str) and spread_key in _SPREADS:
        return _SPREADS[spread_key]
    return _SPREADS[SPREAD_CLASSIC]


def get_spread_by_sku(sku: str | None) -> SpreadSpec:
    if isinstance(sku, str) and sku in _SKU_TO_SPREAD:
        return _SPREADS[_SKU_TO_SPREAD[sku]]
    return _SPREADS[SPREAD_CLASSIC]


def spread_display_name(spread_key: str, lang: str) -> str:
    norm_lang = "ru" if (lang or "").strip().lower().startswith("ru") else "en"
    if spread_key in _LEGACY_DISPLAY_NAMES:
        return _LEGACY_DISPLAY_NAMES[spread_key][norm_lang]
    if spread_key in _SPREADS:
        spec = _SPREADS[spread_key]
        return spec.title_ru if norm_lang == "ru" else spec.title_en
    return spread_key


def spread_card_count(spread_key: str) -> int:
    if spread_key in (SPREAD_CARD_OF_DAY, SPREAD_FOLLOWUP):
        return 1
    if spread_key in (SPREAD_YEAR_2027, SPREAD_PAIR, SPREAD_PAIR_DEEP):
        return 4
    if spread_key == SPREAD_WEEKLY:
        return 7
    if spread_key in _SPREADS:
        return _SPREADS[spread_key].card_count
    return 3
