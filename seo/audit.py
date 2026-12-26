"""SEO-аудит: python -m seo audit --site https://… | --dir _site [--report файл.md].

Проверяет любой источник: живой сайт (скачивает robots/sitemap/страницы) или локальную сборку
(_site после build_site + enhance). Разбор HTML — регулярками: сборка детерминирована,
тяжёлый парсер не нужен, COGS = $0.

Категории и 30+ проверок:
  Индексация   robots, sitemap валиден и полон, 200 по всем URL, нет noindex, canonical, https
  Мета         title 10–65 и уникален, description 70–175 и уникальна, og:*, twitter:card
  Структура    один h1, иерархия без пропусков, lang по пути, hreflang ru/en + x-default
  Контент      объём текста (thin content по типу страницы), плейсхолдеры {…}/TODO, битая кодировка
  Ссылки       битые внутренние (по файлам, с учётом каталогов-страниц)
  Веса         HTML ≤ 120 KB, CSS ≤ 60 KB одним файлом, сторонние скрипты в head
  Schema       ld+json есть и валиден; лендинг — SoftwareApplication+FAQPage,
               контентные страницы — Article+BreadcrumbList
  Прочее       favicon, 404.html, lastmod в sitemap, alt у изображений
  Яндекс       мета-верификация Вебмастера, счётчик Метрики

Severity: critical (мешает индексации), warning, info. Отчёт Markdown; exit code 1,
если есть critical — удобно для CI (аудит локальной сборки перед деплоем).
"""

import argparse
import html as html_mod
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import httpx

from seo.config import Config
from seo.config import load as load_config

logger = logging.getLogger(__name__)

CRITICAL, WARN, INFO, OK = "critical", "warning", "info", "ok"
_SCRIPTS_HEAD = re.compile(r"<head.*?</head>", re.DOTALL)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE)
_DESC = re.compile(r'<meta name="description" content="([^"]*)"', re.IGNORECASE)
_ROBOTS_META = re.compile(r'<meta name="robots" content="([^"]*)"', re.IGNORECASE)
_CANONICAL = re.compile(r'<link rel="canonical" href="([^"]+)"', re.IGNORECASE)
_HREFLANG = re.compile(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)"', re.IGNORECASE)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.DOTALL | re.IGNORECASE)
_HEADINGS = re.compile(r"<h([1-6])[^>]*>", re.IGNORECASE)
_LDJ = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
_OG = re.compile(r'<meta property="og:([a-z:]+)" content="([^"]*)"', re.IGNORECASE)
_TWITTER = re.compile(r'<meta name="twitter:card" content="([^"]*)"', re.IGNORECASE)
_LINK = re.compile(r'(?:href|src)="([^"]+)"', re.IGNORECASE)
_IMG = re.compile(r"<img[^>]*>", re.IGNORECASE)
_ALT = re.compile(r'alt="([^"]*)"', re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\{[a-z_]+\}")
_TAGS_RE = re.compile(r"<[^>]+>")
_WORD = re.compile(r"[A-Za-zА-Яа-яЁё]+")
_SERV_MARK = {"critical": "[!]", "warning": "[~]", "info": "[i]", "ok": "[ok]"}


def _is_card(rel: str) -> bool:
    return "/cards/" in rel and not rel.endswith("cards/index.html")


def _is_content(rel: str) -> bool:
    """Контентная страница: карта/расклад/гайд/сезонная (не каталог, не лендинг, не legal)."""
    if _is_card(rel):
        return True
    if rel in ("ru/index.html", "en/index.html") or rel.endswith(("terms.html", "privacy.html")):
        return False
    if re.match(r"^[a-z]{2}/(cards|spreads|guides)/index\.html$", rel):  # каталоги
        return False
    if rel.startswith(("ru/spreads/", "en/spreads/", "ru/guides/", "en/guides/")):
        return True
    if rel.startswith(("ru/arcana-2027", "en/arcana-2027")):
        return True
    return False


def _thin_limit(rel: str) -> int:
    if rel.endswith("terms.html") or rel.endswith("privacy.html"):
        return 100
    if _is_card(rel):
        return 250  # расширенная страница карты: сцена, положения, контексты, сочетания и FAQ
    if _is_content(rel):
        return 250  # полноценные авторские страницы раскладов, руководств и сезонного прогноза
    if re.match(r"^[a-z]{2}/(cards|spreads|guides)/index\.html$", rel):
        return 60  # хаб-страница навигации
    if rel.endswith("index.html"):
        return 350  # лендинг: hero + how + тизеры + faq
    return 250


@dataclass
class Page:
    """Страница аудита: относительный путь, URL и HTML (dir: с диска, live: скачана)."""

    rel: str
    url: str
    html: str

    @property
    def nice_url(self) -> str:
        """URL без хвостового index.html — как страница выглядит в sitemap и canonical."""
        return self.url[:-10] if self.url.endswith("index.html") else self.url


@dataclass
class Finding:
    """Одна находка аудита."""

    check: str
    severity: str
    page: str
    message: str

    @property
    def line(self) -> str:
        mark = _SERV_MARK.get(self.severity, "[?]")
        return f"{mark} {self.check}: {self.message}" + (f" — {self.page}" if self.page else "")


class Report:
    """Сбор находок; проверка «выполнена» добавляет finding только при проблеме."""

    def __init__(self) -> None:
        self.items: list[Finding] = []
        self.ok_count = 0
        self.pages = 0

    def add(self, check: str, severity: str, message: str, page: str = "") -> None:
        self.items.append(Finding(check, severity, page, message))

    def ok(self, check: str, message: str) -> None:
        self.ok_count += 1
        logger.debug("ok: %s: %s", check, message)

    @property
    def counts(self) -> dict[str, int]:
        c = {CRITICAL: 0, WARN: 0, INFO: 0}
        for i in self.items:
            c[i.severity] = c.get(i.severity, 0) + 1
        return c

    def markdown(self, target: str, extra: str = "") -> str:
        now = date.today().isoformat()
        c = self.counts
        lines = [
            f"# SEO-аудит — {target}",
            f"*{now} · страниц проверено: {self.pages} · "
            f"критично: {c[CRITICAL]} · предупреждений: {c[WARN]} · инфо: {c[INFO]} · пройдено: {self.ok_count}*",
            "",
        ]
        if extra:
            lines += [extra, ""]
        for sev, title in ((CRITICAL, "Критично"), (WARN, "Предупреждения"), (INFO, "Инфо")):
            rows = [i for i in self.items if i.severity == sev]
            if not rows:
                continue
            lines.append(f"## {title}")
            by_check: dict[str, list[Finding]] = {}
            for i in rows:
                by_check.setdefault(i.check, []).append(i)
            for check, items in sorted(by_check.items()):
                pages = ", ".join(sorted({i.page for i in items if i.page})[:8])
                lines.append(
                    f"- **{check}** — {items[0].message}" + (f" (`{pages}`)" if pages else "")
                )
            lines.append("")
        lines.append("## Пройдено")
        lines.append(f"Проверок без замечаний: {self.ok_count}.")
        return "\n".join(lines) + "\n"


def _text_of(html: str) -> str:
    """Видимый текст: без head/script/style/тегов."""
    body = html.split("</head>", 1)[-1]
    body = re.sub(
        r"<script.*?</script>|<style.*?</style>|<svg.*?</svg>", " ", body, flags=re.DOTALL
    )
    return _TAGS_RE.sub(" ", body)


def _word_count(html: str) -> int:
    text = _text_of(html)
    return len(_WORD.findall(text))


def check_page(r: Report, page: Page, cfg: Config | None) -> None:
    """Все проверки одной страницы (кроме межстраничных: дубли, sitemap, ссылки)."""
    html = page.html
    rel = page.rel
    r.pages += 1
    # служебные: заглушка Mini App и корневой редирект — контентом не являются
    if "app/" in rel or rel == "index.html":
        return
    # — индексация
    robots = _ROBOTS_META.search(html)
    if robots and "noindex" in robots.group(1).lower():
        r.add("noindex", CRITICAL, "страница закрыта от индексации meta robots", rel)
    if page.url.startswith("http://"):
        r.add("https", CRITICAL, "страница отдана по http", rel)
    title = _TITLE.search(html)
    if not title or not title.group(1).strip():
        r.add("title", CRITICAL, "нет <title>", rel)
    else:
        t_len = len(html_mod.unescape(title.group(1)).strip())
        if not 10 <= t_len <= 65:
            r.add("title", WARN, f"длина title {t_len} знаков (норма 10–65)", rel)
    desc = _DESC.search(html)
    if not desc or not desc.group(1).strip():
        r.add("description", CRITICAL, "нет meta description", rel)
    else:
        # длины меряем по тексту, а не по HTML-сущностям (&#x27; и &quot; раздули бы счёт)
        d_len = len(html_mod.unescape(desc.group(1)).strip())
        if not 70 <= d_len <= 175:
            r.add("description", WARN, f"длина description {d_len} (норма 70–175)", rel)
    canon = _CANONICAL.search(html)
    if not canon:
        r.add("canonical", CRITICAL, "нет canonical", rel)
    # — структура
    h1s = _H1.findall(html)
    if len(h1s) != 1:
        r.add(
            "h1", CRITICAL if len(h1s) == 0 else WARN, f"страница содержит {len(h1s)} тегов h1", rel
        )
    levels = [
        int(m) for m in _HEADINGS.findall(re.sub(r"<head.*?</head>", "", html, flags=re.DOTALL))
    ]
    if levels and levels[0] != 1:
        r.add("headings", WARN, f"первый заголовок страницы — h{levels[0]}, а не h1", rel)
    for a, b in zip(levels, levels[1:], strict=False):
        if b > a + 1:
            r.add("headings", WARN, f"пропуск уровня заголовков h{a} → h{b}", rel)
            break
    # — hreflang
    alts = _HREFLANG.findall(html)
    if not alts:
        r.add("hreflang", WARN, "нет ссылок hreflang на другие языки", rel)
    else:
        codes = {a.lower() for a, _ in alts}
        if "x-default" not in codes:
            r.add("hreflang", WARN, "нет hreflang x-default", rel)
        bad = {c for c in codes if c not in {"ru", "en", "x-default"}}
        if bad:
            r.add("hreflang", WARN, f"подозрительные коды языков: {', '.join(sorted(bad))}", rel)
    # — OG/Twitter
    og = {f"og:{k}": v for k, v in _OG.findall(html)}
    for prop in ("og:title", "og:description", "og:url", "og:type"):
        if not og.get(prop):
            r.add("opengraph", WARN, f"нет {prop}", rel)
    if not og.get("og:image"):
        r.add("opengraph", WARN, "нет og:image (карточка в соцсетях без картинки)", rel)
    if not og.get("og:locale"):
        r.add("opengraph", INFO, "нет og:locale", rel)
    if not _TWITTER.search(html):
        r.add("twitter-card", INFO, "нет twitter:card", rel)
    # — контент
    if "\ufffd" in html:
        r.add("encoding", CRITICAL, "в тексте символ U+FFFD — битая кодировка", rel)
    text = _text_of(html)
    ph = _PLACEHOLDER.search(re.sub(r"<script.*?</script>", " ", text, flags=re.DOTALL))
    if ph:
        r.add("placeholders", CRITICAL, f"в тексте остался плейсхолдер {ph.group(0)}", rel)
    if re.search(r"\b(TODO|XXX)\b", text):
        r.add("placeholders", WARN, "в тексте TODO/XXX", rel)
    wc = _word_count(html)
    limit = _thin_limit(rel)
    if wc < limit:
        r.add(
            "thin-content",
            WARN if limit > 100 else INFO,
            f"мало текста: ~{wc} слов (порог {limit})",
            rel,
        )
    # — ld+json
    blocks = _LDJ.findall(html)
    if not blocks:
        r.add("json-ld", WARN, "нет structured data (JSON-LD)", rel)
    types: list[str] = []
    for b in blocks:
        try:
            data = json.loads(b)
        except ValueError:
            r.add("json-ld", CRITICAL, "блок ld+json не парсится как JSON", rel)
            continue
        if isinstance(data, dict):
            types.append(str(data.get("@type", "")))
    if rel.endswith("index.html") and not _is_content(rel) and rel.count("/") == 1:
        need = {"SoftwareApplication", "FAQPage"}
        if not need & set(types):
            r.add("json-ld", WARN, "на лендинге нет SoftwareApplication/FAQPage", rel)
    if _is_content(rel):
        if "Article" not in types:
            r.add("json-ld", WARN, "на контентной странице нет Article", rel)
        if "BreadcrumbList" not in types:
            r.add("json-ld", INFO, "нет BreadcrumbList", rel)
        if "FAQPage" not in types:
            r.add("json-ld", INFO, "нет FAQPage (есть FAQ в контенте?)", rel)
    # — веса и скрипты
    size_kb = len(html.encode()) / 1024
    if size_kb > 120:
        r.add("page-weight", WARN, f"HTML весит {size_kb:.0f} KB (> 120 KB)", rel)
    head = _SCRIPTS_HEAD.search(html)
    if head:
        third_party = re.findall(r'<script src="(https?://[^"]+)"', head.group(0))
        if third_party and "telegram-web-app.js" not in " ".join(third_party):
            r.add("render-blocking", WARN, f"сторонние скрипты в head: {third_party[0][:60]}", rel)
    imgs = _IMG.findall(html)
    without_alt = [i for i in imgs if not _ALT.search(i)]
    if without_alt:
        r.add("img-alt", WARN, f"{len(without_alt)} изображений без alt", rel)
    # — язык страницы
    m = re.search(r'<html lang="([a-zA-Z-]+)"', html)
    if not m:
        r.add("lang-attr", CRITICAL, "нет атрибута lang у <html>", rel)
    elif cfg and rel[:2] in cfg.langs and m.group(1)[:2] != rel[:2]:
        r.add("lang-attr", CRITICAL, f"lang={m.group(1)} не совпадает с путём /{rel[:2]}/", rel)


def _check_duplicates(r: Report, pages: list[Page]) -> None:
    """Межстраничное: уникальность title/description (кроме служебных страниц)."""
    seen_t: dict[str, str] = {}
    seen_d: dict[str, str] = {}
    for p in pages:
        if p.rel == "index.html" or p.rel.startswith("app/"):
            continue
        t = _TITLE.search(p.html)
        d = _DESC.search(p.html)
        if t:
            v = t.group(1).strip()
            if v in seen_t:
                r.add("title-unique", WARN, f"title повторяется с {seen_t[v]}", p.rel)
            else:
                seen_t[v] = p.rel
        if d:
            v = d.group(1).strip()
            if v in seen_d:
                r.add("description-unique", WARN, f"description повторяется с {seen_d[v]}", p.rel)
            else:
                seen_d[v] = p.rel


def _check_sitemap(r: Report, pages: list[Page], sitemap_xml: str | None, cfg: Config) -> None:
    """Полнота sitemap: все страницы попали, перечисленные существуют, есть lastmod.

    Сравнение в «красивой» форме: /en/cards/the-fool/ == /en/cards/the-fool/index.html."""
    in_map = [u.rstrip("/") for u in re.findall(r"<loc>([^<]+)</loc>", sitemap_xml or "")]
    if sitemap_xml is None:
        r.add("sitemap", CRITICAL, "sitemap.xml не найден")
        return
    r.ok("sitemap", "sitemap.xml найден")
    if not in_map:
        r.add("sitemap", CRITICAL, "sitemap.xml пуст")
        return
    content_urls = {
        p.nice_url.rstrip("/")
        for p in pages
        if p.rel != "index.html" and not p.rel.startswith("app/") and p.rel != "404.html"
    }
    missing = [u for u in in_map if u not in content_urls]
    if missing:
        r.add(
            "sitemap",
            CRITICAL,
            f"{len(missing)} URL из sitemap не найдены среди страниц: {missing[0]}",
        )
    orphan = sorted(content_urls - set(in_map))
    if orphan:
        names = [o.rsplit("/", 1)[-1] for o in orphan]
        r.add(
            "sitemap", WARN, f"{len(orphan)} страниц не в sitemap: {', '.join(sorted(names)[:3])}"
        )
    if "<lastmod>" not in sitemap_xml:
        r.add("sitemap-lastmod", INFO, "в sitemap нет <lastmod>")


def _target_exists(site: Path, rel_page: str, href: str) -> bool:
    """Внутренняя ссылка существует: файл, .html-страница или каталог с index.html."""
    import posixpath

    target = posixpath.normpath(
        posixpath.join(posixpath.dirname(rel_page), href.split("#")[0].split("?")[0])
    )
    if target in (".", ""):
        return True  # ссылка на текущий каталог (корневая «/» не используется)
    t = site / target
    return t.exists() or (t.with_suffix(".html")).exists() or (t / "index.html").exists()


def _check_links_dir(r: Report, pages: list[Page], site: Path) -> None:
    """Битые внутренние ссылки локальной сборки (с учётом каталогов-страниц)."""
    for p in pages:
        for href in _LINK.findall(p.html):
            if href.startswith(("http://", "https://", "mailto:", "tg:", "#", "data:")):
                continue
            if not _target_exists(site, p.rel, href):
                r.add("broken-links", CRITICAL, f"битая ссылка {href}", p.rel)


def _check_links_live(r: Report, pages: list[Page], http: httpx.Client, base: str) -> None:
    """Внешние ссылки живого сайта: HEAD с бюджетом (не DDOSим свой сайт)."""
    checked: set[str] = set()
    for p in pages:
        for href in _LINK.findall(p.html):
            if not href.startswith(("http://", "https://")):
                continue
            if href in checked:
                continue
            checked.add(href)
            if len(checked) > 25:
                return
            try:
                resp = http.head(href, timeout=10)
                if resp.status_code >= 400:
                    r.add("broken-links", WARN, f"{href} → HTTP {resp.status_code}", p.rel)
            except httpx.HTTPError as e:
                r.add(
                    "broken-links",
                    INFO,
                    f"{href}: {type(e).__name__} — хост не ответил из CI (возможно, анти-бот)",
                    p.rel,
                )
            time.sleep(0.1)


def _check_engines(r: Report, pages: list[Page]) -> None:
    """Готовность к Яндексу: инфо — пока не настроено."""
    content = [p for p in pages if p.rel not in ("index.html", "404.html") and "app/" not in p.rel]
    if not content:
        return
    if not any('name="yandex-verification"' in p.html for p in content):
        r.add(
            "yandex",
            INFO,
            "нет meta yandex-verification — добавить сайт в Яндекс.Вебмастер, задать секрет YANDEX_VERIFICATION (seo/README.md)",
        )
    if not any("mc.yandex.ru/metrika" in p.html for p in content):
        r.add("yandex-metrica", INFO, "нет счётчика Яндекс.Метрики (секрет YANDEX_METRICA_ID)")


_ARTICLE_RE = re.compile(r"<article[^>]*>(.*?)</article>", re.DOTALL | re.IGNORECASE)
_CTA_SECTION_RE = re.compile(r'<section class="cta-block".*?</section>', re.DOTALL | re.IGNORECASE)


def _card_shingles(html: str, n: int = 6) -> set[tuple[str, ...]]:
    """Extract lowercase word n-grams from card <article> excluding CTA buttons."""
    m = _ARTICLE_RE.search(html)
    body = m.group(1) if m else html
    body = _CTA_SECTION_RE.sub(" ", body)
    words = [w.lower() for w in _WORD.findall(_TAGS_RE.sub(" ", body))]
    if len(words) < n:
        return set()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def _check_card_uniqueness(r: Report, pages: list[Page]) -> None:
    """Detect templated/scaled boilerplate across card pages of the same language."""
    by_lang: dict[str, list[tuple[str, set[tuple[str, ...]]]]] = {}
    for p in pages:
        if not _is_card(p.rel):
            continue
        lang = p.rel.split("/", 1)[0]
        shingles = _card_shingles(p.html)
        if shingles:
            by_lang.setdefault(lang, []).append((p.rel, shingles))

    for lang, entries in sorted(by_lang.items()):
        if len(entries) < 4:
            continue
        doc_freq: dict[tuple[str, ...], int] = {}
        for _, sh in entries:
            for gram in sh:
                doc_freq[gram] = doc_freq.get(gram, 0) + 1
        ratios = [sum(1 for gram in sh if doc_freq[gram] >= 3) / len(sh) for _, sh in entries]
        avg_ratio = sum(ratios) / len(ratios)
        if avg_ratio >= 0.30:
            r.add(
                "content-uniqueness",
                INFO,
                f"{lang}: высокая доля шаблонного текста в картах (~{avg_ratio:.0%}) — "
                f"обновите через python -m seo generate --langs {lang} --force с LLM",
            )
        else:
            r.ok(
                "content-uniqueness", f"{lang}: уникальность карт в норме (шаблон ~{avg_ratio:.0%})"
            )


def audit_dir(cfg: Config, site: Path) -> Report:
    """Аудит локальной сборки: всё с диска, быстрые проверки битых ссылок по файлам."""
    r = Report()
    pages: list[Page] = []
    for p in sorted(site.rglob("*.html")):
        rel_p = p.relative_to(site).as_posix()
        if rel_p == "404.html":
            continue
        url = cfg.url(rel_p)
        pages.append(Page(rel_p, url, p.read_text(encoding="utf-8")))
    before = len(r.items)
    for page in pages:
        check_page(r, page, cfg)
        if len(r.items) == before:
            r.ok("page", f"{page.rel}: замечаний нет")
        before = len(r.items)
    robots = site / "robots.txt"
    if not robots.is_file():
        r.add("robots", CRITICAL, "нет robots.txt в сборке")
    elif "Sitemap:" not in robots.read_text(encoding="utf-8"):
        r.add("robots", WARN, "в robots.txt нет ссылки на sitemap")
    sitemap = (
        (site / "sitemap.xml").read_text(encoding="utf-8")
        if (site / "sitemap.xml").is_file()
        else None
    )
    _check_sitemap(r, pages, sitemap, cfg)
    _check_duplicates(r, pages)
    _check_card_uniqueness(r, pages)
    _check_engines(r, pages)
    _check_links_dir(r, pages, site)
    css_files = list(site.rglob("*.css"))
    if len(css_files) > 1:
        r.add("css-weight", INFO, f"{len(css_files)} CSS-файлов, можно объединить")
    big = [c for c in css_files if c.stat().st_size > 60 * 1024]
    if big:
        r.add("css-weight", WARN, f"CSS больше 60 KB: {big[0].name}")
    if not (site / "static" / "favicon.svg").is_file() and not list(site.rglob("favicon*")):
        r.add("favicon", CRITICAL, "нет favicon")
    return r


def audit_live(cfg: Config, base_url: str, *, max_pages: int = 80) -> Report:
    """Аудит живого сайта: sitemap → страницы; живой сайт может отставать от репозитория."""
    r = Report()
    base = base_url.rstrip("/")
    with httpx.Client(
        headers={"User-Agent": "Mozilla/5.0 (compatible; DestinyOracleSEO/1.0)"}, timeout=20
    ) as http:
        try:
            resp = http.get(f"{base}/robots.txt")
            if resp.status_code != 200:
                r.add("robots", CRITICAL, f"robots.txt → HTTP {resp.status_code}")
            elif "Sitemap:" not in resp.text:
                r.add("robots", WARN, "в robots.txt нет ссылки на sitemap")
            else:
                r.ok("robots", "robots.txt найден")
            sm = http.get(f"{base}/sitemap.xml")
            sitemap = sm.text if sm.status_code == 200 else None
            if sitemap is None:
                r.add("sitemap", CRITICAL, f"sitemap.xml → HTTP {sm.status_code}")
        except httpx.HTTPError as e:
            r.add("fetch", CRITICAL, f"сайт недоступен: {type(e).__name__}")
            return r
        in_map = re.findall(r"<loc>([^<]+)</loc>", sitemap or "")
        targets = in_map[:max_pages] or [f"{base}/"]
        urls: dict[str, Page] = {}
        for u in targets:
            try:
                resp = http.get(u, timeout=20)
                if resp.status_code != 200:
                    r.add("http-status", CRITICAL, f"HTTP {resp.status_code}")
                    continue
                rel = (
                    urlparse(u)
                    .path.replace(f"/{urlparse(base_url).path.strip('/')}", "", 1)
                    .lstrip("/")
                )
                if not rel:
                    rel = "index.html"
                urls[u.rstrip("/")] = Page(
                    rel
                    if rel.endswith("index.html") or rel.endswith(".html")
                    else f"{rel}index.html",
                    u,
                    resp.text,
                )
            except httpx.HTTPError as e:
                r.add("fetch", CRITICAL, f"{u}: {type(e).__name__}")
            time.sleep(0.2)
        pages = list(urls.values())
        _check_sitemap(r, pages, sitemap, cfg)
        for page in pages:
            check_page(r, page, cfg)
        _check_duplicates(r, pages)
        _check_engines(r, pages)
        _check_links_live(r, pages, http, base)
        try:
            fav = http.head(f"{base}/static/favicon.svg")
            if fav.status_code != 200:
                r.add("favicon", WARN, "favicon.svg недоступен")
        except httpx.HTTPError:
            r.add("favicon", WARN, "favicon не отвечает")
    return r


def run(
    cfg: Config, *, site_url: str | None, site_dir: str | None, report_path: Path | None
) -> Report:
    """Запуск аудита по любому из источников; отчёт в файл и stdout."""
    if site_dir:
        r = audit_dir(cfg, Path(site_dir))
        target = site_dir
    else:
        r = audit_live(cfg, site_url or cfg.site_url)
        target = site_url or cfg.site_url
    c = r.counts
    print(r.markdown(target))
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(r.markdown(target), encoding="utf-8")
        print(f"отчёт: {report_path}")
    logger.info(
        "итог: критично %d, предупреждений %d, инфо %d, пройдено %d",
        c[CRITICAL],
        c[WARN],
        c[INFO],
        r.ok_count,
    )
    return r


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--site", help="URL живого сайта (по умолчанию site_url из site/config.json)")
    src.add_argument("--dir", help="локальная сборка (например, _site)")
    parser.add_argument("--report", default=None, help="путь для Markdown-отчёта")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # логи httpx — шум для CLI
    r = run(
        load_config(),
        site_url=args.site,
        site_dir=args.dir,
        report_path=Path(args.report) if args.report else None,
    )
    return 1 if r.counts[CRITICAL] else 0


if __name__ == "__main__":
    raise SystemExit(main())
