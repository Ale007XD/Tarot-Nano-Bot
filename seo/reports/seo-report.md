# SEO-отчёт Destiny Oracle — 2026-12-20
Цель: `_site` · Языки: ru, en · Карт с заметками: 78

## 1. Аудит
критично: **0** · предупреждений: **0** · инфо: 18 · пройдено: 115 проверок

### Инфо
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/arcana-2027/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/guides/how-to-ask/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/guides/three-card/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/guides/upright-vs-reversed/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/spreads/choice-a-b/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/spreads/love-deep/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/spreads/past-present-future/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`en/spreads/yes-no/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/arcana-2027/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/guides/how-to-ask/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/guides/three-card/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/guides/upright-vs-reversed/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/spreads/choice-a-b/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/spreads/love-deep/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/spreads/past-present-future/index.html`)
- json-ld: нет FAQPage (есть FAQ в контенте?) (`ru/spreads/yes-no/index.html`)
- yandex: нет meta yandex-verification — добавить сайт в Яндекс.Вебмастер, задать секрет YANDEX_VERIFICATION (seo/README.md)
- yandex-metrica: нет счётчика Яндекс.Метрики (секрет YANDEX_METRICA_ID)

## 2. Карта ключей (топ-20 по приоритету)

| Ключ | Яз. | Оценка | Страница-цель |
|---|---|---:|---|
| The Hanged Man tarot card meaning | en | 66 | en/cards/the-hanged-man/ |
| The High Priestess tarot card meaning | en | 66 | en/cards/the-high-priestess/ |
| Wheel of Fortune tarot card meaning | en | 66 | en/cards/wheel-of-fortune/ |
| The Hierophant tarot card meaning | en | 65 | en/cards/the-hierophant/ |
| The Magician tarot card meaning | en | 65 | en/cards/the-magician/ |
| значение карты Верховная Жрица таро | ru | 65 | ru/cards/the-high-priestess/ |
| значение карты Колесо Фортуны таро | ru | 65 | ru/cards/wheel-of-fortune/ |
| значение карты Императрица таро | ru | 64 | ru/cards/the-empress/ |
| значение карты Справедливость таро | ru | 64 | ru/cards/justice/ |
| значение карты Умеренность таро | ru | 64 | ru/cards/temperance/ |
| The Chariot tarot card meaning | en | 63 | en/cards/the-chariot/ |
| The Devil tarot card meaning | en | 63 | en/cards/the-devil/ |
| The Emperor tarot card meaning | en | 63 | en/cards/the-emperor/ |
| The Empress tarot card meaning | en | 63 | en/cards/the-empress/ |
| The Fool tarot card meaning | en | 63 | en/cards/the-fool/ |
| The Hermit tarot card meaning | en | 63 | en/cards/the-hermit/ |
| The Lovers tarot card meaning | en | 63 | en/cards/the-lovers/ |
| The Moon tarot card meaning | en | 63 | en/cards/the-moon/ |
| The Star tarot card meaning | en | 63 | en/cards/the-star/ |
| The Sun tarot card meaning | en | 63 | en/cards/the-sun/ |

Всего в карте: 422 ключей (`seo/keywords/`). Обновление: `python -m seo keywords --refresh`.

## 3. Позиции

Экспорт Search Console не подан (`--gsc файл.csv`). Пока сайта нет в GSC —
добавьте сайт в [search.google.com/search-console](https://search.google.com/search-console),
подтвердите права (GitHub Pages подтверждается HTML-файлом) и отправьте sitemap.xml.

---

## Чек-лист ручных шагов (каждую неделю, 30 минут)

1. **Google Search Console**: добавить сайт `site_url`, отправить sitemap.xml, смотреть
   «Страницы → не проиндексировано» после первого краулинга.
2. **Bing Webmaster Tools**: импорт из GSC (кнопка) — заметная часть англоязычного
   и часть русскоязычного трафика идёт из Bing.
3. **Экспорт GSC** (`Performance → Top queries`, 3 месяца) в `seo/reports/` и
   `python -m seo rank --gsc <файл>` — карта ключей наполнится позициями.
4. **RU-страницы карт**: следующая партия младших арканов — `python -m seo generate
   --langs ru --cards <слаги…>` локально с ключом, PR с `site/generated/cards/ru/`,
   после ревью merge сам запускает деплой.
5. **Яндекс.Вебмастер + Метрика** (ru-трафик живёт в Яндексе): добавить сайт → способ
   подтверждения «мета-тег» → значение в секрет YANDEX_VERIFICATION; создать счётчик →
   YANDEX_METRICA_ID; sitemap.xml отправить и там. enhance вставит теги при следующем деплое.
6. **Социальные сигналы**: посты автопостинга идут в канал из одобренных страниц
   (workflow autopost); RSS/агрегаторы не подключаем — источник один и он наш.
