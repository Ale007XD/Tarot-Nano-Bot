"""Собирает статический сайт в каталог _site/ (его выкладывает GitHub Pages через Actions).

    python -m scripts.build_site [--out _site] [--check]

Страницы: лендинг RU/EN, условия, конфиденциальность, каталоги и страницы карт, раскладов,
гайдов и сезонная страница аркана-2027, sitemap, robots, 404 и корневой редирект по языку
браузера. Всё берётся из репозитория: тексты — site/content/*.json и кэш site/generated/
(EN-карты — из bot/content/card_notes.json шаблоном, без LLM), настройки — site/config.json.
Диплинки ведут в бота с меткой источника src_/pick_ — воронка видна в /sources.

Запуск без бота: env-заглушки ниже (bot.config требует TELEGRAM_TOKEN).
"""

import argparse
import html
import json
import os
import posixpath
import re
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

os.environ.setdefault("TELEGRAM_TOKEN", "0:site-build")  # bot.config требует поля окружения

from seo import generated  # noqa: E402
from seo.config import SPREADS  # noqa: E402
from seo.config import load as _seo_load_raw  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "site"
DOCS = ROOT / "docs"
ASSETS = ROOT / "assets" / "cards"
LANGS = ("ru", "en")


@lru_cache(maxsize=1)
def seo_cfg():
    """Кэшированный конфиг движка (карты/расклады) для тел страниц."""
    return _seo_load_raw()


def esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def load_config() -> dict[str, Any]:
    return json.loads((SRC / "config.json").read_text(encoding="utf-8"))


def load_content(lang: str) -> dict[str, Any]:
    return json.loads((SRC / "content" / f"{lang}.json").read_text(encoding="utf-8"))


def _shape(value: Any) -> Any:
    """Структура без текстов: ключи словарей и длины списков — для проверки паритета языков."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(v) for v in value]
    return None


def check_content() -> list[str]:
    """RU и EN должны совпадать по структуре (ключи, число пунктов)."""
    ru, en = load_content("ru"), load_content("en")
    return [] if _shape(ru) == _shape(en) else ["site/content: структура ru и en различается"]


# --- сборки тел страниц (используются и seo/enhance.py для полного рендера) ---

_ICONS = {
    "arrow": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>',
    "chev": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
    "plus": '<svg class="ico-plus" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
    "moon": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5Z"/></svg>',
}


def card_h1(lang: str, card_name_for_lang: str) -> str:
    return (
        f"{card_name_for_lang} — значение карты Таро"
        if lang == "ru"
        else f"{card_name_for_lang} — tarot card meaning"
    )


def card_body(cfg: dict[str, Any], lang: str, card_slug_: str, note: dict[str, Any]) -> str:
    """Тело страницы карты: сцена, прямое/перевёрнутое, выбор карты дня, перелинковка."""
    c = load_content(lang)
    cc = c["cards"]
    bot = cfg["bot_username"]
    cards = seo_cfg().cards
    card = next(x for x in cards if x.slug == card_slug_)
    name = card.name_for(lang)
    h1 = card_h1(lang, name)
    path = f"{lang}/cards/{card_slug_}/index.html"
    img = posixpath.relpath(f"cards/{card.file}", posixpath.dirname(path))
    site_link = f"https://t.me/{bot}?start=src_seo_{lang}_card_{card_slug_}"
    picks = "".join(
        f'<a class="btn btn-secondary" href="https://t.me/{bot}?start=pick_{slot}_seo_{lang}_{card_slug_}">'
        f"{esc(cc['pick'].format(slot=slot))}</a>"
        for slot in (1, 2, 3)
    )
    # перелинковка: соседние карты с кэшем того же языка
    same_lang = [x.slug for x in cards if generated.load("cards", lang, x.slug)]
    if card_slug_ in same_lang:
        i = same_lang.index(card_slug_)
        others = (
            [same_lang[(i + k) % len(same_lang)] for k in (1, 2)]
            if len(same_lang) > 2
            else same_lang[:2]
        )
    else:
        others = same_lang[:2]
    other_cards = [next(x for x in cards if x.slug == s) for s in others]
    more_cards = " · ".join(
        f'<a href="{posixpath.relpath(f"{lang}/cards/{x.slug}/index.html", posixpath.dirname(path))}">'
        f"{esc(x.name_for(lang))}</a>"
        for x in other_cards
    )
    spreads_link = posixpath.relpath(f"{lang}/spreads/index.html", posixpath.dirname(path))
    back = posixpath.relpath(f"{lang}/cards/index.html", posixpath.dirname(path))
    blocks = [
        f'<figure class="card-art"><img src="{img}" alt="{esc(h1)}" loading="lazy"></figure>',
        f"<h2>{esc(cc['scene'])}</h2><p>{esc(note['scene'])}</p>",
        f'<div class="dish"><h2>{esc(cc["upright"])}</h2><p>{esc(note["upright"])}</p></div>',
        f'<div class="dish"><h2>{esc(cc["reversed"])}</h2><p>{esc(note["reversed"])}</p></div>',
    ]
    for field in ("love", "career", "advice", "combinations"):
        text = note.get(field)
        if isinstance(text, str) and text.strip():
            blocks.append(f"<h2>{esc(cc[field])}</h2><p>{esc(text)}</p>")
    faq_items = note.get("faq")
    if isinstance(faq_items, list) and faq_items:
        faq_html = "".join(
            f"<details><summary><span>{esc(i['q'])}</span>{_ICONS['plus']}</summary>"
            f"<p>{esc(i['a'])}</p></details>"
            for i in faq_items
            if isinstance(i, dict) and i.get("q") and i.get("a")
        )
        if faq_html:
            blocks.append(
                f'<section id="faq"><h2>{esc(cc["faq_title"])}</h2>'
                f'<div class="faq-list">{faq_html}</div></section>'
            )
    blocks.extend(
        [
            f'<section class="cta-block"><h2>{esc(cc["try_title"])}</h2><p class="note">{esc(cc["pick_note"])}</p>'
            f'<div class="cta-row">{picks}</div>'
            f'<div class="cta-row"><a class="btn" href="{esc(site_link)}"><span>{esc(cc["in_bot"])}</span>{_ICONS["arrow"]}</a></div></section>',
            f'<p class="note">{esc(cc["more"])}: {more_cards} · <a href="{spreads_link}">{esc(cc["spreads_title"])}</a> · '
            f'<a href="{back}">{esc(cc["back"])}</a></p>',
        ]
    )
    return f'<main class="wrap"><article><h1>{esc(h1)}</h1>' + "".join(blocks) + "</article></main>"


def _render_faq_section(note: dict[str, Any], heading: str) -> str:
    """Render optional FAQ items as a <section id='faq'> accordion matching the landing page."""
    faq_items = note.get("faq")
    if not isinstance(faq_items, list) or not faq_items:
        return ""
    faq_html = "".join(
        f"<details><summary><span>{esc(i['q'])}</span>{_ICONS['plus']}</summary>"
        f"<p>{esc(i['a'])}</p></details>"
        for i in faq_items
        if isinstance(i, dict) and i.get("q") and i.get("a")
    )
    if not faq_html:
        return ""
    return (
        f'<section id="faq"><h2>{esc(heading)}</h2><div class="faq-list">{faq_html}</div></section>'
    )


def spread_body(cfg: dict[str, Any], lang: str, slug: str, note: dict[str, Any]) -> str:
    """Тело страницы расклада: механика, позиции, пример вопроса, FAQ, CTA."""
    c = load_content(lang)
    sc = c["spreads"]
    bot = cfg["bot_username"]
    spec = next(s for s in SPREADS.values() if s["slug"] == slug)
    title = spec["title"][lang]
    path = f"{lang}/spreads/{slug}/index.html"
    positions = "".join(f"<li>{esc(p)}</li>" for p in spec["positions"][lang])
    paras = "".join(f"<p>{esc(p)}</p>" for p in note["body"])
    site_link = f"https://t.me/{bot}?start=src_seo_{lang}_spread_{slug}"
    idx = [s["slug"] for s in SPREADS.values()]
    others = [s for s in idx if s != slug]
    more = " · ".join(
        f'<a href="{posixpath.relpath(f"{lang}/spreads/{s}/index.html", posixpath.dirname(path))}">'
        f"{esc(SPREADS[[k for k, v in SPREADS.items() if v['slug'] == s][0]]['title'][lang])}</a>"
        for s in others
    )
    back = posixpath.relpath(f"{lang}/spreads/index.html", posixpath.dirname(path))
    faq_block = _render_faq_section(note, c["faq"]["title"])
    blocks = [
        f'<p class="lede">{esc(note["intro"])}</p>',
        paras,
        f"<h2>{esc(sc['positions'])}</h2><ol>{positions}</ol>",
        f'<h2>{esc(sc["example_question"])}</h2><p class="note">{esc(spec["example"][lang])}</p>',
        faq_block,
        f'<div class="cta-row"><a class="btn" href="{esc(site_link)}"><span>{esc(sc["in_bot"])}</span>{_ICONS["arrow"]}</a></div>',
        f'<p class="note">{esc(sc["more"])}: {more} · <a href="{back}">{esc(sc["back"])}</a></p>',
    ]
    return (
        f'<main class="wrap"><article><h1>{esc(title)}</h1>' + "".join(blocks) + "</article></main>"
    )


def guide_body(cfg: dict[str, Any], lang: str, slug: str, note: dict[str, Any]) -> str:
    """Тело страницы руководства с опциональным FAQ."""
    c = load_content(lang)
    gc = c["guides"]
    bot = cfg["bot_username"]
    path = f"{lang}/guides/{slug}/index.html"
    paras = "".join(f"<p>{esc(p)}</p>" for p in note["body"])
    title = note.get("meta_title", slug)
    site_link = f"https://t.me/{bot}?start=src_seo_{lang}_guide_{slug}"
    others = [s for s in generated.slugs("guides", lang) if s != slug][:2]
    more = " · ".join(
        f'<a href="{posixpath.relpath(f"{lang}/guides/{s}/index.html", posixpath.dirname(path))}">'
        f"{esc((generated.load('guides', lang, s) or {}).get('meta_title', s))}</a>"
        for s in others
    )
    back = posixpath.relpath(f"{lang}/guides/index.html", posixpath.dirname(path))
    faq_block = _render_faq_section(note, c["faq"]["title"])
    blocks = [
        f'<p class="lede">{esc(note["intro"])}</p>',
        paras,
        faq_block,
        f'<div class="cta-row"><a class="btn" href="{esc(site_link)}"><span>{esc(gc["in_bot"])}</span>{_ICONS["arrow"]}</a></div>',
        f'<p class="note">{esc(gc["more"])}: {more} · <a href="{back}">{esc(gc["back"])}</a></p>',
    ]
    return (
        f'<main class="wrap"><article><h1>{esc(title)}</h1>' + "".join(blocks) + "</article></main>"
    )


def special_body(cfg: dict[str, Any], lang: str, slug: str, note: dict[str, Any]) -> str:
    """Тело сезонной страницы (аркана-2027): интро, абзацы, FAQ, CTA в сценарий бота."""
    c = load_content(lang)
    sp = c["special"]
    bot = cfg["bot_username"]
    paras = "".join(f"<p>{esc(p)}</p>" for p in note["body"])
    site_link = f"https://t.me/{bot}?start=src_seo_{lang}_arcana2027"
    home = "index.html"
    faq_block = _render_faq_section(note, c["faq"]["title"])
    blocks = [
        f'<p class="lede">{esc(note["intro"])}</p>',
        paras,
        faq_block,
        f'<div class="cta-row"><a class="btn" href="{esc(site_link)}"><span>{esc(sp["in_bot"])}</span>{_ICONS["arrow"]}</a></div>',
        f'<p class="note"><a href="{home}">{esc(sp["back"])}</a></p>',
    ]
    return (
        f'<main class="wrap"><article><h1>{esc(note.get("h1", sp["title"]))}</h1>'
        + "".join(blocks)
        + "</article></main>"
    )


class Site:
    def __init__(self, config: dict[str, Any]):
        self.cfg = config
        self.base = config["site_url"].rstrip("/")
        self.pages: dict[str, str] = {}

    # --- ссылки ---
    def bot_url(self, tag: str) -> str:
        return f"https://t.me/{self.cfg['bot_username']}?start={tag}"

    @staticmethod
    def rel(src: str, dst: str) -> str:
        """Относительная ссылка между страницами (сайт лежит под /<repo>/, абсолютные пути нельзя)."""
        start = posixpath.dirname(src) or "."
        return posixpath.relpath(dst, start)

    # --- каркас страницы (базовый; полный SEO-набор добавляет python -m seo enhance) ---
    def page(
        self,
        lang: str,
        path: str,
        title: str,
        description: str,
        body: str,
        *,
        page_langs: tuple[str, ...] | None = None,
    ) -> None:
        """page_langs — языки, в которых ЭТА страница существует (карта без RU-кэша живёт
        только на EN): hreflang и переключатель не ссылаются на отсутствующее."""
        c = load_content(lang)
        avail = page_langs or LANGS
        canonical = f"{self.base}/{path}"
        alts = {code: path.replace(f"{lang}/", f"{code}/", 1) for code in avail}
        alt_links = "".join(
            f'<link rel="alternate" hreflang="{code}" href="{self.base}/{p}">'
            for code, p in alts.items()
        )
        nav = "".join(
            f'<a href="{self.rel(path, f"{lang}/index.html")}#{anchor}">{esc(c["nav"][key])}</a>'
            for key, anchor in (("cards", "cards"), ("spreads", "spreads"), ("guides", "guides"))
        )
        if self.cfg.get("channel_url") or self.cfg.get("chat_url") or self.cfg.get("support_url"):
            nav += f'<a href="{self.rel(path, f"{lang}/index.html")}#community">{esc(c["nav"]["community"])}</a>'
        switch = " · ".join(
            f'<a href="{self.rel(path, alts[code])}" hreflang="{code}" lang="{code}">{esc(load_content(code)["lang_name"])}</a>'
            for code in avail
            if code != lang
        )
        css = self.rel(path, "static/style.css")
        icon = self.rel(path, "static/favicon.svg")
        self.pages[path] = f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canonical}">{alt_links}
<meta property="og:type" content="website"><meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}"><meta property="og:url" content="{canonical}">
<meta property="og:image" content="{self.base}/static/og.png">
<link rel="icon" href="{icon}" type="image/svg+xml">
<link rel="stylesheet" href="{css}">
</head>
<body>
<header class="top"><div class="wrap">
<a class="brand" href="{self.rel(path, f"{lang}/index.html")}">{_ICONS["moon"]}<span>{esc(self.cfg["brand"])}</span></a>
<nav class="main">{nav}</nav><span class="lang">{switch}</span>
</div></header>
{body}
{self.footer(lang, path)}
</body>
</html>
"""

    def footer(self, lang: str, path: str) -> str:
        f = load_content(lang)["footer"]
        links = [
            (self.rel(path, f"{lang}/terms.html"), f["terms"]),
            (self.rel(path, f"{lang}/privacy.html"), f["privacy"]),
            (self.rel(path, f"{lang}/cards/index.html"), f["cards"]),
            (self.rel(path, f"{lang}/spreads/index.html"), f["spreads"]),
            (self.rel(path, f"{lang}/guides/index.html"), f["guides"]),
            (self.rel(path, "app/index.html"), f["app"]),
            (self.cfg["repo_url"], f["source"]),
        ]
        anchors = "".join(f'<a href="{esc(h)}">{esc(t)}</a>' for h, t in links)
        return (
            f'<footer><div class="wrap"><nav class="footer-links">{anchors}</nav>'
            f'<p class="small">{esc(f["attribution"])}</p><p class="small">{esc(f["disclaimer"])}</p></div></footer>'
        )

    # --- страницы ---
    def landing(self, lang: str) -> None:
        c = load_content(lang)
        cta = self.bot_url(f"src_seo_{lang}_home")
        t = c["teasers"]
        steps = "".join(
            f'<li class="step"><h3>{esc(s["title"])}</h3><p>{esc(s["text"])}</p></li>'
            for s in c["how"]["steps"]
        )
        n_cards = len(generated.slugs("cards", lang))
        teaser_cards = (
            f'<a class="city-row" href="{self.rel(f"{lang}/index.html", f"{lang}/cards/index.html")}">'
            f'<span class="city-name">{esc(t["cards_title"])}</span><span class="city-meta"><span>{n_cards}</span>{_ICONS["chev"]}</span></a>'
        )
        teaser_spreads = (
            f'<a class="city-row" href="{self.rel(f"{lang}/index.html", f"{lang}/spreads/index.html")}">'
            f'<span class="city-name">{esc(t["spreads_title"])}</span><span class="city-meta"><span>4</span>{_ICONS["chev"]}</span></a>'
        )
        n_guides = len(generated.slugs("guides", lang))
        teaser_guides = (
            f'<a class="city-row" href="{self.rel(f"{lang}/index.html", f"{lang}/guides/index.html")}">'
            f'<span class="city-name">{esc(t["guides_title"])}</span><span class="city-meta"><span>{n_guides}</span>{_ICONS["chev"]}</span></a>'
        )
        faq = "".join(
            f"<details><summary><span>{esc(i['q'])}</span>{_ICONS['plus']}</summary><p>{esc(i['a'])}</p></details>"
            for i in c["faq"]["items"]
        )
        comm = ""
        labels = c["community"]
        for key, url in (
            ("channel", "channel_url"),
            ("chat", "chat_url"),
            ("support", "support_url"),
        ):
            if self.cfg.get(url):
                comm += f'<a class="btn btn-secondary" href="{esc(self.cfg[url])}">{esc(labels[key])}</a>'
        community = (
            f'<section id="community"><h2>{esc(labels["title"])}</h2><div class="comm-links">{comm}</div></section>'
            if comm
            else ""
        )
        body = f"""<main class="wrap">
<section class="hero"><h1>{esc(c["hero"]["h1"])}</h1><p class="lead">{esc(c["hero"]["lead"])}</p>
<div class="cta-row"><a class="btn" href="{esc(cta)}"><span>{esc(c["hero"]["cta"])}</span>{_ICONS["arrow"]}</a></div><p class="note">{esc(c["hero"]["cta_note"])}</p></section>
<section id="cards"><h2>{esc(t["cards_title"])}</h2><p class="lede">{esc(t["cards_lead"])}</p><div class="city-list">{teaser_cards}</div></section>
<section id="spreads"><h2>{esc(t["spreads_title"])}</h2><p class="lede">{esc(t["spreads_lead"])}</p><div class="city-list">{teaser_spreads}</div></section>
<section id="guides"><h2>{esc(t["guides_title"])}</h2><p class="lede">{esc(t["guides_lead"])}</p><div class="city-list">{teaser_guides}</div></section>
<section id="how"><h2>{esc(c["how"]["title"])}</h2><ol class="steps">{steps}</ol></section>
<section id="faq"><h2>{esc(c["faq"]["title"])}</h2><div class="faq-list">{faq}</div></section>
{community}
</main>"""
        self.page(lang, f"{lang}/index.html", c["meta"]["title"], c["meta"]["description"], body)

    def legal(self, lang: str, kind: str) -> None:
        c = load_content(lang)[kind]
        parts = [f"<h1>{esc(c['title'])}</h1>"]
        if kind == "privacy":
            date = self.cfg["policy_date"]
            parts.append(
                f'<p class="note">{esc(c["updated"].format(date=date))}. {esc(c["note"])}</p>'
            )
        for sec in c["sections"]:
            parts.append(f"<h2>{esc(sec['h'])}</h2>")
            for para in sec["p"]:
                parts.append(f"<p>{esc(para)}</p>")
        body = '<main class="wrap"><article>' + "".join(parts) + "</article></main>"
        self.page(lang, f"{lang}/{kind}.html", c["title"], c["title"], body)

    def cards_catalog(self, lang: str) -> None:
        if not generated.slugs("cards", lang):
            return
        c = load_content(lang)["cards"]
        path = f"{lang}/cards/index.html"
        from seo.config import load as seo_load

        cfg_seo = seo_load()
        rows = ""
        for slug in generated.slugs("cards", lang):
            card = next(x for x in cfg_seo.cards if x.slug == slug)
            name = card.name_for(lang)
            rows += (
                f'<a class="city-row" href="{self.rel(path, f"{lang}/cards/{slug}/index.html")}">'
                f'<span class="city-name">{esc(card_h1(lang, name))}</span>'
                f'<span class="city-meta">{_ICONS["chev"]}</span></a>'
            )
        body = f'<main class="wrap"><article><h1>{esc(c["title"])}</h1><p class="lede">{esc(c["lead"])}</p><div class="city-list">{rows}</div></article></main>'
        self.page(lang, path, f"{c['title']} — {self.cfg['brand']}", c["lead"], body)

    def card_pages(self, lang: str) -> None:
        for slug in generated.slugs("cards", lang):
            note = generated.load("cards", lang, slug)
            if not note:
                continue
            path = f"{lang}/cards/{slug}/index.html"
            avail = tuple(lg for lg in LANGS if generated.load("cards", lg, slug))
            self.page(
                lang,
                path,
                note["meta_title"],
                note["meta_description"],
                card_body(self.cfg, lang, slug, note),
                page_langs=avail,
            )

    def spreads_catalog(self, lang: str) -> None:
        c = load_content(lang)["spreads"]
        path = f"{lang}/spreads/index.html"
        rows = "".join(
            f'<a class="city-row" href="{self.rel(path, f"{lang}/spreads/{spec['slug']}/index.html")}">'
            f'<span class="city-name">{esc(spec["title"][lang])}</span>'
            f'<span class="city-meta"><span>{spec["card_count"]}</span>{_ICONS["chev"]}</span></a>'
            for spec in SPREADS.values()
        )
        body = f'<main class="wrap"><article><h1>{esc(c["title"])}</h1><p class="lede">{esc(c["lead"])}</p><div class="city-list">{rows}</div></article></main>'
        self.page(lang, path, f"{c['title']} — {self.cfg['brand']}", c["lead"], body)

    def spread_pages(self, lang: str) -> None:
        for slug in generated.slugs("spreads", lang):
            note = generated.load("spreads", lang, slug)
            if not note:
                continue
            path = f"{lang}/spreads/{slug}/index.html"
            avail = tuple(lg for lg in LANGS if generated.load("spreads", lg, slug))
            self.page(
                lang,
                path,
                note["meta_title"],
                note["meta_description"],
                spread_body(self.cfg, lang, slug, note),
                page_langs=avail,
            )

    def guides_catalog(self, lang: str) -> None:
        slugs = generated.slugs("guides", lang)
        if not slugs:
            return
        c = load_content(lang)["guides"]
        path = f"{lang}/guides/index.html"
        rows = "".join(
            f'<a class="city-row" href="{self.rel(path, f"{lang}/guides/{s}/index.html")}">'
            f'<span class="city-name">{esc((generated.load("guides", lang, s) or {}).get("meta_title", s))}</span>'
            f'<span class="city-meta">{_ICONS["chev"]}</span></a>'
            for s in slugs
        )
        body = f'<main class="wrap"><article><h1>{esc(c["title"])}</h1><p class="lede">{esc(c["lead"])}</p><div class="city-list">{rows}</div></article></main>'
        self.page(lang, path, f"{c['title']} — {self.cfg['brand']}", c["lead"], body)

    def guide_pages(self, lang: str) -> None:
        for slug in generated.slugs("guides", lang):
            note = generated.load("guides", lang, slug)
            if not note:
                continue
            path = f"{lang}/guides/{slug}/index.html"
            avail = tuple(lg for lg in LANGS if generated.load("guides", lg, slug))
            self.page(
                lang,
                path,
                note["meta_title"],
                note["meta_description"],
                guide_body(self.cfg, lang, slug, note),
                page_langs=avail,
            )

    def special_pages(self, lang: str) -> None:
        for slug in generated.slugs("special", lang):
            note = generated.load("special", lang, slug)
            if not note:
                continue
            path = f"{lang}/{slug}/index.html"
            avail = tuple(lg for lg in LANGS if generated.load("special", lg, slug))
            self.page(
                lang,
                path,
                note["meta_title"],
                note["meta_description"],
                special_body(self.cfg, lang, slug, note),
                page_langs=avail,
            )

    def extras(self) -> dict[str, str]:
        urls = "".join(f"<url><loc>{self.base}/{p}</loc></url>" for p in sorted(self.pages))
        sitemap = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + urls
            + "</urlset>\n"
        )
        robots = f"User-agent: *\nAllow: /\nSitemap: {self.base}/sitemap.xml\n"
        redirect = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{esc(self.cfg["brand"])}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="canonical" href="{self.base}/en/index.html">
<link rel="alternate" hreflang="ru" href="{self.base}/ru/index.html"><link rel="alternate" hreflang="en" href="{self.base}/en/index.html">
<script>var l=((navigator.languages&&navigator.languages[0])||navigator.language||"en").toLowerCase();location.replace((l.indexOf("ru")===0?"ru":"en")+"/index.html");</script>
<noscript><meta http-equiv="refresh" content="0; url=en/index.html"></noscript></head>
<body><p><a href="ru/index.html">Русский</a> · <a href="en/index.html">English</a></p></body></html>
"""
        not_found = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>404</title><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body><p>404 · <a href="{self.base}/ru/index.html">Русский</a> · <a href="{self.base}/en/index.html">English</a></p></body></html>
"""
        return {
            "sitemap.xml": sitemap,
            "robots.txt": robots,
            "index.html": redirect,
            "404.html": not_found,
            ".nojekyll": "",
        }


def build(out: Path, config: dict[str, Any] | None = None) -> list[str]:
    """Собирает сайт в out; возвращает список созданных файлов (относительные пути)."""
    site = Site(config or load_config())
    for lang in LANGS:
        site.landing(lang)
        site.legal(lang, "terms")
        site.legal(lang, "privacy")
        site.cards_catalog(lang)
        site.card_pages(lang)
        site.spreads_catalog(lang)
        site.spread_pages(lang)
        site.guides_catalog(lang)
        site.guide_pages(lang)
        site.special_pages(lang)
    # лаунчер Mini App: docs/index.html не трогаем, копия живёт на /app/ (вне sitemap)
    app = (DOCS / "index.html").read_text(encoding="utf-8")
    files = {**site.pages, **site.extras(), "app/index.html": app}
    if out.exists():
        shutil.rmtree(out)
    for rel_path, content in files.items():
        target = out / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    shutil.copytree(SRC / "static", out / "static")
    # изображения карт: assets/cards → _site/cards (страницы ссылаются cards/<файл>)
    if ASSETS.is_dir():
        shutil.copytree(ASSETS, out / "cards")
    created = sorted(
        [
            *files,
            *(f"static/{p.name}" for p in (SRC / "static").iterdir()),
            *(f"cards/{p.name}" for p in ASSETS.iterdir()),
        ]
    )
    return created


_HREF = re.compile(r'(?:href|src)="([^"]+)"')


def check(out: Path) -> list[str]:
    """Проверка собранного сайта: внутренние ссылки ведут на существующие файлы или каталоги
    с index.html, у страниц есть title и lang, на сайт не попали фигурные плейсхолдеры."""
    errors: list[str] = []
    for page in sorted(out.rglob("*.html")):
        rel_page = page.relative_to(out).as_posix()
        text = page.read_text(encoding="utf-8")
        if "<title>" not in text or '<html lang="' not in text:
            errors.append(f"{rel_page}: нет title или lang")
        if re.search(r"\{[a-z_]+\}", re.sub(r"<script.*?</script>", "", text, flags=re.DOTALL)):
            errors.append(f"{rel_page}: остался плейсхолдер {{...}}")
        for href in _HREF.findall(text):
            if href.startswith(("http://", "https://", "mailto:", "tg:", "#", "data:")):
                continue
            target = posixpath.normpath(
                posixpath.join(posixpath.dirname(rel_page), href.split("#")[0].split("?")[0])
            )
            if not ((out / target).exists() or (out / target / "index.html").exists()):
                errors.append(f"{rel_page}: битая ссылка {href}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="_site")
    parser.add_argument(
        "--check", action="store_true", help="после сборки проверить ссылки и структуру"
    )
    args = parser.parse_args()
    errs = check_content()
    if errs:
        sys.exit("\n".join(errs))
    out = Path(args.out)
    files = build(out)
    print(f"собрано {len(files)} файлов в {out}/")
    if args.check:
        problems = check(out)
        if problems:
            sys.exit("\n".join(problems))
        print("проверка: ок")


if __name__ == "__main__":
    main()
