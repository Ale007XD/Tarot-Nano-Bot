"""Prompt helpers, topic catalog, and question sanitization for Tarot spreads."""

from __future__ import annotations

MAX_QUESTION_LENGTH = 300

TOPIC_KEYS: tuple[str, ...] = ("love", "career", "choice", "general", "custom")

_TOPIC_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        "love": "❤️ Отношения и любовь",
        "career": "💼 Карьера и финансы",
        "choice": "⚖️ Важный выбор",
        "general": "🔮 Общий прогноз",
        "custom": "✍️ Свой вопрос",
    },
    "en": {
        "love": "❤️ Love & Relationships",
        "career": "💼 Career & Finances",
        "choice": "⚖️ Difficult Choice",
        "general": "🔮 General Outlook",
        "custom": "✍️ My Question",
    },
}

_TOPIC_QUESTIONS: dict[str, dict[str, str]] = {
    "ru": {
        "love": "Что происходит в моих отношениях и на чём важно сосредоточиться для гармонии?",
        "career": "Какие возможности, риски и правильный фокус сейчас в моей работе и финансах?",
        "choice": "Что поможет мне принять взвешенное и верное решение в ситуации важного выбора?",
        "general": "Какая главная динамика и ключевые тенденции ждут меня в ближайший период?",
        "custom": "Что сейчас важнее всего увидеть и понять в моей текущей ситуации?",
    },
    "en": {
        "love": "What is unfolding in my relationships, and where should I focus for harmony?",
        "career": "What opportunities, risks, and best next focus exist in my career and finances?",
        "choice": "What insight will help me make a wise, grounded decision at this crossroads?",
        "general": "What core energy and key developments are shaping my near future?",
        "custom": "What is most important for me to understand about my current situation?",
    },
}


def normalize_lang(language: str | None) -> str:
    """Normalize user language code to supported prompt locales ('ru' or 'en')."""
    code = (language or "").strip().lower()
    return "ru" if code.startswith("ru") else "en"


def language_instruction(language: str | None) -> str:
    """Return an explicit, idiomatic language instruction for the LLM prompt."""
    if normalize_lang(language) == "ru":
        return (
            "Russian (natural, idiomatic Russian; translate Rider-Waite Tarot card names "
            "naturally into Russian)"
        )
    return "English (natural, clear English)"


def sanitize_question(raw: str | None, max_len: int = MAX_QUESTION_LENGTH) -> str:
    """Clean user input to neutralize nano_vm `$` substitution and delimiter breakout."""
    if not raw:
        return ""

    # Drop ASCII control chars except whitespace tabs/newlines before normalization
    filtered = "".join(ch for ch in raw if ord(ch) >= 32 or ch in ("\t", "\n", "\r"))
    # Neutralize `$` so nano_vm prompt substitution never expands user-typed `$var`
    filtered = filtered.replace("$", "\uff04")
    # Strip angle brackets to prevent closing <user_question> wrapper tags
    filtered = filtered.replace("<", "").replace(">", "")
    collapsed = " ".join(filtered.split())

    if max_len > 0 and len(collapsed) > max_len:
        collapsed = collapsed[:max_len].rstrip()
    return collapsed


def topic_label(topic: str | None, language: str | None = "en") -> str:
    """Return localized display label for a topic key."""
    lang = normalize_lang(language)
    key = topic if topic in TOPIC_KEYS else "general"
    return _TOPIC_LABELS[lang][key]


def resolve_topic_and_question(
    topic: str | None,
    question: str | None,
    language: str | None = "en",
) -> tuple[str, str, str]:
    """Resolve non-empty (topic_key, localized_label, sanitized_question)."""
    lang = normalize_lang(language)
    cleaned_question = sanitize_question(question)
    if cleaned_question:
        key = topic if topic in TOPIC_KEYS else "custom"
        return key, _TOPIC_LABELS[lang][key], cleaned_question

    key = topic if topic in TOPIC_KEYS else "general"
    return key, _TOPIC_LABELS[lang][key], _TOPIC_QUESTIONS[lang][key]


def extract_inline_question(command_text: str | None) -> str | None:
    """Extract optional inline question text after `/full_reading <question>`."""
    if not command_text:
        return None
    parts = command_text.strip().split(maxsplit=1)
    if len(parts) < 2:
        return None
    cleaned = sanitize_question(parts[1])
    return cleaned or None
