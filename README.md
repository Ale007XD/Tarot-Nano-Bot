# 🔮 Tarot-Nano-Bot (Destiny Oracle)

Telegram-бот для таро-раскладов с детерминированным FSM-рантаймом (**`llm-nano-vm`**), криптографической верификацией раскладов (`ExecutionReceipt`), оплатой через **Telegram Stars (`XTR`)** и мультипровайдерной LLM-архитектурой на базе **`litellm`**.

---

## ✨ Ключевые возможности

### Таро-расклады, пакеты и монетизация
- **Карта дня (`/draw`)**:
  - Детерминированный выбор `SHA-256(user_id:date:salt) % 78` + кэш результата на день и язык (`card_of_day_cache`).
  - Честная paywall-кнопка: показывает оставшиеся бесплатные расклады или актуальную цену в Stars.
- **4 формата раскладов (`/spreads`, `/full_reading`)**:
  - ⚡ **Да / Нет** (`yes_no`, 1 карта, `29★` или с бесплатного баланса)
  - 🔮 **Прошлое • Настоящее • Будущее** (`past_present_future`, SKU `full_reading`, 3 карты, `69★` или с бесплатного баланса)
  - ⚖️ **Выбор А или Б** (`choice_ab`, 3 карты, `69★` или с бесплатного баланса)
  - ❤️ **Глубокий разбор любви** (`love_deep`, 5 карт, `119★`, только за Stars)
  - Выбор темы в 1 тап (`❤️ Любовь`, `💼 Карьера`, `⚖️ Выбор`, `🔮 Общий`) или персональный вопрос (FSM + санитизация от prompt-инъекций).
- **Пакеты раскладов (`/packs`) и промокоды (`/promo`)**:
  - Пакеты кредитов **3 расклада (`pack_3`, `169★`)** и **10 раскладов (`pack_10`, `490★`)**: баланс не сгорает и подходит для `yes_no`, `past_present_future` и `choice_ab`.
  - Активация партнёрских и рекламных промокодов `/promo <КОД>` (1 активация на пользователя, защита от повторного использования и перерасхода).
- **Доп. карта-уточнение (`followup`, `25★`)**:
  - После любого полного расклада можно докупить 1 уточняющую карту из оставшейся колоды с опциональным вопросом и разбором в контексте исходного расклада.
- **Оценка качества раскладов (👍 / 👎)**:
  - Inline-кнопки оценки под «Картой дня», обычными и уточняющими раскладами (`reading_feedback`), мгновенное обновление отметки и отчёт CSAT в `/feedback` и `/stats`.
- **Telegram Stars (`XTR`) комплаенс и надёжность**:
  - Полный леджер платежей `payments` с проверкой `user_id` / `amount` / `currency` и идемпотентностью по `telegram_payment_charge_id`.
  - Автоматическая компенсация `+1` расклада при сбое LLM после оплаты, команда поддержки `/paysupport` и возврат Stars через `/refund <user_id> <charge_id>`.

### Удержание, UX и виральный рост
- **Парный расклад «Зеркало связи» (`/pair` + `pair_<token>` + `pair_deep` `99★`)**:
  - Первый участник выбирает режим (`Любовь`, `Дружба`, `Работа`) и вытягивает 2 карты, получая ссылку-приглашение `?start=pair_<token>`. Второй участник по ссылке вытягивает свои 2 непересекающиеся карты — оба игрока получают бесплатный общий синтез (и могут разблокировать глубокий анализ за `99★` для обоих).
- **Подарочные карты и сертификаты («Карта другу», `/gift` + `gift_<token>` + `gift_spread` `69★`)**:
  - Выбор повода (`Поддержка`, `Перед важным шагом`, `Новый год`, `Просто порадовать`) и имени друга: бесплатная персональная открытка с картой или платный подарочный сертификат (`69★`), начисляющий получателю `+1` бесплатный полный расклад при однократном открытии ссылки.
- **Value-First 3-Card Teaser (`VALUE_FIRST_TEASER_ENABLED`)**:
  - При `free_spreads == 0` интерактивный платный расклад сначала бесплатно показывает вытянутые карты и тизер 1-й карты (zero LLM cost) с кнопкой «Пригласить друга (+1 расклад)» прямо перед инвойсом Telegram Stars.
- **7-дневный «Таро-итог недели» (`/weekly`)**:
  - При наличии 3–7 дневных карт вычисляет ведущий архетип недели, кэширует синтез в `weekly_wrapped_cache` и генерирует брендированный вертикальный постер `1080×1920` RGB PNG для сторис.
- **Вечерняя сверка дня (21:00) и умный возврат 48ч**:
  - Планировщик `reminder_loop` рассылает подписанным пользователям, вытянувшим карту сегодня, 1-tap чек-ин («В точку» / «Частично» / «Мимо») с сохранением в `card_checkins`, а также мягкий триггер возврата через `48ч–168ч` неактивности (cooldown 14 дней).
- **Двусторонняя рефералка (`/invite`) и Day-3 уточняющая карта (`free_followups`)**:
  - После первой «Карты дня» приглашённого друга бонус получают **оба**: `+1` бесплатный расклад пригласившему и `+1` бесплатная уточняющая карта другу. На 3-й день серии подряд также начисляется `+1` бесплатный clarifier.
- **Сезонный сценарий «Мой Аркан 2027» (`/arcana2027`) и прогноз по 4 сферам (`199★`)**:
  - По дню и месяцу рождения (`ДД.ММ`, год не хранится) детерминированно определяется Старший Аркан на 2027 год с персональным тизером, постером `1080×1920` PNG и платным прогнозом по 4 сферам (Любовь, Карьера, Рост, Главный поворот).
- **Интерактивы для каналов `pick_1..3` (`/link pick <метка>`)**:
  - Генерация 3 диплинков (`?start=pick_1_<метка>` .. `pick_3_<метка>`) для постов «Выбери карту 1, 2 или 3» с мгновенным ответом и конверсионной CTA-кнопкой.
- **Инлайн-режим (`@<бот>` в любом чате)**:
  - Пользователь пишет `@<bot_username>` в группе или личке → всплывающие карточки судьбы («Карта 1/2/3», «Аркан 2027») с сообщением-диплинком в чат; карта открывается в личке бота по готовому `pick_<слот>_inline`-механизму (в группах — метка `pick_inline_group`, в `/sources` видно отдельно).
  - Инлайн не вызывает LLM (ответ < 1 с по требованию Telegram), кэш статей построен один раз; выбранная карточка логируется как `inline_card_chosen` в аналитику, кнопка «Открыть бота» атрибутируется как `src_inline`.
  - Троттлинг отдельным пулом (`INLINE_RATE_LIMIT_MAX` / `INLINE_RATE_LIMIT_WINDOW_SECONDS`): инлайн публичный — звать бота может любой чат. Включается в BotFather: Bot Settings → Inline Mode → Turn on.
- **Переключатель языка (`/lang`)**:
  - Ручной выбор `RU` / `EN` сохраняется в `users.language` + `users.language_manual`, имеет приоритет над языком клиента Telegram (`from_user.language_code`), синхронизирует язык напоминаний и кэшируется при старте бота.
- **Карточка для сторис 9:16 (`1080×1920` PNG) + Код дня**:
  - Кнопка `📸 Карточка для сторис` под «Картой дня» генерирует брендированную вертикальную картинку (Pillow + `fonts-dejavu-core`) с артом карты (включая поворот на 180° для `(Reversed)`), фразой дня, штампом `Код дня` (`SHA-256`), водяным знаком бота и реферальной кнопкой шэринга.
- **Публичная проверка расклада (`view_<hash8>`) и Клуб амбассадоров**:
  - Кнопка «Показать подруге код этого расклада» открывает `?start=view_<hash8>` с приватной картой-подтверждением честности колоды (без вопроса и текста трактовки); в `/invite` добавлена памятка по Telegram Affiliate Program.
- **Ежедневные opt-in напоминания (`/reminder`) и streak-механика**:
  - Подписка строго по желанию пользователя через `/reminder` или кнопку под «Картой дня».
  - Выбор времени (пресеты или `/reminder ЧЧ:ММ`) и часового пояса (`UTC`, `UTC+3` и др.).
  - Умный планировщик: не дублирует отправку в течение дня, пропускает уведомление, если карта уже вытянута сегодня, и автоматически отключает напоминание при блокировке бота.
  - За каждые `STREAK_REWARD_DAYS` (по умолчанию `7`) дней подряд начисляется `+1` бесплатный расклад.

### LLM, аналитика и детерминизм
- **Мультипровайдерный LLM-клиент (`LiteLLM`)**: **OpenRouter**, **Groq**, **OpenAI**, **Google Gemini** с приоритетным фоллбэком, обработкой `429 Rate Limit`, автопроверкой здоровья (`healthy` / `degraded` / `down`) и горячим управлением из Telegram (`/llm`, `/setkey`, `/setmodel`, `/setpriority`).
- **Пер-тировый роутинг моделей по SKU (`LLM_MODEL_LITE` / `LLM_MODEL_PREMIUM`)**: дешёвая модель для бесплатных и лёгких SKU («Карта дня», «Да/Нет», уточнение, weekly, pair/gift-тизеры) и сильная модель для платных глубоких раскладов (`full_reading`, `choice_ab`, `love_deep`, `pair_deep`, прогноз 2027). Оба тира опциональны: пустые значения — всё идёт через `LLM_MODEL` и рантайм `/setmodel` (легаси-поведение); пин-модель с чужим префиксом провайдера автоматически откатывается на его `active_model`, так что фоллбэк между провайдерами сохраняется.
- **Атрибуция трафика и продуктовая воронка**: разбор диплинков и Mini App (`docs/index.html`) — `/start ref_<id>`, `/start src_<tag>`, `/start utm_<tag>`, `/start _tgr_...`, `/start miniapp`, `/start pick_<1..3>_<tag>`, `/start view_<hash>`, `/start pair_<token>`, `/start gift_<token>`, first-touch сохранение очищенного payload в `users.ref_source` и нормализация канала в `users.source` (`tg_affiliate`, `miniapp`, `share_view`, `pair`, `gift`), когорты `D1`/`D7` retention и отчёты `/sources`, `/funnel`, `/link`, `/stats`.
- **Динамические цены**: базовые цены задаются в `.env`, а меняются мгновенно без рестарта через SQLite (`/price`, `/setprice`).
- **Прозрачная верификация колоды**: `/my_traces`, `/verify <hash>`, `/trace <hash>`, `/fairness`.
- **Production Hardening**: per-user lock и sliding-window rate-limit на LLM-хендлеры (защита от даблкликов и двойного списания), консистентный WAL-снапшот БД (`/getdb` через `sqlite3.Connection.backup()`), ротируемый лог-файл `bot.log` (`RotatingFileHandler` + `/getlogs`) и фоновая сегментированная рассылка `/broadcast` (`all` / `ru` / `en` / `unpaid` / `reminders`) с подтверждением и обработкой `429 RetryAfter`.

---

## 🏗 Структура проекта

```text
Tarot-Nano-Bot/
├── bot/
│   ├── config.py                    # Загрузка .env и дефолтных параметров
│   ├── database.py                  # SQLite (WAL): users, readings, payments, promos, followups, pair/gift, checkins, weekly, analytics
│   ├── i18n.py                      # Локализация интерфейса (RU / EN)
│   ├── keyboards.py                 # Пользовательские и админские Inline-клавиатуры
│   ├── main.py                      # Точка входа aiogram + slash-меню + reminder_loop
│   ├── vm_runner.py                 # Фабрика ExecutionVM и запуск FSM-программ
│   ├── handlers/
│   │   ├── admin.py                 # Админка, аналитика, цены, промокоды, CSAT (/feedback), возвраты, LLM-пульт
│   │   ├── tarot.py                 # Карта дня, 4 формата раскладов, темы, вопросы и Value-First тизер
│   │   ├── social.py                # Парные расклады (/pair), подарочные карты (/gift) и Таро-итог недели (/weekly)
│   │   ├── seasonal.py              # Сезонный «Мой Аркан 2027» (/arcana2027) + постер + инвойс прогноза 2027
│   │   ├── followup.py              # Доп. карта-уточнение (бесплатные free_followups + Stars-инвойс)
│   │   ├── feedback.py              # Inline-оценки качества раскладов (👍 / 👎)
│   │   ├── shop.py                  # Магазин пакетов раскладов (/packs) и промокоды (/promo)
│   │   ├── reminder.py              # Opt-in напоминания (/reminder), вечерняя сверка дня (checkin) и streak-панель
│   │   ├── lang.py                  # Переключатель языка интерфейса (/lang RU / EN)
│   │   ├── payment.py               # Оплата Telegram Stars (XTR), бандлы, уточнения, 2027, pair_deep, gift_spread и /paysupport
│   │   ├── history.py               # История раскладов (/history)
│   │   ├── showcase.py              # Верификация FSM-трейсов и честность (/fairness, /verify, /trace)
│   │   ├── referral.py              # Реферальная ссылка, партнёрка и статистика (/invite)
│   │   ├── share.py                 # Генерация PNG-карточки для сторис (story:cotd) и legacy share callback
│   │   └── start.py                 # Приветствие, атрибуция /start, pick_1..3, view_<hash>, pair_<token>, gift_<token>
│   ├── programs/                    # Декларативные FSM-программы nano-vm (card_of_the_day, full_reading, spread_reading)
│   ├── services/
│   │   ├── llm_client.py            # MultiProviderLLMClient + MultiProviderLLMAdapter (LiteLLM)
│   │   ├── llm_service.py           # Сервисная обёртка генерации расклада
│   │   ├── model_tiers.py           # Пер-SKU LLM-роутинг: тиры lite/premium с фоллбэком на LLM_MODEL
│   │   ├── spreads.py               # Каталог форматов раскладов и промпт-правила позиций
│   │   ├── social_viral.py          # Логика парного расклада «Зеркало связи» и подарочных карт/сертификатов
│   │   ├── weekly_wrapped.py        # Архетип недели и синтез 7-Day Weekly Tarot Wrapped
│   │   ├── teaser.py                # Детерминированное zero-LLM превью 3-карточного расклада до оплаты
│   │   ├── seasonal_viral.py        # Аркан 2027 по ДД.ММ, прогноз на 4 сферы и канал-интерактив 1-2-3
│   │   ├── followup.py              # Доп. карта из оставшейся колоды и контекстный промпт
│   │   ├── bundles.py               # Каталог пакетов кредитов (pack_3, pack_10) и расчёт выгоды
│   │   ├── promos.py                # Нормализация и валидация промокодов
│   │   ├── pricing.py               # Живые цены Stars (.env + SQLite bot_settings)
│   │   ├── payment_service.py       # Инвойсы Telegram Stars (расклады, пакеты, уточнения, 2027, pair_deep, gift_spread)
│   │   ├── attribution.py           # Парсер /start payload и генератор ref/src/pick/view/pair/gift-ссылок
│   │   ├── retention.py             # Чистая математика streak-серий, таймзон, вечернего чек-ина и 48ч возврата
│   │   ├── reminder_scheduler.py    # Фоновый планировщик утренних напоминаний, вечернего чек-ина и 48ч триггера
│   │   ├── story_card.py            # Рендер 9:16 PNG-карточек (Карта дня, Аркан 2027 и Weekly Tarot Wrapped)
│   │   ├── rate_limit.py            # Per-user in-flight lock и sliding-window rate-limit
│   │   ├── ops.py                   # WAL-снапшоты SQLite (/getdb) и RotatingFileHandler (bot.log)
│   │   ├── broadcast.py             # Фоновые сегментированные рассылки с backoff 429 и отменой
│   │   ├── tarot_prompts.py         # Темы раскладов и санитизация вопросов пользователя
│   │   └── tarot_engine.py          # Загрузка карт из локальных ассетов
│   ├── tools/                       # Детерминированные инструменты колоды, баланса и сохранения
│   └── observatory/                 # Аналитика конверсии и состояний рантайма
├── assets/cards/                    # Изображения 78 карт Райдера–Уэйта
├── docs/index.html                  # Заглушка Mini App (проброс startapp / _tgr_... в /start)
├── tests/                           # Unit- и интеграционные тесты (pytest + моки LLM)
├── .github/workflows/               # CI (ruff + mypy --strict + pytest) и деплой
├── Dockerfile                       # Контейнерный образ
├── docker-compose.yml               # Docker Compose (том ./data:/app/data + healthcheck)
├── healthcheck.py                   # Read-only проверка доступности SQLite для Docker
└── .env.example                     # Шаблон переменных окружения
```

---

## ⚙️ Переменные окружения (`.env`)

Скопируйте шаблон `cp .env.example .env`:

| Переменная | Назначение | По умолчанию |
| --- | --- | --- |
| `TELEGRAM_TOKEN` | Токен бота от `@BotFather` | — (обязательно) |
| `ADMIN_ID` | Числовой Telegram ID администратора (`@userinfobot`) | `0` |
| `SUPPORT_CONTACT` | Контакт поддержки в `/paysupport` (например `@support`) | пусто |
| `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `CEREBRAS_API_KEY`, `ZAI_API_KEY` | Ключи LLM-провайдеров (можно загрузить позже через `/llm` или `/setkey`) | пусто |
| `LLM_MODEL` | Стартовая модель для seed-конфигурации | `openrouter/google/gemini-2.5-flash-lite` |
| `LLM_MODEL_LITE`, `LLM_MODEL_PREMIUM` | Опциональные пины моделей по тирам SKU: LITE — бесплатные/дешёвые форматы (карта дня, да/нет, уточнение, weekly, pair/gift-тизеры), PREMIUM — платные глубокие расклады (full, choice, love, pair_deep, 2027). Пусто — использовать `LLM_MODEL` и рантайм `/setmodel` | пусто |
| `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`, `LLM_TIMEOUT` | Параметры генерации LLM | `0.7` / `1024` / `45.0` |
| `LLM_HEALTH_INTERVAL`, `LLM_HEALTH_PROBE`, `LLM_HEALTH_FAIL_THRESHOLD`, `LLM_HEALTH_ALERT_COOLDOWN` | Мониторинг LLM: интервал (сек, `0` — выкл.), реальный 1-токенный проб активной модели, число неудач до алерта админу, пауза между алертами (сек) | `600` / `true` / `2` / `3600` |
| `MIGRATION_ENABLED`, `MIGRATION_NEW_BOT`, `MIGRATION_LINK_TAG`, `MIGRATION_NOTICE_COOLDOWN_HOURS` | Уведомление о переезде на нового бота: включить режим заглушки (каждое сообщение пользователя получает уведомление с кнопкой-диплинком), имя нового бота, тег атрибуции диплинка (`t.me/<new_bot>?start=src_<tag>` виден в `/sources` нового бота), окно повторного уведомления одного пользователя (часы) | `false` / `@destiny_oracle_bot` / `migration` / `12` |
| `DB_PATH` | Путь к SQLite БД (в Docker — внутри примонтированной папки `/app/data`) | `/app/data/tarot.db` (если есть `/app/data`) или `data/tarot.db` |
| `TAROT_SALT` | Криптографическая соль детерминированной «Карты дня» | `TAROT_GOVERNANCE_SALT_2026` |
| `READING_PRICE_STARS` | Цена расклада «Прошлое • Настоящее • Будущее» (`full_reading`) | `69` |
| `YES_NO_PRICE_STARS` | Цена расклада «Да / Нет» (`yes_no`) | `29` |
| `CHOICE_PRICE_STARS` | Цена расклада «Выбор А или Б» (`choice_ab`) | `69` |
| `LOVE_DEEP_PRICE_STARS` | Цена расклада «Глубокий разбор любви» (`love_deep`) | `119` |
| `PACK_3_PRICE_STARS` | Цена пакета на 3 расклада (`pack_3`) | `169` |
| `PACK_10_PRICE_STARS` | Цена пакета на 10 раскладов (`pack_10`) | `490` |
| `FOLLOWUP_PRICE_STARS` | Цена доп. карты-уточнения (`followup`) | `25` |
| `YEAR_2027_PRICE_STARS` | Цена прогноза на 4 сферы «Мой Аркан 2027» (`year_2027`) | `199` |
| `PAIR_DEEP_PRICE_STARS` | Цена глубокого парного разбора «Зеркало связи» (`pair_deep`) | `99` |
| `GIFT_SPREAD_PRICE_STARS` | Цена подарочного сертификата на +1 расклад (`gift_spread`) | `69` |
| `REMINDER_ENABLED` | Включить фоновый планировщик ежедневных напоминаний | `true` |
| `REMINDER_POLL_SECONDS` | Интервал опроса расписания напоминаний (сек, минимум `10`) | `60` |
| `STREAK_REWARD_DAYS` | Через сколько дней серии подряд выдаётся `+1` бесплатный расклад | `7` |
| `EVENING_CHECKIN_HOUR` | Локальный час вечерней сверки дня (0–23) | `21` |
| `REENGAGE_AFTER_HOURS` | Порог неактивности для мягкого триггера возврата (часов) | `48` |
| `VALUE_FIRST_TEASER_ENABLED` | Показывать бесплатный zero-LLM тизер расклада до инвойса (`1` / `0`) | `true` |
| `LLM_RATE_LIMIT_MAX` | Макс. число некэшированных LLM-запросов на юзера в окне | `5` |
| `LLM_RATE_LIMIT_WINDOW_SECONDS` | Длительность скользящего окна rate-limit (сек) | `60` |
| `INLINE_RATE_LIMIT_MAX` | Макс. число инлайн-запросов на юзера в окне (публичный `@<бот>` в любом чате) | `20` |
| `INLINE_RATE_LIMIT_WINDOW_SECONDS` | Длительность скользящего окна инлайн-троттлинга (сек) | `60` |
| `LOG_FILE` | Путь к ротируемому лог-файлу (`RotatingFileHandler`) | `bot.log` |
| `LOG_MAX_BYTES` | Максимальный размер `bot.log` до ротации (байт) | `5242880` |
| `LOG_BACKUP_COUNT` | Количество хранимых ротированных лог-файлов | `3` |
| `LOG_LEVEL` | Уровень логирования (`INFO`, `DEBUG`, `WARNING`) | `INFO` |

---

## 🚀 Быстрый старт и развёртывание

### 1. Локальный запуск (Python 3.12+)

```bash
git clone <repo_url> Tarot-Nano-Bot
cd Tarot-Nano-Bot

python3 -m venv .venv
source .venv/bin/activate

pip install -U pip
pip install -r requirements.txt
cp .env.example .env
# Заполните TELEGRAM_TOKEN и ADMIN_ID в .env
python -m bot.main
```

### 2. Деплой в Docker / Docker Compose (рекомендуется)

> **Важно для SQLite WAL:** монтируйте именно **папку** (`./data:/app/data` при `DB_PATH=/app/data/tarot.db`), чтобы не потерять файлы `tarot.db-wal` и `tarot.db-shm` с ключами провайдеров, настройками цен и промокодами.

```bash
mkdir -p data
cp .env.example .env
docker compose up -d --build
```

### 3. Production-деплой через `systemd` (Linux VPS)

```ini
[Unit]
Description=Tarot Nano VM Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/Tarot-Nano-Bot
EnvironmentFile=/opt/Tarot-Nano-Bot/.env
ExecStart=/opt/Tarot-Nano-Bot/.venv/bin/python -m bot.main
Restart=always
RestartSec=5
StandardOutput=append:/opt/Tarot-Nano-Bot/bot.log
StandardError=append:/opt/Tarot-Nano-Bot/bot.log

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tarot-bot
sudo systemctl status tarot-bot
```

---

## 📱 Команды бота

### Для пользователей
- `/start` — главное меню, онбординг, интерактивные карты `pick_1..3`, публичные чеки `view_<hash>`, а также открытие парных (`pair_<token>`) и подарочных (`gift_<token>`) ссылок
- `/draw` — 🃏 Карта дня
- `/arcana2027 [ДД.ММ]` — ✨ Персональный «Аркан 2027 года» (постер + прогноз по 4 сферам)
- `/full_reading [вопрос]` — 🔮 Полный расклад из 3 карт (тема или вопрос + Value-First превью)
- `/spreads` — 🃏 Каталог всех форматов раскладов (Да/Нет, Выбор А/Б, Любовь 5 карт, Аркан 2027, Парный, Подарок)
- `/pair` — 💞 Парный расклад «Зеркало связи» (2 игрока по ссылке + общий синтез и опция глубокого разбора 99★)
- `/gift` — 🎁 Вытянуть карту поддержки другу (бесплатная открытка или подарочный сертификат 69★ на +1 полный расклад)
- `/weekly` — 🌀 «Таро-итог недели» (ведущий архетип и постер 9:16 по последним 3–7 картам дня)
- `/packs` — 📦 Пакеты раскладов за Stars (`3` и `10` шт. со скидкой)
- `/promo <КОД>` — 🎟 Активация промокода на бесплатные расклады
- `/reminder [ЧЧ:ММ|on|off]` — 🔔 Настройка ежедневных напоминаний, вечерней сверки дня (21:00) и streak-серии
- `/lang [ru|en]` — 🌐 Переключение языка интерфейса (RU / EN) с приоритетом над языком Telegram
- `/history` — 📜 История раскладов
- `/invite` — 🎁 Двусторонняя реферальная ссылка (+1 расклад вам и +1 уточняющая карта другу), Клуб амбассадоров и статистика
- `/fairness` — 🔐 Объяснение детерминированной колоды
- `/paysupport` — ⭐ Поддержка по платежам Telegram Stars

Дополнительные команды верификации трейсов (скрыты из пользовательского slash-меню): `/my_traces`, `/verify <hash>`, `/trace <hash>`.

### Для администратора (`ADMIN_ID`)
- `/admin` — панель управления и список всех админ-команд
- `/llm` (`/providers`), `/setkey`, `/setmodel`, `/setpriority` — горячее управление 4 LLM-провайдерами и ключами (сообщения с ключами автоудаляются)
- `/price` — просмотр текущих цен всех SKU (`.env` vs SQLite override)
- `/setprice <число>` или `/setprice <sku> <число|reset>` — мгновенная смена цены для `full_reading`, `yes_no`, `choice_ab`, `love_deep`, `pack_3`, `pack_10`, `followup`, `year_2027`, `pair_deep`, `gift_spread`
- `/newpromo <КОД> <расклады> <лимит> [дней]` — создание промокода
- `/promos` — список промокодов и счётчиков активаций
- `/delpromo <КОД>` — отключение промокода
- `/feedback [дни]` — отчёт по оценкам качества раскладов (👍 / 👎, CSAT по форматам, последние `👎`)
- `/stats` — выручка, конверсия, оценки качества, активные напоминания/серии и график продаж
- `/sources [дни]`, `/funnel [дни|all]`, `/link <метка>`, `/link pick <метка>` — атрибуция по каналам, ссылки интерактива 1-2-3 для каналов и когорты D1/D7
- `/broadcast [all|ru|en|unpaid|reminders] <текст>`, `/broadcast status`, `/broadcast cancel` — фоновая сегментированная рассылка с подтверждением и обработкой `429`
- `/announce_migration`, `/announce_migration status`, `/announce_migration cancel` — рассылка уведомления о переезде на нового бота (`MIGRATION_NEW_BOT`): текст локализуется по `users.language` (RU / EN, остальным — двуязычный), к сообщению крепится кнопка-диплинк с тегом атрибуции `src_<MIGRATION_LINK_TAG>`; при `MIGRATION_ENABLED=true` старый бот дополнительно отвечает уведомлением на любое сообщение пользователя (раз в `MIGRATION_NOTICE_COOLDOWN_HOURS` часов, админ-команды работают как обычно)
- `/users`, `/traces`, `/payments`, `/refund <user_id> <charge_id>`, `/give <user_id> <кол-во>`, `/getdb` (WAL-снапшот), `/getlogs` (последние 500 строк `bot.log`)

---

## 🧪 Тестирование и проверки качества

Все LLM-вызовы и проверки здоровья в тестах полностью замоканы (внешние API-ключи не требуются):

```bash
ruff check .
ruff format --check .
mypy --ignore-missing-imports --strict bot/
PYTHONPATH=. pytest -v
```
