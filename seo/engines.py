"""Яндекс (вне Google). Часть движка для «на месте».

Что здесь (всё $0: без платных подписок, ключи — из кабинетов вебмастеров):

  • Верификация владения: <meta name="yandex-verification"> (Яндекс.Вебмастер) — enhance
    вставляет на все страницы, включая корневой редирект (Вебмастер проверяет введённый URL).
  • Произвольные меты через site/config.json → seo.head_metas: [{name, content}, …] —
    для любых других консолей, где своё имя тега.
  • Счётчик Яндекс.Метрики: официальный асинхронный сниппет, webvisor выключен по умолчанию
    (приватность пользователей — политика проекта), только счётчик посещений и карты кликов.
  • Живые подсказки Яндекса (ru-семантика): suggest-ff.cgi — открытый endpoint, без ключа.

Источник настроек — site/config.json → раздел "seo" + переменные окружения (секреты CI):

    "seo": {
      "yandex_verification": "…",  "yandex_metrica_id": "12345678",
      "head_metas": [{"name": "…", "content": "…"}]
    }
"""

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from seo.config import ROOT, Config
from seo.render import esc

logger = logging.getLogger(__name__)


# Формат подсказок: ["запрос", ["подсказка", …], …] — единый парсер
def parse_suggest(data: Any) -> list[str]:
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [s for s in data[1] if isinstance(s, str)][:10]
    return []


def suggest_yandex(http: httpx.Client, query: str) -> list[str]:
    """Живые подсказки Яндекса (ru-семантика): suggest-ff.cgi — открытый endpoint, без ключа."""
    try:
        r = http.get(
            "https://suggest.yandex.net/suggest-ff.cgi",
            params={"part": query, "uil": "ru"},
            timeout=10,
        )
        r.raise_for_status()
        return parse_suggest(json.loads(r.text))
    except (httpx.HTTPError, ValueError, IndexError):
        return []


@dataclass(frozen=True)
class EngineMeta:
    """Настройки Яндекса: из site/config.json (seo.*) поверх переменных окружения."""

    yandex_verification: str = ""
    yandex_metrica_id: str = ""
    head_metas: tuple[dict[str, str], ...] = field(default_factory=tuple)

    @property
    def configured(self) -> bool:
        return bool(self.yandex_verification or self.yandex_metrica_id or self.head_metas)


def load(cfg: Config) -> EngineMeta:
    """site/config.json → seo.* + секреты окружения (окружение сильнее — CI-секреты поверх)."""
    section: dict[str, Any] = {}
    try:
        section = json.loads((ROOT / "site" / "config.json").read_text(encoding="utf-8")).get(
            "seo", {}
        )
    except (ValueError, OSError):
        section = {}

    def pick(key: str, env: str) -> str:
        return os.environ.get(env, str(section.get(key, "") or "")).strip()

    extra = tuple(
        {"name": str(m.get("name", "")).strip(), "content": str(m.get("content", "")).strip()}
        for m in section.get("head_metas", [])
        if isinstance(m, dict) and str(m.get("name", "")).strip()
    )
    return EngineMeta(
        yandex_verification=pick("yandex_verification", "YANDEX_VERIFICATION"),
        yandex_metrica_id=pick("yandex_metrica_id", "YANDEX_METRICA_ID"),
        head_metas=extra,
    )


def head_tags(meta: EngineMeta) -> list[tuple[str, str]]:
    """(маркер идемпотентности, html-тег) для <head>. Маркер — имя мета-тега."""
    rows: list[tuple[str, str]] = []
    if meta.yandex_verification:
        rows.append(
            (
                "yandex-verification",
                f'<meta name="yandex-verification" content="{esc(meta.yandex_verification)}">',
            )
        )
    for m in meta.head_metas:
        rows.append((m["name"], f'<meta name="{esc(m["name"])}" content="{esc(m["content"])}">'))
    return rows


# Официальный сниппет Метрики: плоская строка с плейсхолдером __ID__ — без f-строки,
# иначе фигурные скобки JS приходится экранировать по одной (уже ловили этот баг).
_METRICA_JS = (
    "<script>(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};"
    "m[i].l=1*new Date();for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}"
    "k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)})"
    '(window,document,"script","https://mc.yandex.ru/metrika/tag.js","ym");'
    'ym(__ID__,"init",{clickmap:true,trackLinks:true,accurateTrackBounce:true,webvisor:false});</script>'
    '<noscript><div><img src="https://mc.yandex.ru/watch/__ID__" style="position:absolute; left:-9999px;" alt=""></div></noscript>'
)


def metrica_block(meta: EngineMeta) -> str:
    """Сниппет Метрики + noscript-пиксель. webvisor выключен: проект собирает минимум
    данных о пользователях — счётчик не должен собирать больше сайта."""
    if not meta.yandex_metrica_id:
        return ""
    return _METRICA_JS.replace("__ID__", esc(meta.yandex_metrica_id))
