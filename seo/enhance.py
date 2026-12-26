"""Пост-обработка собранного сайта: python -m seo enhance [--site _site] [--today [ISO-дата]].

Запускается ПОСЛЕ scripts.build_site (та же директория _site) и добавляет всё, что базовая
сборка не делает — без изменения её кода:

  1. JSON-LD: лендинг — SoftwareApplication + FAQPage + WebSite; legal — WebPage.
  2. hreflang: пара ru/en → полный набор (+ x-default) на страницах базовой сборки.
  3. og:locale/og:image/twitter:card через patch_head на страницах базовой сборки.
  4. Контентные страницы (карты/расклады/гайды/сезонная) перегенерируются целиком:
     полный head (hreflang по факту существования, og:image — картой для карт),
     Article + BreadcrumbList (+ FAQPage), каталоги — CollectionPage.
  5. sitemap.xml: все страницы + <lastmod> по дате git-коммита исходников,
     robots.txt, корневой редирект и 404.
  6. Яндекс (seo/engines.py): мета-верификация Вебмастера (секрет YANDEX_VERIFICATION)
     и счётчик Метрики (YANDEX_METRICA_ID, webvisor выкл). Не задано — тихо пропускается.

Идемпотентно: повторный запуск поверх _site даёт тот же результат.
"""

import argparse
import logging
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from seo import engines, generated, render
from seo.config import BASE_LANGS, GENERATED_DIR, SITE_DIR, SPREADS, Config
from seo.config import load as load_config

logger = logging.getLogger(__name__)

# Пара hreflang из build_site.py: порядок зависит от языка страницы (текущий язык первым)
_HREFLANG_PAIR = re.compile(
    r'<link rel="alternate" hreflang="(?:ru|en)" href="[^"]+">'
    r'<link rel="alternate" hreflang="(?:ru|en)" href="[^"]+">'
)
_OG_URL = re.compile(r'<meta property="og:url" content="[^"]+">')


def patch_head(
    html_text: str,
    cfg: Config,
    lang: str,
    path: str,
    schemas: list[dict[str, Any]],
    *,
    description: str | None = None,
) -> str:
    """Правки <head> страницы базовой сборки. Не нашли паттерн — не трогаем."""
    if lang not in cfg.langs:
        return html_text
    title = re.search(r"<title>(.*?)</title>", html_text, re.DOTALL)
    desc = re.search(r'<meta name="description" content="([^"]*)">', html_text)
    if not (title and desc):
        return html_text
    if description and desc.group(1).strip() != description:
        html_text = html_text[: desc.start(1)] + description + html_text[desc.end(1) :]
        desc = re.search(r'<meta name="description" content="([^"]*)">', html_text)
    # полный набор уже стоит (маркер — x-default, которого в базовой сборке нет)
    m = _HREFLANG_PAIR.search(html_text)
    if m and 'hreflang="x-default"' not in html_text:
        alts = {code: path.replace(path.split("/")[0], code, 1) for code in cfg.langs}
        html_text = (
            html_text[: m.start()] + render.hreflang_links(cfg, path, alts) + html_text[m.end() :]
        )
    og = _OG_URL.search(html_text)
    if og and 'property="og:locale"' not in html_text:
        block = render.og_block(cfg, path, title.group(1), desc.group(1))
        block = block.replace(f'<meta property="og:url" content="{cfg.url(path)}">', "")
        html_text = html_text[: og.end()] + block + html_text[og.end() :]
    if "application/ld+json" not in html_text:
        html_text = html_text.replace("</head>", render.jsonld(*schemas) + "</head>")
    return html_text


def lastmod_for(source: Path, today: str) -> str:
    """Дата последнего изменения исходника из git (сборка без истории — сегодня)."""
    try:
        rel_source = source.resolve().relative_to(SITE_DIR.parent)
    except (ValueError, OSError):
        return today
    try:
        r = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", str(rel_source)],
            capture_output=True,
            text=True,
            cwd=SITE_DIR.parent,
            check=True,
        )
        stamp = r.stdout.strip()
        return stamp[:10] if stamp else today
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return today


def _lastmod_source(cfg: Config, rel_page: str) -> Path:
    """Исходник, определяющий дату страницы: кэш генерации или контент языка."""
    parts = rel_page.split("/")
    lang = parts[0] if parts[0] in cfg.langs else ""
    if not lang:
        return SITE_DIR.parent / "scripts" / "build_site.py"
    if rel_page.startswith("cards/"):
        if len(parts) >= 3 and parts[1] == "cards" and not rel_page.endswith("cards/index.html"):
            gen = GENERATED_DIR / "cards" / lang / f"{Path(rel_page).parts[2]}.json"
            if gen.is_file():
                return gen
        return SITE_DIR / "content" / f"{lang}.json"
    if rel_page.startswith("spreads/") and not rel_page.endswith("spreads/index.html"):
        gen = GENERATED_DIR / "spreads" / lang / f"{parts[2]}.json"
        if gen.is_file():
            return gen
    if rel_page.startswith("guides/") and not rel_page.endswith("guides/index.html"):
        gen = GENERATED_DIR / "guides" / lang / f"{parts[2]}.json"
        if gen.is_file():
            return gen
    if rel_page.endswith("arcana-2027/index.html"):
        gen = GENERATED_DIR / "special" / lang / "arcana-2027.json"
        if gen.is_file():
            return gen
    return SITE_DIR / "content" / f"{lang}.json"


def _patch_built_pages(cfg: Config, site: Path) -> int:
    """Лендинг/terms/privacy базовой сборки: hreflang, og, JSON-LD строковой правкой."""
    patched = 0
    for lang in BASE_LANGS:
        base = site / lang / "index.html"
        if base.is_file():
            schemas = [
                render.schema_software(cfg, lang),
                render.schema_faqpage(lang),
                render.schema_website(cfg),
            ]
            text = base.read_text(encoding="utf-8")
            new = patch_head(text, cfg, lang, f"{lang}/index.html", schemas)
            if new != text:
                base.write_text(new, encoding="utf-8")
                patched += 1
        for kind in ("terms", "privacy"):
            p = site / lang / f"{kind}.html"
            if p.is_file():
                schema = {
                    "@context": "https://schema.org",
                    "@type": "WebPage",
                    "name": cfg.content(lang)[kind]["title"],
                    "inLanguage": lang,
                    "isPartOf": {"@type": "WebSite", "name": cfg.brand, "url": cfg.base + "/"},
                }
                legal_desc = {
                    (
                        "terms",
                        "ru",
                    ): "Условия использования бота раскладов Таро и покупки внутри Telegram: ограничения, возвраты и поддержка.",
                    (
                        "terms",
                        "en",
                    ): "Destiny Oracle terms of use and purchases inside Telegram: limits, refunds and support.",
                    (
                        "privacy",
                        "ru",
                    ): "Политика конфиденциальности: какие данные обрабатывает бот, кто их получает и как их удалить.",
                    (
                        "privacy",
                        "en",
                    ): "Destiny Oracle privacy policy: what the bot processes, who receives it and how to delete it.",
                }.get((kind, lang))
                text = p.read_text(encoding="utf-8")
                new = patch_head(
                    text, cfg, lang, f"{lang}/{kind}.html", [schema], description=legal_desc
                )
                if new != text:
                    p.write_text(new, encoding="utf-8")
                    patched += 1
    return patched


def _content_page_langs(kind: str, slug: str, cfg: Config) -> tuple[str, ...]:
    """Языки, в которых существует страница (hreflang не ссылается на отсутствующее)."""
    return tuple(lg for lg in cfg.langs if generated.load(kind, lg, slug))


def _card_pages(cfg: Config, site: Path) -> int:
    """Страницы карт: полный рендер из кэша; og:image — картой колоды."""
    made = 0
    from scripts import build_site

    for card in cfg.cards:
        for lang in cfg.langs:
            note = generated.load("cards", lang, card.slug)
            if not note:
                continue
            page_langs = _content_page_langs("cards", card.slug, cfg)
            if lang not in page_langs:
                continue
            path = f"{lang}/cards/{card.slug}/index.html"
            name = card.name_for(lang)
            h1 = build_site.card_h1(lang, name)
            meta_title = note.get("meta_title") or h1
            meta_description = note.get("meta_description", "")[:175]
            body = build_site.card_body({"bot_username": cfg.bot_username}, lang, card.slug, note)
            schemas = [
                render.schema_breadcrumbs(
                    cfg,
                    lang,
                    [
                        (cfg.brand, f"{lang}/index.html"),
                        (cfg.content(lang)["cards"]["title"], f"{lang}/cards/index.html"),
                        (h1, path),
                    ],
                    path,
                ),
                render.schema_article(cfg, lang, h1, meta_description, path),
            ]
            if note.get("faq"):
                schemas.append(render.schema_faqpage_from(note["faq"]))
            page = render.chrome(
                cfg,
                lang,
                path,
                meta_title,
                meta_description,
                body,
                head_extra=render.jsonld(*schemas),
                page_langs=page_langs,
                image=cfg.url(f"cards/{card.file}"),
            )
            (site / path).parent.mkdir(parents=True, exist_ok=True)
            (site / path).write_text(page, encoding="utf-8")
            made += 1
    return made


def _spread_pages(cfg: Config, site: Path) -> int:
    made = 0
    from scripts import build_site

    for spec in SPREADS.values():
        for lang in cfg.langs:
            note = generated.load("spreads", lang, spec["slug"])
            if not note:
                continue
            page_langs = _content_page_langs("spreads", spec["slug"], cfg)
            if lang not in page_langs:
                continue
            path = f"{lang}/spreads/{spec['slug']}/index.html"
            title = spec["title"][lang]
            body = build_site.spread_body(
                {"bot_username": cfg.bot_username}, lang, spec["slug"], note
            )
            schemas = [
                render.schema_breadcrumbs(
                    cfg,
                    lang,
                    [
                        (cfg.brand, f"{lang}/index.html"),
                        (cfg.content(lang)["spreads"]["title"], f"{lang}/spreads/index.html"),
                        (title, path),
                    ],
                    path,
                ),
                render.schema_article(cfg, lang, title, note.get("meta_description", ""), path),
            ]
            if note.get("faq"):
                schemas.append(render.schema_faqpage_from(note["faq"]))
            page = render.chrome(
                cfg,
                lang,
                path,
                note.get("meta_title") or title,
                note.get("meta_description", ""),
                body,
                head_extra=render.jsonld(*schemas),
                page_langs=page_langs,
            )
            (site / path).parent.mkdir(parents=True, exist_ok=True)
            (site / path).write_text(page, encoding="utf-8")
            made += 1
    return made


def _guide_pages(cfg: Config, site: Path) -> int:
    made = 0
    from scripts import build_site

    for slug in dict.fromkeys(generated.slugs("guides", "en") + generated.slugs("guides", "ru")):
        for lang in cfg.langs:
            note = generated.load("guides", lang, slug)
            if not note:
                continue
            page_langs = _content_page_langs("guides", slug, cfg)
            if lang not in page_langs:
                continue
            path = f"{lang}/guides/{slug}/index.html"
            title = note.get("meta_title", slug)
            body = build_site.guide_body({"bot_username": cfg.bot_username}, lang, slug, note)
            schemas = [
                render.schema_breadcrumbs(
                    cfg,
                    lang,
                    [
                        (cfg.brand, f"{lang}/index.html"),
                        (cfg.content(lang)["guides"]["title"], f"{lang}/guides/index.html"),
                        (title, path),
                    ],
                    path,
                ),
                render.schema_article(cfg, lang, title, note.get("meta_description", ""), path),
            ]
            if note.get("faq"):
                schemas.append(render.schema_faqpage_from(note["faq"]))
            page = render.chrome(
                cfg,
                lang,
                path,
                title,
                note.get("meta_description", ""),
                body,
                head_extra=render.jsonld(*schemas),
                page_langs=page_langs,
            )
            (site / path).parent.mkdir(parents=True, exist_ok=True)
            (site / path).write_text(page, encoding="utf-8")
            made += 1
    return made


def _special_pages(cfg: Config, site: Path) -> int:
    made = 0
    from scripts import build_site

    for slug in dict.fromkeys(generated.slugs("special", "en") + generated.slugs("special", "ru")):
        for lang in cfg.langs:
            note = generated.load("special", lang, slug)
            if not note:
                continue
            page_langs = _content_page_langs("special", slug, cfg)
            if lang not in page_langs:
                continue
            path = f"{lang}/{slug}/index.html"
            title = note.get("meta_title", slug)
            body = build_site.special_body({"bot_username": cfg.bot_username}, lang, slug, note)
            schemas = [
                render.schema_breadcrumbs(
                    cfg, lang, [(cfg.brand, f"{lang}/index.html"), (title, path)], path
                ),
                render.schema_article(cfg, lang, title, note.get("meta_description", ""), path),
            ]
            if note.get("faq"):
                schemas.append(render.schema_faqpage_from(note["faq"]))
            page = render.chrome(
                cfg,
                lang,
                path,
                title,
                note.get("meta_description", ""),
                body,
                head_extra=render.jsonld(*schemas),
                page_langs=page_langs,
            )
            (site / path).parent.mkdir(parents=True, exist_ok=True)
            (site / path).write_text(page, encoding="utf-8")
            made += 1
    return made


def _catalogs(cfg: Config, site: Path) -> int:
    """Каталоги карт/раскладов/гайдов: полный рендер + CollectionPage."""
    made = 0
    from scripts import build_site
    from seo.config import SPREADS

    for lang in cfg.langs:
        # карты
        slugs = generated.slugs("cards", lang)
        if slugs:
            path = f"{lang}/cards/index.html"
            c = cfg.content(lang)["cards"]
            rows = ""
            names: list[str] = []
            for s in slugs:
                card = next(x for x in cfg.cards if x.slug == s)
                names.append(card.name_for(lang))
                rows += (
                    f'<a class="city-row" href="{render.rel(path, f"{lang}/cards/{s}/index.html")}">'
                    f'<span class="city-name">{render.esc(build_site.card_h1(lang, card.name_for(lang)))}</span>'
                    f'<span class="city-meta">{render._ICONS["chev"]}</span></a>'  # noqa: SLF001
                )
            hub = {
                "ru": "Значения карт с разбором сцены Райдера—Уэйта и переходом в Telegram-бот: выбрать карту дня можно прямо со страницы.",
                "en": "Card meanings with Rider-Waite scene notes and a hop into the Telegram bot: pick a card of the day right from the page.",
            }[lang]
            body = (
                f'<main class="wrap"><article><h1>{render.esc(c["title"])}</h1>'
                f'<p class="lede">{render.esc(c["lead"])}</p><p>{render.esc(hub)}</p>'
                f'<div class="city-list">{rows}</div></article></main>'
            )
            schema = {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": c["title"],
                "inLanguage": lang,
                "mainEntity": render.schema_itemlist(cfg, c["title"], names)["itemListElement"],
            }
            page = render.chrome(
                cfg,
                lang,
                path,
                f"{c['title']} — {cfg.brand}",
                f"{c['lead']} {hub}"[:175],
                body,
                head_extra=render.jsonld(schema),
            )
            (site / path).write_text(page, encoding="utf-8")
            made += 1
        # расклады (все 4 всегда)
        path = f"{lang}/spreads/index.html"
        sp = cfg.content(lang)["spreads"]
        rows = ""
        names = []
        for spec in SPREADS.values():
            names.append(spec["title"][lang])
            rows += (
                f'<a class="city-row" href="{render.rel(path, f"{lang}/spreads/{spec['slug']}/index.html")}">'
                f'<span class="city-name">{render.esc(spec["title"][lang])}</span>'
                f'<span class="city-meta"><span>{spec["card_count"]}</span>{render._ICONS["chev"]}</span></a>'  # noqa: SLF001
            )
        hub = {
            "ru": "Четыре формата бота: от быстрого «Да или Нет» до глубокого разбора отношений. У каждого — своя страница с позициями и примером вопроса; кнопка ведёт в Telegram с меткой источника.",
            "en": "Four bot formats: from a quick yes/no to a deep relationship reading. Each has its own page with positions and a sample question; the button opens Telegram with a source tag.",
        }[lang]
        body = (
            f'<main class="wrap"><article><h1>{render.esc(sp["title"])}</h1>'
            f'<p class="lede">{render.esc(sp["lead"])}</p><p>{render.esc(hub)}</p>'
            f'<div class="city-list">{rows}</div></article></main>'
        )
        schema = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": sp["title"],
            "inLanguage": lang,
            "mainEntity": render.schema_itemlist(cfg, sp["title"], names)["itemListElement"],
        }
        page = render.chrome(
            cfg,
            lang,
            path,
            f"{sp['title']} — {cfg.brand}",
            f"{sp['lead']} {hub}"[:175],
            body,
            head_extra=render.jsonld(schema),
        )
        (site / path).write_text(page, encoding="utf-8")
        made += 1
        # гайды
        gslugs = generated.slugs("guides", lang)
        if gslugs:
            path = f"{lang}/guides/index.html"
            g = cfg.content(lang)["guides"]
            rows = ""
            names = []
            for s in gslugs:
                t = (generated.load("guides", lang, s) or {}).get("meta_title", s)
                names.append(t)
                rows += (
                    f'<a class="city-row" href="{render.rel(path, f"{lang}/guides/{s}/index.html")}">'
                    f'<span class="city-name">{render.esc(t)}</span>'
                    f'<span class="city-meta">{render._ICONS["chev"]}</span></a>'  # noqa: SLF001
                )
            ghub = {
                "ru": "Как формулировать вопрос, как читать перевёрнутые карты и как читать расклад из трёх карт. Руководства написаны на практике проекта; кнопка ведёт в бота с меткой источника.",
                "en": "How to phrase a question, how to read reversed cards and how to read a three-card spread. The guides come from project practice; the button opens the bot with a source tag.",
            }[lang]
            body = (
                f'<main class="wrap"><article><h1>{render.esc(g["title"])}</h1>'
                f'<p class="lede">{render.esc(g["lead"])}</p><p>{render.esc(ghub)}</p>'
                f'<div class="city-list">{rows}</div></article></main>'
            )
            schema = {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": g["title"],
                "inLanguage": lang,
                "mainEntity": render.schema_itemlist(cfg, g["title"], names)["itemListElement"],
            }
            page = render.chrome(
                cfg,
                lang,
                path,
                f"{g['title']} — {cfg.brand}",
                f"{g['lead']} {ghub}"[:175],
                body,
                head_extra=render.jsonld(schema),
            )
            (site / path).write_text(page, encoding="utf-8")
            made += 1
    return made


def _sitemap(cfg: Config, site: Path, today: str) -> str:
    """Пересборка sitemap.xml по фактическим страницам + lastmod; все .html кроме 404/app."""
    urls = []
    for page in sorted(site.rglob("*.html")):
        rel_p = page.relative_to(site).as_posix()
        if rel_p.startswith("app/") or rel_p == "404.html" or rel_p == "index.html":
            continue
        mod = lastmod_for(_lastmod_source(cfg, rel_p), today)
        loc = cfg.url(rel_p[:-10] if rel_p.endswith("index.html") else rel_p)
        urls.append(f"<url><loc>{loc}</loc><lastmod>{mod}</lastmod></url>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(urls)
        + "</urlset>\n"
    )
    (site / "sitemap.xml").write_text(xml, encoding="utf-8")
    return xml


def _root_and_404(cfg: Config, site: Path) -> None:
    """Корневой редирект по языку браузера и 404."""
    default = "en" if "en" in cfg.langs else cfg.langs[0]
    langs_links = " · ".join(
        f'<a href="{code}/index.html">{name}</a>'
        for code, name in (("ru", "Русский"), ("en", "English"))
        if code in cfg.langs
    )
    chain = f'"{default}"'
    for code in reversed([c for c in cfg.langs if c != default]):
        chain = f'l.indexOf("{code}")===0?"{code}":({chain})'
    redirect = f"""<!doctype html>
<html lang="{default}"><head><meta charset="utf-8"><title>{render.esc(cfg.brand)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="canonical" href="{cfg.url(f"{default}/index.html")}">
{render.hreflang_links(cfg, f"{default}/index.html", {c: f"{c}/index.html" for c in cfg.langs})}
<script>var l=((navigator.languages&&navigator.languages[0])||navigator.language||"{default}").toLowerCase();location.replace(({chain})+"/index.html");</script>
<noscript><meta http-equiv="refresh" content="0; url={default}/index.html"></noscript></head>
<body><p>{langs_links}</p></body></html>
"""
    (site / "index.html").write_text(redirect, encoding="utf-8")
    not_found = f"""<!doctype html>
<html lang="{default}"><head><meta charset="utf-8"><title>404</title><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body><p>404 · {langs_links}</p></body></html>
"""
    (site / "404.html").write_text(not_found, encoding="utf-8")


def _inject_engines(cfg: Config, site: Path, meta: engines.EngineMeta) -> int:
    """Яндекс-теги на все страницы сборки. Идемпотентно: маркер — имя мета-тега."""
    head_rows = engines.head_tags(meta)
    metrica = engines.metrica_block(meta)
    injected = 0
    for page in sorted(site.rglob("*.html")):
        text = page.read_text(encoding="utf-8")
        new = text
        add_head = "".join(tag for marker, tag in head_rows if f'name="{marker}"' not in new)
        if add_head and "</head>" in new:
            new = new.replace("</head>", add_head + "</head>", 1)
        if metrica and "mc.yandex.ru/metrika" not in new and "</body>" in new:
            new = new.replace("</body>", metrica + "</body>", 1)
        if new != text:
            page.write_text(new, encoding="utf-8")
            injected += 1
    return injected


def run(cfg: Config, site: Path, *, today: str | None = None) -> dict[str, int]:
    """Вся пост-обработка; возвращает счётчики для лога/CI."""
    today = today or date.today().isoformat()
    stats: dict[str, int] = {}
    stats["patched_head"] = _patch_built_pages(cfg, site)
    stats["cards"] = _card_pages(cfg, site)
    stats["spreads"] = _spread_pages(cfg, site)
    stats["guides"] = _guide_pages(cfg, site)
    stats["special"] = _special_pages(cfg, site)
    stats["catalogs"] = _catalogs(cfg, site)
    _root_and_404(cfg, site)
    _sitemap(cfg, site, today)
    meta = engines.load(cfg)
    stats["engine_pages"] = _inject_engines(cfg, site, meta)
    if (SITE_DIR / "static" / "og.png").is_file():
        shutil.copy(SITE_DIR / "static" / "og.png", site / "static" / "og.png")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", default="_site", help="директория сборки (как в build_site)")
    parser.add_argument(
        "--today",
        nargs="?",
        const=True,
        default=None,
        help="дата для lastmod (ISO); без значения — сегодня",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    site = Path(args.site)
    if not site.is_dir():
        return 1
    stats = run(load_config(), site, today=args.today if isinstance(args.today, str) else None)
    for key, val in sorted(stats.items()):
        print(f"{key}: {val}")
    print(f"enhance: готово → {site}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
