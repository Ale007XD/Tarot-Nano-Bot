"""Конфигурация SEO-движка: читает site/config.json (сайт), определяет языки, пути и карты.

Карты берутся из bot/content/card_notes.json — редакционные заметки по 78 картам
(сцена по изображению колоды + значения), тот же источник, что и у бота в промптах.
На сайт идут только карты с заметками; данные пользователей в SEO-конвейер не попадают
никогда — в промпты и на страницы кладётся только контент репозитория.

Колода и имена файлов зеркалируют bot/tools/tarot_tools.py (статический источник);
изменения там требуют синхронизации здесь — assert ниже ловит расхождение длины.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "site"
GENERATED_DIR = SITE_DIR / "generated"
CARD_NOTES_PATH = ROOT / "bot" / "content" / "card_notes.json"
ASSETS_CARDS_DIR = ROOT / "assets" / "cards"

BASE_LANGS = ("ru", "en")
OG_LOCALES = {"ru": "ru_RU", "en": "en_US"}
LANG_NAMES = {"ru": "Русский", "en": "English"}

# --- зеркало bot/tools/tarot_tools.py (FULL_DECK + CARD_FILES) ---
MAJOR_ARCANA: tuple[str, ...] = (
    "The Fool",
    "The Magician",
    "The High Priestess",
    "The Empress",
    "The Emperor",
    "The Hierophant",
    "The Lovers",
    "The Chariot",
    "Strength",
    "The Hermit",
    "Wheel of Fortune",
    "Justice",
    "The Hanged Man",
    "Death",
    "Temperance",
    "The Devil",
    "The Tower",
    "The Star",
    "The Moon",
    "The Sun",
    "Judgement",
    "The World",
)
SUITS: tuple[str, ...] = ("Wands", "Cups", "Swords", "Pentacles")
RANKS: tuple[str, ...] = (
    "Ace",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Page",
    "Knight",
    "Queen",
    "King",
)
FULL_DECK: tuple[str, ...] = MAJOR_ARCANA + tuple(
    f"{rank} of {suit}" for suit in SUITS for rank in RANKS
)

_MAJOR_FILES: tuple[str, ...] = (
    "the_fool.jpg",
    "the_magician.jpg",
    "the_high_priestess.jpg",
    "the_empress.jpg",
    "the_emperor.jpg",
    "the_hierophant.jpg",
    "the_lovers.jpg",
    "the_chariot.jpg",
    "strength.jpg",
    "the_hermit.jpg",
    "wheel_of_fortune.jpg",
    "justice.jpg",
    "the_hanged_man.jpg",
    "death.jpg",
    "temperance.jpg",
    "the_devil.jpg",
    "the_tower.jpg",
    "the_star.jpg",
    "the_moon.jpg",
    "the_sun.jpg",
    "judgement.jpg",
    "the_world.jpg",
)
_SUIT_PREFIX = {"Wands": "wands", "Cups": "cups", "Swords": "swords", "Pentacles": "pentacles"}
CARD_FILES: tuple[str, ...] = _MAJOR_FILES + tuple(
    f"{_SUIT_PREFIX[suit]}{i + 1:02d}.jpg" for suit in SUITS for i in range(len(RANKS))
)
assert len(FULL_DECK) == 78 and len(CARD_FILES) == 78  # noqa: S101

# Русские имена карт (заголовки ru-страниц и промпты ru-генерации).
_RANKS_RU = (
    "Туз",
    "Двойка",
    "Тройка",
    "Четвёрка",
    "Пятёрка",
    "Шестёрка",
    "Семёрка",
    "Восьмёрка",
    "Девятка",
    "Десятка",
    "Паж",
    "Рыцарь",
    "Королева",
    "Король",
)
_SUITS_RU_GEN = {"Wands": "Жезлов", "Cups": "Кубков", "Swords": "Мечей", "Pentacles": "Пентаклей"}
CARD_NAMES_RU: dict[str, str] = {
    "The Fool": "Шут",
    "The Magician": "Маг",
    "The High Priestess": "Верховная Жрица",
    "The Empress": "Императрица",
    "The Emperor": "Император",
    "The Hierophant": "Иерофант",
    "The Lovers": "Влюблённые",
    "The Chariot": "Колесница",
    "Strength": "Сила",
    "The Hermit": "Отшельник",
    "Wheel of Fortune": "Колесо Фортуны",
    "Justice": "Справедливость",
    "The Hanged Man": "Повешенный",
    "Death": "Смерть",
    "Temperance": "Умеренность",
    "The Devil": "Дьявол",
    "The Tower": "Башня",
    "The Star": "Звезда",
    "The Moon": "Луна",
    "The Sun": "Солнце",
    "Judgement": "Суд",
    "The World": "Мир",
    **{
        f"{rank} of {suit}": f"{_RANKS_RU[i]} {_SUITS_RU_GEN[suit]}"
        for suit in SUITS
        for i, rank in enumerate(RANKS)
    },
}

# --- расклады (зеркало bot/services/spreads.py: ключи и позиции) ---
SPREADS: dict[str, dict[str, Any]] = {
    "yes_no": {
        "slug": "yes-no",
        "title": {"ru": "Да / Нет (1 карта)", "en": "Yes / No (1 card)"},
        "card_count": 1,
        "positions": {"ru": ("Прямой ответ",), "en": ("Direct Answer",)},
        "example": {
            "ru": "Стоит ли мне сейчас двигаться вперёд с главным текущим планом?",
            "en": "Should I move forward with my main plan right now?",
        },
    },
    "past_present_future": {
        "slug": "past-present-future",
        "title": {
            "ru": "Прошлое • Настоящее • Будущее (3 карты)",
            "en": "Past • Present • Future (3 cards)",
        },
        "card_count": 3,
        "positions": {
            "ru": ("Прошлое", "Настоящее", "Будущее"),
            "en": ("Past", "Present", "Future"),
        },
        "example": {
            "ru": "Какая главная динамика и ключевые тенденции ждут меня в ближайший период?",
            "en": "What core energy and key developments are shaping my near future?",
        },
    },
    "choice_ab": {
        "slug": "choice-a-b",
        "title": {"ru": "Выбор А или Б (3 карты)", "en": "Choice A vs B (3 cards)"},
        "card_count": 3,
        "positions": {
            "ru": ("Вариант А", "Вариант Б", "Скрытый фактор"),
            "en": ("Option A", "Option B", "Hidden Factor"),
        },
        "example": {
            "ru": "В чём ключевая разница между вариантом А и вариантом Б и на что опереться при выборе?",
            "en": "What separates Option A and Option B right now, and what should guide my choice?",
        },
    },
    "love_deep": {
        "slug": "love-deep",
        "title": {"ru": "Глубокий разбор любви (5 карт)", "en": "Deep Love (5 cards)"},
        "card_count": 5,
        "positions": {
            "ru": (
                "Ваши чувства",
                "Чувства партнёра",
                "Связь между вами",
                "Главное препятствие",
                "Перспектива",
            ),
            "en": ("Your Feelings", "Their Feelings", "The Bond", "Main Obstacle", "Near Outlook"),
        },
        "example": {
            "ru": "Что на самом деле происходит между нами, что мешает сближению и какова ближайшая перспектива?",
            "en": "What is truly happening between us right now, what blocks closeness, and where is this heading?",
        },
    },
}


def card_slug(name: str) -> str:
    """Имя карты → слаг URL: 'The High Priestess' → 'the-high-priestess'."""
    return name.lower().replace(" ", "-").replace("'", "")


def card_file(name: str) -> str:
    """Имя карты → файл изображения (зеркало CARD_FILES из tarot_tools)."""
    idx = FULL_DECK.index(name)
    return CARD_FILES[idx]


@dataclass(frozen=True)
class Card:
    """Карта с редакционной заметкой (источник ru/en-страниц)."""

    name: str
    slug: str
    file: str
    scene: str
    upright: str
    reversed_: str

    @property
    def is_major(self) -> bool:
        return self.name in MAJOR_ARCANA

    def name_ru(self) -> str:
        return CARD_NAMES_RU.get(self.name, self.name)

    def name_for(self, lang: str) -> str:
        return self.name_ru() if lang == "ru" else self.name


def load_cards() -> tuple[Card, ...]:
    """Все карты с заметками из card_notes.json (правило сайта: без заметки — нет страницы)."""
    data = json.loads(CARD_NOTES_PATH.read_text(encoding="utf-8"))["cards"]
    out: list[Card] = []
    for name in FULL_DECK:
        note = data.get(name)
        if not note:
            continue
        out.append(
            Card(
                name=name,
                slug=card_slug(name),
                file=card_file(name),
                scene=str(note.get("scene", "")).strip(),
                upright=str(note.get("upright", "")).strip(),
                reversed_=str(note.get("reversed", "")).strip(),
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class Config:
    """Всё, что нужно модулям движка. Аналог Site из scripts/build_site.py, но без рендера."""

    brand: str
    bot_username: str
    site_url: str  # без хвостового /
    repo_url: str
    channel_url: str = ""
    chat_url: str = ""
    support_url: str = ""
    miniapp_path: str = "/app/"
    langs: tuple[str, ...] = BASE_LANGS
    cards: tuple[Card, ...] = ()

    @property
    def base(self) -> str:
        return self.site_url

    def content(self, lang: str) -> dict[str, Any]:
        return json.loads((SITE_DIR / "content" / f"{lang}.json").read_text(encoding="utf-8"))

    def url(self, path: str) -> str:
        return f"{self.site_url}/{path.lstrip('/')}"

    def bot_url(self, tag: str) -> str:
        return f"https://t.me/{self.bot_username}?start={tag}"


def load() -> Config:
    """Конфиг из site/config.json; языки сайта — ru/en (экстра-языков нет)."""
    cfg = json.loads((SITE_DIR / "config.json").read_text(encoding="utf-8"))
    forced = [x.strip() for x in os.environ.get("SEO_LANGS", "").split(",") if x.strip()]
    langs = tuple(forced) if forced else BASE_LANGS
    return Config(
        brand=str(cfg["brand"]),
        bot_username=str(cfg["bot_username"]),
        site_url=str(cfg["site_url"]).rstrip("/"),
        repo_url=str(cfg.get("repo_url", "")),
        channel_url=str(cfg.get("channel_url", "")),
        chat_url=str(cfg.get("chat_url", "")),
        support_url=str(cfg.get("support_url", "")),
        miniapp_path=str(cfg.get("miniapp_path", "/app/")),
        langs=langs,
        cards=load_cards(),
    )
