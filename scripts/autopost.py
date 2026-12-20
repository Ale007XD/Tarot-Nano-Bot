"""Пост из опубликованного контента сайта в Telegram-канал: ru + en, без LLM ($0).

    python -m scripts.autopost [--item the-fool] [--dry-run]

Материал берётся ТОЛЬКО из закоммиченного кэша site/generated/ (то, что прошло
ревью PR и уже выложено на Pages) — конвейер не постит черновики. Пул ротации:
карты с кэшем ru+en, расклады, гайды; элемент — по неделе (ISO-номер недели),
поэтому состояние хранить не нужно.

Пост карты недели отправляется с изображением карты (photo_url на живой Pages),
текст и расклады/гайды — без картинки. Доставка — approval: черновик приходит
админу в личку бота с кнопками (post:ok/post:no, bot/handlers/admin.py).
Окружение: TELEGRAM_BOT_TOKEN, ADMIN_ID.
"""

import argparse
import html
import os
import sys
from datetime import date
from typing import Any
from urllib.parse import quote

import httpx

from scripts.ai.announce import deliver
from scripts.ai.llm import LLMError
from seo import generated
from seo.config import SPREADS
from seo.config import load as load

MAX_POST = 3500  # лимит Telegram — 4096 знаков

LABELS = {
    "ru": {
        "guide": "Полное руководство на сайте",
        "bot": "Разобрать в боте",
        "up": "Прямое положение",
        "rev": "Перевёрнутое",
    },
    "en": {
        "guide": "Full guide on the site",
        "bot": "Read it in the bot",
        "up": "Upright",
        "rev": "Reversed",
    },
}


def pool(cfg) -> list[dict[str, Any]]:
    """Готовые к посту элементы: карты с кэшем ru+en, расклады, гайды (порядок стабильный)."""
    items: list[dict[str, Any]] = []
    for card in cfg.cards:
        ru = generated.load("cards", "ru", card.slug)
        en = generated.load("cards", "en", card.slug)
        if ru and en:
            items.append({"kind": "card", "slug": card.slug, "ru": ru, "en": en, "card": card})
    for spec in SPREADS.values():
        ru = generated.load("spreads", "ru", spec["slug"])
        en = generated.load("spreads", "en", spec["slug"])
        if ru and en:
            items.append({"kind": "spread", "slug": spec["slug"], "ru": ru, "en": en, "spec": spec})
    for slug in generated.slugs("guides", "en"):
        ru = generated.load("guides", "ru", slug)
        en = generated.load("guides", "en", slug)
        if ru and en:
            items.append({"kind": "guide", "slug": slug, "ru": ru, "en": en})
    return items


def pick_item(cfg, forced: str | None, today: date) -> dict[str, Any]:
    ready = pool(cfg)
    if not ready:
        raise LLMError(
            "нет контента с кэшем ru+en (python -m seo generate / закоммитьте site/generated)"
        )
    if forced:
        for it in ready:
            if it["slug"] == forced:
                return it
        raise LLMError(
            f"элемент {forced} без кэша ru+en; доступны: {', '.join(i['slug'] for i in ready)}"
        )
    return ready[(today.isocalendar().week + today.isocalendar()[0]) % len(ready)]


def part(cfg, item: dict[str, Any], lang: str) -> str:
    lb = LABELS[lang]
    if item["kind"] == "card":
        card = item["card"]
        note = item[lang]
        name = card.name_for(lang)
        page_url = cfg.url(f"{lang}/cards/{item['slug']}/")
        bot_url = f"https://t.me/{cfg.bot_username}?start={quote('src_post_' + item['slug'])}"
        h1 = f"{name} — " + ("значение карты Таро" if lang == "ru" else "tarot card meaning")
        lines = [
            f"<b>{html.escape(h1, quote=False)}</b>",
            html.escape(note["scene"], quote=False),
            "",
            f"{lb['up']}: {html.escape(note['upright'], quote=False)}",
            f"{lb['rev']}: {html.escape(note['reversed'], quote=False)}",
            "",
            f'Карта недели: <a href="{page_url}">{html.escape("Страница карты" if lang == "ru" else "Card page", quote=False)}</a>',
            f'<a href="{bot_url}">{lb["bot"]}</a>',
        ]
        return "\n".join(lines)
    if item["kind"] == "spread":
        spec = item["spec"]
        note = item[lang]
        page_url = cfg.url(f"{lang}/spreads/{item['slug']}/")
        bot_url = f"https://t.me/{cfg.bot_username}?start={quote('src_post_' + item['slug'])}"
        return "\n".join(
            [
                f"<b>{html.escape(spec['title'][lang], quote=False)}</b>",
                html.escape(note["intro"], quote=False),
                "",
                f'<a href="{page_url}">{html.escape("Как это работает" if lang == "ru" else "How it works", quote=False)}</a>',
                f'<a href="{bot_url}">{lb["bot"]}</a>',
            ]
        )
    note = item[lang]
    page_url = cfg.url(f"{lang}/guides/{item['slug']}/")
    bot_url = f"https://t.me/{cfg.bot_username}?start={quote('src_post_' + item['slug'])}"
    return "\n".join(
        [
            f"<b>{html.escape(note['meta_title'], quote=False)}</b>",
            html.escape(note["intro"], quote=False),
            "",
            f'<a href="{page_url}">{lb["guide"]}</a>',
            f'<a href="{bot_url}">{lb["bot"]}</a>',
        ]
    )


def compose(cfg, item: dict[str, Any]) -> str:
    text = part(cfg, item, "ru") + "\n\n———\n\n" + part(cfg, item, "en")
    if len(text) > MAX_POST:
        raise LLMError(f"пост длиннее {MAX_POST} знаков ({len(text)})")
    return text


def photo_url(cfg, item: dict[str, Any]) -> str:
    """Картинка поста: карта — изображение колоды с живого Pages (заодно проверка деплоя)."""
    if item["kind"] == "card":
        return cfg.url(f"cards/{item['card'].file}")
    return ""


def main(argv: list[str] | None = None, http: httpx.Client | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--item",
        default=os.environ.get("ITEM") or None,
        help="слаг элемента (по умолчанию — ротация по неделе)",
    )
    ap.add_argument("--dry-run", action="store_true", default=os.environ.get("DRY_RUN") == "true")
    args = ap.parse_args(argv)
    cfg = load()
    try:
        item = pick_item(cfg, args.item, date.today())
        text = compose(cfg, item)
    except LLMError as e:
        print(f"::error::{e}")
        return 1
    print(f"элемент: {item['kind']}/{item['slug']}\n\n{text}")
    if args.dry_run:
        return 0
    token, admin = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("ADMIN_ID", "")
    if not token:
        print("::error::нет TELEGRAM_BOT_TOKEN")
        return 1
    try:
        done = deliver(
            http or httpx.Client(timeout=30),
            token,
            text,
            "approval",
            admin,
            "",
            photo_url=photo_url(cfg, item),
        )
    except LLMError as e:
        print(f"::error::{html.escape(str(e))}")
        return 1
    print(f"::notice::{done}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
