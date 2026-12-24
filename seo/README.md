# seo/ — SEO-движок Destiny Oracle

Пакет расширяет сборку сайта (`scripts/build_site.py`) и живёт в духе проекта: **$0 COGS** —
LLM через `scripts/ai/llm.py` (OpenRouter / Gemini free-тарифы, нужен только для RU-страниц
карт), живые автоподсказки Google, DuckDuckGo и Яндекса вместо платных API, Search Console
вместо парсинга выдачи. Метрика/верификация Яндекса — как секреты CI. Без ключей движок не
падает — деградирует до шаблонов и офлайн-режима.

## Команды

```
python -m seo generate [--cards слаг …] [--langs ru,en] [--force] [--dry-run]
python -m seo enhance  [--site _site] [--today [ISO-дата]]   # без значения — сегодня
python -m seo keywords [--refresh] [--out seo/keywords] [--min-score 30]
python -m seo audit    (--site URL | --dir _site) [--report файл.md]
python -m seo rank     --gsc экспорт.csv [--prev прошлый.csv] [--keywords seo/keywords]  # или --gsc api|yandex [--days 28]
python -m seo report   [--site URL | --dir _site] [--gsc экспорт.csv] [--out файл.md]
python -m seo indexnow --write-key --site _site | --submit
```

## Модули

| Модуль         | Назначение |
|----------------|------------|
| `config.py`    | site/config.json + языки ru/en + карты из bot/content/card_notes.json (зеркало колоды из bot/tools/tarot_tools.py) + расклады из bot/services/spreads.py |
| `llm.py`       | обёртка над scripts/ai/llm.py (OpenAI-совместимый OpenRouter → Gemini fallback), None без ключей |
| `prompts.py`   | промпт RU-страницы карты: адаптация редакционной заметки; в промптах только контент репозитория |
| `generated.py` | кэш контента `site/generated/<тип>/<lang>/<слаг>.json` + строгая схема |
| `generate.py`  | страницы карт: EN — шаблон без LLM (сцены уже редакционные), RU — LLM-адаптация; без ключей RU пропускается |
| `render.py`    | каркас страниц, совместимый с build_site (те же CSS-классы) + hreflang/OG/JSON-LD; og:image у карт — картой колоды |
| `enhance.py`   | пост-обработка `_site`: JSON-LD, полный hreflang с x-default, sitemap с lastmod по git |
| `engines.py`   | Яндекс: верификация Вебмастера, счётчик Метрики (webvisor выкл), живые подсказки |
| `keywords.py`  | карта ключей: карта/расклад × интент × язык + живые автоподсказки (Google/DDG/Яндекс) + оценка приоритета 0–100 |
| `audit.py`     | 30+ проверок; exit 1 при критике — для CI (критика роняет деплой pages) |
| `rank.py`      | позиции: разбор экспорта Search Console (RU/EN-шапки) + покрытие картой ключей; `--gsc api` — Search Analytics API напрямую (seo/gsc.py), `--gsc yandex` — API Яндекс.Вебмастера (seo/ywm.py); SerpAPI (Google/Яндекс) опционально |
| `report.py`    | сводный Markdown: аудит + ключи + позиции + чек-лист |
| `indexnow.py`  | уведомление Яндекса и Bing об адресах сайта по протоколу IndexNow (`--write-key`, `--submit`) |

## Окружение

| Переменная           | Модули    | Смысл |
|----------------------|-----------|-------|
| `GEMINI_API_KEY`     | generate  | Google AI Studio: основной бесплатный LLM (RU-карты) |
| `OPENROUTER_API_KEY` | generate  | OpenRouter (OpenAI-совместимый): запасной LLM |
| `LLM_PROVIDER`       | generate  | auto (по умолчанию) \| gemini \| openrouter |
| `GEMINI_MODELS`, `OPENROUTER_MODELS` | generate | цепочка моделей через запятую |
| `SEO_LANGS`          | все       | принудительный набор языков, напр. `ru` |
| `SERPAPI_KEY`        | rank      | прямой чек позиций (без ключа — режим GSC) |
| `GSC_SA_JSON`        | rank      | JSON-ключ сервисного аккаунта Google — путь к файлу или сам JSON (секрет CI): режим `--gsc api` без ручной выгрузки CSV (или site/config.json → seo.gsc_sa_file, только путь) |
| `YANDEX_WEBMASTER_TOKEN` | rank  | OAuth-токен Яндекса с правом webmaster:hostinfo: режим `--gsc yandex` (только окружение — секрет) |
| `YANDEX_WEBMASTER_HOST`  | rank  | host_id сайта в Вебмастере (`https:example.com:443`), если автоподбор по site_url не подходит (или seo.yandex_webmaster_host) |
| `GSC_OPENSSL_BIN`    | rank      | путь к openssl для подписи JWT (Windows; по умолчанию openssl из PATH) |
| `YANDEX_VERIFICATION`| enhance   | содержимое meta-тега из Яндекс.Вебмастера (подтверждение владения) |
| `YANDEX_METRICA_ID`  | enhance   | номер счётчика Яндекс.Метрики (сниппет на все страницы, webvisor выкл) |
| `INDEXNOW_KEY`       | indexnow  | ключ протокола IndexNow (публичный; или site/config.json → seo.indexnow_key) |

Те же настройки без CI кладутся в `site/config.json` → раздел `"seo"`, плюс `head_metas` —
произвольные меты для любых других консолей.

Настройка `--gsc api` (rank, Google): в Google Cloud создать сервисный аккаунт и JSON-ключ
(`GSC_SA_JSON`: путь к файлу вне репозитория или сам JSON секретом CI), в Search Console добавить
e-mail аккаунта в пользователи ресурса с правом «Просмотр и анализ». Движок сам подпишет JWT
(RS256, openssl) и снимет снапшот `seo/reports/gsc-api-<дата>.csv` — формат ручного экспорта.
API не отдаёт анонимизированные (редкие) запросы: сумма показов меньше, чем в интерфейсе GSC.

Настройка `--gsc yandex` (rank, Яндекс): oauth.yandex.ru → приложение с правом
«Яндекс.Вебмастер: получение информации о сайте» → OAuth-токен (`YANDEX_WEBMASTER_TOKEN`, ~год).
Снапшот `seo/reports/ywm-api-<дата>.csv` (топ до 3000 запросов), отчёт `rank-yandex-<дата>.md`.
Для github.io Вебмастер считает статистику по хосту целиком (все проекты ale007xd.github.io) и
требует подтверждения на корне хоста — свой домен снимает оба ограничения.

В API-режиме без `--prev` динамика считается к прошлому снапшоту того же источника. Оба API
бесплатны — схема остаётся $0. `report --gsc api|yandex` работает так же, как rank.

Данные пользователей в SEO-конвейер не попадают: в промпты идут только тексты репозитория
(card_notes.json) — правило из `scripts/ai/llm.py`.

## Схема кэша `site/generated/<тип>/<lang>/<слаг>.json`

```
cards:   {"card", "lang", "generated_at", "scene", "upright", "reversed", "meta_title", "meta_description", "love"?, "career"?, "advice"?, "combinations"?, "faq"?}
spreads: {"spread", "lang", "generated_at", "intro", "body[]", "meta_title", "meta_description"}
guides:  {"guide", ...}
special: {"page", ...}          # сезонная страница arcana-2027
```

EN-карты собираются шаблоном из card_notes.json (без LLM), RU-карты — LLM-адаптацией
тех же заметок; расклады/гайды/сезонная — авторские. Файлы кэша коммитятся: сборка и деплой
(GitHub Pages) не тратят квоту LLM. Новые RU-карты — через `seo-generate.yml`: результат
приходит пулл-реквестом, публикуется только после ревью.

## Диплинки и атрибуция

Все кнопки сайта ведут в бота с меткой источника (`bot/services/attribution.py` уже
понимает их без правок бота): `src_seo_<lang>_home|card_<слаг>|spread_<слаг>|guide_<слаг>|arcana2027`
и `pick_1..3_seo_<lang>_<слаг>` (выбор карты дня). Источники видны в `/sources` и `/funnel`.

## Настройка после merge

1. Settings → Pages → Build and deployment → Source: **GitHub Actions**.
2. BotFather → Web App URL: `https://destinyoracle.top/app/` (лаунчер
   переехал с корня на /app/; файл `docs/index.html` в репозитории не трогается).
3. Секреты: `INDEXNOW_KEY`, `YANDEX_VERIFICATION`, `YANDEX_METRICA_ID` (Вебмастер/Метрика),
   `GEMINI_API_KEY`/`OPENROUTER_API_KEY` (seo-generate), `BOT_TOKEN`, `ADMIN_ID`,
   `CHANNEL_ID` (автопостинг); в `.env` бота добавить `CHANNEL_ID`.
4. Добавить бота админом канала `@destiny_oracle_channel` (право «публиковать сообщения»).
