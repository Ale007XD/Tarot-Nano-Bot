"""Рендер страниц SEO-движка. Два механизма:

  • chrome() — полный каркас страницы, совместимый с scripts/build_site.py (те же классы
    стилей), но с SEO-обвесом: hreflang ru/en + x-default, og:locale, twitter:card,
    og:image (у карт — своя картинка), JSON-LD. Используется для страниц, которые движок
    генерирует целиком (карты, расклады, гайды, сезонная страница, каталоги).
  • patch_head() — точечная правка <head> уже собранных страниц (лендинг, legal):
    замена пары hreflang ru/en на полный набор, добавление og:locale/twitter:card
    и JSON-LD. Строковая хирургия безопасна: не совпало — правки нет.

Ссылаться hreflang на несуществующую страницу нельзя (404 в Search Console):
страница карты без RU-кэша живёт только на EN — хром получает page_langs.
"""

import html
import json
import posixpath
from typing import Any

from seo.config import LANG_NAMES, OG_LOCALES, Config


def esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def rel(src: str, dst: str) -> str:
    """Относительная ссылка между страницами (сайт живёт под /<repo>/, абсолютные пути нельзя)."""
    start = posixpath.dirname(src) or "."
    return posixpath.relpath(dst, start)


def hreflang_links(cfg: Config, path: str, existing_langs: dict[str, str]) -> str:
    """Полный набор alternate: только языки, где страница реально существует, + x-default (en)."""
    rows = [
        f'<link rel="alternate" hreflang="{code}" href="{cfg.url(existing_langs[code])}">'
        for code in cfg.langs
        if code in existing_langs
    ]
    if "en" in existing_langs:
        rows.append(
            f'<link rel="alternate" hreflang="x-default" href="{cfg.url(existing_langs["en"])}">'
        )
    return "".join(rows)


def og_block(
    cfg: Config,
    path: str,
    title: str,
    description: str,
    *,
    langs: tuple[str, ...] | None = None,
    image: str = "",
) -> str:
    """OG + Twitter Card; og:locale плюс чередование на те языки, где страница существует."""
    langs = langs if langs is not None else cfg.langs
    canonical = cfg.url(path)
    img = image or cfg.url("static/og.png")
    parts = [
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(description)}">',
        f'<meta property="og:url" content="{canonical}">',
        f'<meta property="og:image" content="{img}">',
        f'<meta property="og:locale" content="{OG_LOCALES.get(path[:2], "en_US")}">',
    ]
    for code in langs:
        if code != path[:2]:
            parts.append(
                f'<meta property="og:locale:alternate" content="{OG_LOCALES.get(code, "en_US")}">'
            )
    parts.append('<meta name="twitter:card" content="summary_large_image">')
    parts.append(f'<meta name="twitter:title" content="{esc(title)}">')
    parts.append(f'<meta name="twitter:description" content="{esc(description)}">')
    parts.append(f'<meta name="twitter:image" content="{img}">')
    return "".join(parts)


def jsonld(*objects: dict[str, Any]) -> str:
    return "".join(
        f'<script type="application/ld+json">{json.dumps(o, ensure_ascii=False)}</script>'
        for o in objects
        if o
    )


def schema_website(cfg: Config) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": cfg.brand,
        "url": cfg.base + "/",
        "inLanguage": list(cfg.langs),
    }


def schema_software(cfg: Config, lang: str) -> dict[str, Any]:
    """Лендинг — страница Telegram-бота: SoftwareApplication (бесплатный вход)."""
    content = cfg.content(lang)
    return {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": cfg.brand,
        "applicationCategory": "LifestyleApplication",
        "operatingSystem": "Telegram",
        "description": content["meta"]["description"],
        "inLanguage": lang,
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    }


def schema_faqpage(lang: str) -> dict[str, Any]:
    items = cfg_content_faq(lang)
    if not items:
        return {}
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
            for q, a in items
        ],
    }


def cfg_content_faq(lang: str) -> list[tuple[str, str]]:
    """FAQ из контента сайта (для лендинга); ошибки чтения — пусто."""
    from seo.config import SITE_DIR

    try:
        c = json.loads((SITE_DIR / "content" / f"{lang}.json").read_text(encoding="utf-8"))
        return [(i["q"], i["a"]) for i in c["faq"]["items"]]
    except (KeyError, ValueError, OSError):
        return []


def schema_faqpage_from(items: list[dict[str, str]] | None) -> dict[str, Any]:
    """FAQPage из кэша контентной страницы (map/расклад/гайд)."""
    if not items:
        return {}
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": i["q"],
                "acceptedAnswer": {"@type": "Answer", "text": i["a"]},
            }
            for i in items
        ],
    }


def schema_article(
    cfg: Config, lang: str, title: str, description: str, path: str
) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title[:110],
        "description": description,
        "inLanguage": lang,
        "mainEntityOfPage": cfg.url(path),
    }


def schema_itemlist(cfg: Config, name: str, items: list[str]) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": name,
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": t} for i, t in enumerate(items)
        ],
    }


def schema_breadcrumbs(
    cfg: Config, lang: str, trail: list[tuple[str, str]], path: str
) -> dict[str, Any]:
    """BreadcrumbList: [(имя, путь), …] от корня до текущей страницы (последняя запись — сама страница)."""
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": cfg.url(p)}
            for i, (name, p) in enumerate(trail)
        ],
    }


_ICONS = {
    "moon": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5Z"/></svg>',
    "arrow": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>',
    "chev": '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
    "plus": '<svg class="ico-plus" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
}


def chrome(
    cfg: Config,
    lang: str,
    path: str,
    title: str,
    description: str,
    body: str,
    *,
    head_extra: str = "",
    canonical: str | None = None,
    page_langs: tuple[str, ...] | None = None,
    image: str = "",
) -> str:
    """Каркас страницы — как scripts/build_site.py::Site.page, но с полным SEO-набором в head.

    page_langs — языки, в которых ЭТА страница реально существует (карта без RU-кэша
    живёт только на EN): hreflang, переключатель и og:locale:alternate не ссылаются
    на отсутствующее. По умолчанию — все языки сайта."""
    canonical = canonical or cfg.url(path)
    langs = tuple(page_langs) if page_langs else cfg.langs
    alts = {code: path.replace(path.split("/")[0], code, 1) for code in langs}
    c = cfg.content(lang)
    nav = "".join(
        f'<a href="{esc(rel(path, f"{lang}/index.html"))}#{anchor}">{esc(c["nav"][key])}</a>'
        for key, anchor in (("cards", "cards"), ("spreads", "spreads"), ("guides", "guides"))
    )
    if cfg.channel_url or cfg.chat_url or cfg.support_url:
        nav += f'<a href="{esc(rel(path, f"{lang}/index.html"))}#community">{esc(c["nav"]["community"])}</a>'
    switch = " · ".join(
        f'<a href="{esc(rel(path, alts[code]))}" hreflang="{code}" lang="{code}">{esc(LANG_NAMES[code])}</a>'
        for code in langs
        if code != lang
    )
    css = rel(path, "static/style.css")
    icon = rel(path, "static/favicon.svg")
    footer = _footer(cfg, lang, path)
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canonical}">{hreflang_links(cfg, path, alts)}
{og_block(cfg, path, title, description, langs=langs, image=image)}
<link rel="icon" href="{icon}" type="image/svg+xml">
<link rel="stylesheet" href="{css}">
{head_extra}
</head>
<body>
<header class="top"><div class="wrap">
<a class="brand" href="{esc(rel(path, f"{lang}/index.html"))}">{_ICONS["moon"]}<span>{esc(cfg.brand)}</span></a>
<nav class="main">{nav}</nav><span class="lang">{switch}</span>
</div></header>
{body}
{footer}
</body>
</html>
"""


def _footer(cfg: Config, lang: str, path: str) -> str:
    c = cfg.content(lang)["footer"]
    f = cfg.content(lang)
    links = [
        (rel(path, f"{lang}/terms.html"), c["terms"]),
        (rel(path, f"{lang}/privacy.html"), c["privacy"]),
        (rel(path, f"{lang}/cards/"), f["cards"]["title"]),
        (rel(path, f"{lang}/spreads/"), f["spreads"]["title"]),
        (rel(path, f"{lang}/guides/"), f["guides"]["title"]),
        (rel(path, "app/index.html"), c["app"]),
    ]
    if cfg.repo_url:
        links.append((cfg.repo_url, c["source"]))
    anchors = "".join(f'<a href="{esc(h)}">{esc(t)}</a>' for h, t in links)
    return (
        f'<footer><div class="wrap"><nav class="footer-links">{anchors}</nav>'
        f'<p class="small">{esc(c["attribution"])}</p><p class="small">{esc(c["disclaimer"])}</p></div></footer>'
    )


def faq_block(items: list[dict[str, str]]) -> str:
    """FAQ-блок в разметке страницы (<details>), переиспользует стили .faq-list."""
    rows = "".join(
        f"<details><summary><span>{esc(i['q'])}</span>{_ICONS['plus']}</summary><p>{esc(i['a'])}</p></details>"
        for i in items
    )
    return f'<div class="faq-list">{rows}</div>' if rows else ""
