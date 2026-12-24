"""Кэш контентных страниц: site/generated/<тип>/<lang>/<slug>.json. Файлы коммитятся в
репозиторий, поэтому сборка и деплой сайта (GitHub Pages) LLM не вызывают — $0 COGS на
деплой, генерация только по команде. Схема строгая: лишние ключи — ошибка.

Типы и схемы:
  cards:   {card, lang, generated_at, scene, upright, reversed, meta_title, meta_description, faq?}
  spreads: {spread, lang, generated_at, intro, body[], meta_title, meta_description, faq?}
  guides:  {guide, lang, generated_at, intro, body[], meta_title, meta_description, faq?}
  special: {page, lang, generated_at, intro, body[], meta_title, meta_description, faq?}

EN-карты собираются шаблоном из bot/content/card_notes.json (без LLM), RU-карты —
LLM-адаптацией тех же редакционных заметок; расклады/гайды/сезонная страница —
авторский контент, закэшированный той же схемой.
"""

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from seo.config import GENERATED_DIR

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
KINDS = ("cards", "spreads", "guides", "special")

_REQUIRED = {
    "cards": {
        "card",
        "lang",
        "generated_at",
        "scene",
        "upright",
        "reversed",
        "meta_title",
        "meta_description",
    },
    "spreads": {
        "spread",
        "lang",
        "generated_at",
        "intro",
        "body",
        "meta_title",
        "meta_description",
    },
    "guides": {"guide", "lang", "generated_at", "intro", "body", "meta_title", "meta_description"},
    "special": {"page", "lang", "generated_at", "intro", "body", "meta_title", "meta_description"},
}
_ID_KEY = {"cards": "card", "spreads": "spread", "guides": "guide", "special": "page"}
_OPTIONAL_CARD_FIELDS = {"love", "career", "advice", "combinations"}


def validate(kind: str, data: Any) -> list[str]:
    """Проверка файла-кэша; пустой список — файл корректен."""
    if kind not in KINDS:
        return [f"неизвестный тип {kind}"]
    if not isinstance(data, dict):
        return ["корень: ожидался объект"]
    errs: list[str] = []
    missing = _REQUIRED[kind] - set(data)
    if missing:
        errs.append(f"нет ключей {sorted(missing)}")
    allowed_extra = {"faq"} | (_OPTIONAL_CARD_FIELDS if kind == "cards" else set())
    extra = set(data) - _REQUIRED[kind] - allowed_extra
    if extra:
        errs.append(f"лишние ключи {sorted(extra)}")
    idv = data.get(_ID_KEY[kind])
    if not (isinstance(idv, str) and _SLUG.match(idv or "")):
        errs.append(f"{_ID_KEY[kind]}: слаг")
    if data.get("lang") not in ("ru", "en"):
        errs.append("lang: ru|en")
    for key in ("meta_title", "meta_description"):
        v = data.get(key)
        if not isinstance(v, str) or not v.strip():
            errs.append(f"{key}: непустая строка")
    if kind == "cards":
        for key in _OPTIONAL_CARD_FIELDS:
            if key in data:
                v = data.get(key)
                if not isinstance(v, str) or not v.strip():
                    errs.append(f"{key}: непустая строка")
    if kind != "cards":
        body = data.get("body")
        if not (
            isinstance(body, list) and body and all(isinstance(p, str) and p.strip() for p in body)
        ):
            errs.append("body: непустой список абзацев")
    if "faq" in data:
        faq = data["faq"]
        if not (isinstance(faq, list) and len(faq) <= 6):
            errs.append("faq: список до 6 вопросов")
        else:
            for i, item in enumerate(faq):
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("q"), str)
                    or not isinstance(item.get("a"), str)
                ):
                    errs.append(f"faq[{i}]: нужны строки q/a")
    return errs


def path(kind: str, lang: str, slug: str) -> Path:
    return GENERATED_DIR / kind / lang / f"{slug}.json"


def load(kind: str, lang: str, slug: str) -> dict[str, Any] | None:
    """Загруженный кэш или None; битые файлы не роняют сборку — warning и пропуск."""
    p = path(kind, lang, slug)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        print(f"warning: {p}: не JSON, пропущен", file=sys.stderr)
        return None
    errs = validate(kind, data)
    if errs:
        print(f"warning: {p}: {'; '.join(errs)}, пропущен", file=sys.stderr)
        return None
    return data


def slugs(kind: str, lang: str) -> list[str]:
    """Слаги с валидным кэшем для типа и языка (в порядке словаря ФС)."""
    d = GENERATED_DIR / kind / lang
    if not d.is_dir():
        return []
    out: list[str] = []
    for p in sorted(d.glob("*.json")):
        data = load(kind, lang, p.stem)
        if data:
            out.append(p.stem)
    return out


def save(kind: str, lang: str, slug: str, data: dict[str, Any]) -> Path:
    """Запись кэша с обязательными полями схемы."""
    out = dict(data)
    out[_ID_KEY[kind]] = slug
    out["lang"] = lang
    out.setdefault("generated_at", date.today().isoformat())
    errs = validate(kind, out)
    if errs:
        raise ValueError(f"{kind}/{lang}/{slug}: {'; '.join(errs)}")
    p = path(kind, lang, slug)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p
