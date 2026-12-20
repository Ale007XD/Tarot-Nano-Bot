"""Подбор ключевых фраз: python -m seo keywords [--refresh] [--out seo/keywords] [--min-score 30].

Семантика строится вокруг страниц, которые реально существуют (кэш site/generated/):
матрица «карта × интент × язык» + «расклад × интент × язык» + бот-ключи лендинга
и сезонные ключи аркана-2027. Объём запроса из API не берётся (платно): вместо
абсолютных чисел — «оценка приоритета» 0–100 из бесплатных и проверяемых сигналов.

Сигналы оценки:
  • базовый спрос интента (шаблоны «значение карты N» имеют устойчивый спрос);
  • вес аркана: Старшие Арканы ищут заметнее младших (мажор +10, минор +4);
  • близость к контенту: имя карты в фразе (+6);
  • конкуренция: чем длиннее и специфичнее фраза, тем ниже конкуренция (long-tail);
  • живой спрос: фраза реально встречается в автоподсказках (+15).

Расширение --refresh — живые автоподсказки, бесплатно и без ключей: Google Suggest и
DuckDuckGo (все языки), Яндекс suggest-ff (ru — семантика именно Яндекса). Офлайн —
только матрица-база; сбой источника тихо пропускается.

Выход: seo/keywords/<lang>.json и keywords.csv; обновляет еженедельный seo.yml.
"""

import argparse
import csv
import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

from seo import engines, generated
from seo.config import Config
from seo.config import load as load_config

logger = logging.getLogger(__name__)

# Интенты карт: (шаблон ru, шаблон en, вес спроса 0-40)
_CARD_INTENTS = [
    ("значение карты {card} таро", "{card} tarot card meaning", 40),
    ("{card} таро значение", "{card} tarot meaning", 36),
    ("карта {card} значение в любви", "{card} tarot card love meaning", 26),
    ("перевёрнутая карта {card}", "reversed {card} tarot card", 22),
]
# Интенты раскладов — привязаны к конкретному слагу (page-цель известна заранее)
_SPREAD_KEYS = [
    ("да", "yes-no", "да или нет таро", "yes or no tarot", 38),
    ("три", "past-present-future", "расклад таро на три карты", "three card tarot spread", 34),
    ("любовь", "love-deep", "расклад на любовь таро", "love tarot reading", 32),
    ("выбор", "choice-a-b", "расклад на выбор между двумя", "tarot spread for decision making", 20),
]
# Бот-ключи лендинга: (ru, en, вес)
_BOT_KEYS = [
    ("значение карт таро", "tarot card meanings", 34),
    ("таро телеграм бот", "tarot telegram bot", 30),
    ("бот расклад таро бесплатно", "free tarot reading telegram", 26),
    ("карта таро дня", "tarot card of the day", 24),
]
# Сезонные ключи аркана-2027 → сезонная страница
_SEASON_KEYS = [
    ("аркан года 2027", "tarot 2027 arcana", 42),
    ("таро прогноз на 2027 год", "tarot reading for 2027", 38),
    ("мой аркан 2027", "my 2027 tarot card", 30),
]
_LANG_CODES = {"ru": "ru", "en": "en"}


@dataclass
class Keyword:
    """Ключевая фраза с оценкой приоритета и привязкой к странице сайта."""

    phrase: str
    lang: str
    intent: str
    score: int
    page: str  # целевая страница (путь на сайте)
    source: str  # base | suggest
    entity: str = ""  # слаг карты/расклада (пусто — лендинг/сезонная)

    @property
    def row(self) -> list[str]:
        return [self.lang, self.phrase, self.score, self.page, self.intent, self.source]


def _arcana_weight(cfg: Config, slug: str) -> int:
    card = next((c for c in cfg.cards if c.slug == slug), None)
    if card is None:
        return 0
    return 10 if card.is_major else 4


def _closeness(cfg: Config, slug: str, phrase: str) -> int:
    """Имя карты в фразе — ключ ближе к нашему контенту."""
    card = next((c for c in cfg.cards if c.slug == slug), None)
    if card is None:
        return 0
    for name in (card.name, card.name_ru()):
        if name.lower() in phrase.lower():
            return 6
    return 0


def _competition_weight(phrase: str) -> int:
    """Специфичность = ниже конкуренция: 0–15 за длину фразы и уточнения."""
    w = min(10, len(phrase.split()) - 1)
    if re.search(r"[а-яё]{6,}|[a-z]{6,}", phrase.lower()):
        w += 3
    if len(phrase) > 30:
        w += 2
    return min(15, w)


def base_matrix(cfg: Config) -> list[Keyword]:
    """Базовая матрица: карта × интент × язык (только карты с кэшем) + расклады + лендинг."""
    out: list[Keyword] = []
    for lang in cfg.langs:
        for card in cfg.cards:
            if not generated.load("cards", lang, card.slug):
                continue  # страницы нет — карта ключей её не обещает
            name = card.name_for(lang)
            for ru_t, en_t, demand in _CARD_INTENTS:
                tpl = ru_t if lang == "ru" else en_t
                phrase = tpl.format(card=name)
                score = (
                    demand
                    + _arcana_weight(cfg, card.slug)
                    + _closeness(cfg, card.slug, phrase)
                    + _competition_weight(phrase)
                )
                out.append(
                    Keyword(
                        phrase=phrase,
                        lang=lang,
                        intent=tpl.format(card="{card}"),
                        score=min(100, score),
                        page=f"{lang}/cards/{card.slug}/",
                        source="base",
                        entity=card.slug,
                    )
                )
        for _, slug, ru_p, en_p, demand in _SPREAD_KEYS:
            phrase = ru_p if lang == "ru" else en_p
            out.append(
                Keyword(
                    phrase=phrase,
                    lang=lang,
                    intent="spread",
                    score=min(100, demand + _competition_weight(phrase)),
                    page=f"{lang}/spreads/{slug}/",
                    source="base",
                    entity=slug,
                )
            )
        for ru_p, en_p, demand in _BOT_KEYS:
            phrase = ru_p if lang == "ru" else en_p
            out.append(
                Keyword(
                    phrase=phrase,
                    lang=lang,
                    intent="bot",
                    score=min(100, demand + _competition_weight(phrase)),
                    page=f"{lang}/index.html",
                    source="base",
                )
            )
        for ru_p, en_p, demand in _SEASON_KEYS:
            phrase = ru_p if lang == "ru" else en_p
            out.append(
                Keyword(
                    phrase=phrase,
                    lang=lang,
                    intent="season",
                    score=min(100, demand + _competition_weight(phrase)),
                    page=f"{lang}/arcana-2027/",
                    source="base",
                )
            )
    return out


def suggest_google(http: httpx.Client, query: str, lang: str) -> list[str]:
    """Google Suggest (client=firefox — открытый endpoint, без ключа)."""
    try:
        r = http.get(
            "https://suggestqueries.google.com/complete/search",
            params={"client": "firefox", "hl": _LANG_CODES.get(lang, "en"), "q": query},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        return [
            s
            for s in (data[1] if isinstance(data, list) and len(data) > 1 else [])
            if isinstance(s, str)
        ][:10]
    except (httpx.HTTPError, ValueError, IndexError):
        return []


def suggest_ddg(http: httpx.Client, query: str) -> list[str]:
    """DuckDuckGo autocomplete (локальные формулировки находит лучше Google)."""
    try:
        r = http.get(
            "https://duckduckgo.com/ac/",
            params={"q": query, "type": "list"},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
            return [s for s in data[1] if isinstance(s, str)][:10]
        return []
    except (httpx.HTTPError, ValueError, IndexError):
        return []


def _seed_for_suggest(cfg: Config, lang: str) -> list[tuple[str, dict[str, Any]]]:
    """Сиды для автоподсказок: главные интенты карт с кэшем + бот-интенты."""
    seeds: list[tuple[str, dict[str, Any]]] = []
    for card in cfg.cards:
        if not generated.load("cards", lang, card.slug):
            continue
        name = card.name_for(lang)
        seed_tpl = "значение карты {} таро" if lang == "ru" else "{} tarot card meaning"
        seeds.append(
            (seed_tpl.format(name), {"entity": card.slug, "page": f"{lang}/cards/{card.slug}/"})
        )
    seeds.append(
        (
            "значение карт таро" if lang == "ru" else "tarot card meanings",
            {"entity": "", "page": f"{lang}/index.html"},
        )
    )
    seeds.append(
        (
            "аркан 2027" if lang == "ru" else "tarot 2027",
            {"entity": "", "page": f"{lang}/arcana-2027/"},
        )
    )
    return seeds


# Подсказка без этих слов — шум, даже если формально связана с темой
_TAROT_WORDS = re.compile(
    r"таро|карт|карты|карта|расклад|аркан|гадан|значен|любов|прошл|будущ|выбор|да или нет|предсказан|гороскоп|колода|"
    r"tarot|card|spread|arcana|reading|meaning|deck|draw|predict|oracle|divination",
    re.IGNORECASE,
)


def refresh_suggest(cfg: Config, base: list[Keyword]) -> list[Keyword]:
    """Живое расширение автоподсказками; сетевые ошибки тихо пропускаем (офлайн — норма)."""
    extra: list[Keyword] = []
    known = {k.phrase.lower() for k in base}
    with httpx.Client(
        headers={"User-Agent": "Mozilla/5.0 (compatible; DestinyOracleSEO/1.0)"}
    ) as http:
        for lang in cfg.langs:
            for seed, meta in _seed_for_suggest(cfg, lang):
                phrases: list[str] = []
                phrases += suggest_google(http, seed, lang)
                phrases += suggest_ddg(http, seed)
                if lang == "ru":  # Яндекс — главный поиск ru-аудитории, его подсказки честнее
                    phrases += engines.suggest_yandex(http, seed)
                time.sleep(0.3)  # вежливость к бесплатным endpoint'ам
                for p in phrases:
                    if p.lower() in known or len(p) < 8 or len(p) > 90:
                        continue
                    if not _TAROT_WORDS.search(p):
                        continue  # подсказка не про таро — не наш ключ
                    known.add(p.lower())
                    kw = Keyword(
                        phrase=p,
                        lang=lang,
                        intent="suggest",
                        score=max(0, min(100, 45 + _competition_weight(p))),
                        page=meta["page"],
                        source="suggest",
                        entity=meta["entity"],
                    )
                    extra.append(kw)
    return extra


def run(
    cfg: Config, out_dir: Path, *, refresh: bool, min_score: int, save: bool = True
) -> list[Keyword]:
    """Сбор семантики; при save — сохраняет <lang>.json + keywords.csv (report читает без записи)."""
    base = base_matrix(cfg)
    kws = base + (refresh_suggest(cfg, base) if refresh else [])
    kws = [k for k in kws if k.score >= min_score]
    kws.sort(key=lambda k: (-k.score, k.lang, k.phrase))
    if not save:
        return kws
    out_dir.mkdir(parents=True, exist_ok=True)
    by_lang: dict[str, list[dict[str, Any]]] = {}
    for k in kws:
        by_lang.setdefault(k.lang, []).append(asdict(k))
    for lang, rows in by_lang.items():
        (out_dir / f"{lang}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    with (out_dir / "keywords.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lang", "phrase", "score", "page", "intent", "source", "entity"])
        for k in kws:
            w.writerow(k.row + [k.entity])
    print(
        f"ключей: {len(kws)} (по языкам: "
        + ", ".join(f"{lg}={len(rows)}" for lg, rows in sorted(by_lang.items()))
        + ")"
    )
    print(f"сохранено: {out_dir}/<lang>.json, keywords.csv")
    return kws


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="seo/keywords", help="каталог результатов")
    parser.add_argument(
        "--refresh", action="store_true", help="живой сбор автоподсказок Google/DDG/Яндекс"
    )
    parser.add_argument("--min-score", type=int, default=30, help="порог оценки приоритета")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # логи httpx — шум для CLI
    run(load_config(), Path(args.out), refresh=args.refresh, min_score=args.min_score)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
