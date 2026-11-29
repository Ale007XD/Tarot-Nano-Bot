# 🔮 Tarot-Nano-Bot (Destiny Oracle)

Telegram-бот для таро-раскладов с детерминированным FSM-рантаймом (**`llm-nano-vm`**), криптографической верификацией раскладов (`ExecutionReceipt`), оплатой через **Telegram Stars (`XTR`)** и мультипровайдерной LLM-архитектурой на базе **`litellm`**.

---

## ✨ Ключевые возможности

- **Мультипровайдерный LLM-клиент (`LiteLLM`)**:
  - Поддержка 4 провайдеров из коробки: **OpenRouter**, **Groq**, **OpenAI**, **Google Gemini**.
  - Автоматический фоллбэк по приоритетам при сбоях, таймаутах, лимитах (`429`) и ошибках авторизации (`401`/`403`).
  - Умная обработка `429 Rate Limit` (ожидание коротких `try again in ...` до 15 сек или мгновенное переключение на следующий провайдер).
  - Фоновый и ручной **Health Check** каждого провайдера, статусы `healthy` / `degraded` / `down` и авто-восстановление.
- **Горячее управление ключами и моделями из Telegram**:
  - Админ меняет API-ключи, активные модели (из пресетов или произвольный `model_id`), приоритеты фоллбэка и вкл/выкл провайдеров без перезапуска бота.
  - Все настройки сохраняются в SQLite (`llm_providers`), а сообщения с секретными ключами автоматически удаляются из чата.
- **Детерминированный FSM-рантайм (`llm-nano-vm`)**:
  - **Карта дня (`/draw`)**: детерминированный выбор `SHA-256(user_id:date:salt) % 78` + управляемая LLM-интерпретация.
  - **Полный расклад (`Прошлое • Настоящее • Будущее`)**: проверка баланса бесплатных попыток → расклад из 3 карт или инвойс **69 Telegram Stars** → выдача расклада и бонус `+1` попытка за шеринг.
  - Прозрачная верификация каждого расклада по хэшу трейса (`/my_traces`, `/verify <hash>`, `/trace <hash>`).

---

## 🏗 Структура проекта

```text
Tarot-Nano-Bot/
├── bot/
│   ├── config.py                # Загрузка .env и дефолтных параметров
│   ├── database.py              # SQLite (WAL): users, readings, referrals, pending_executions, llm_providers
│   ├── i18n.py                  # Локализация интерфейса (RU / EN)
│   ├── keyboards.py             # Пользовательские и админские Inline-клавиатуры
│   ├── main.py                  # Точка входа aiogram + инициализация БД и LLM-клиента
│   ├── vm_runner.py             # Фабрика ExecutionVM и запуск FSM-программ
│   ├── handlers/
│   │   ├── admin.py             # Админка, аналитика и управление LLM/ключами/моделями
│   │   ├── tarot.py             # Карта дня и полный расклад
│   │   ├── payment.py           # Оплата Telegram Stars (XTR)
│   │   ├── history.py           # История раскладов
│   │   ├── showcase.py          # Верификация FSM-трейсов (/my_traces, /verify, /trace)
│   │   ├── referral.py          # Реферальная программа
│   │   ├── share.py             # Бонус за шеринг расклада
│   │   └── start.py             # Приветствие и реферальный старт
│   ├── programs/                # Декларативные FSM-программы nano-vm
│   ├── services/
│   │   ├── llm_client.py        # MultiProviderLLMClient + MultiProviderLLMAdapter (LiteLLM)
│   │   ├── llm_service.py       # Сервисная обёртка генерации расклада
│   │   └── payment_service.py   # Выставление счетов в Telegram Stars
│   ├── tools/                   # Детерминированные инструменты колоды, баланса и сохранения
│   └── observatory/             # Аналитика конверсии и состояний рантайма
├── assets/cards/                # Изображения 78 карт Райдера–Уэйта (опционально)
├── tests/                       # Набор unit и интеграционных тестов (pytest + моки LLM)
└── .env.example                 # Шаблон переменных окружения
```

---

## 🚀 Быстрый старт и развёртывание

### 1. Подготовка окружения

Требуется **Python 3.11+** (рекомендуется 3.12+).

```bash
git clone <repo_url> Tarot-Nano-Bot
cd Tarot-Nano-Bot

python3 -m venv .venv
source .venv/bin/activate

pip install -U pip
# Если в репозитории используется pyproject.toml / requirements.txt:
pip install -e ".[dev]"  # либо pip install -r requirements.txt
```

Минимальный список runtime-зависимостей (если ставится вручную):
```bash
pip install aiogram aiosqlite python-dotenv pydantic httpx litellm llm-nano-vm
```

### 2. Настройка `.env`

```bash
cp .env.example .env
```

Заполните обязательные поля в `.env`:
- `TELEGRAM_TOKEN` — токен бота от `@BotFather`.
- `ADMIN_ID` — ваш числовой Telegram ID (можно узнать через `@userinfobot`).
- API-ключи (`OPENROUTER_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) можно указать сразу в `.env` **или** загрузить позже прямо через интерфейс бота командой `/llm` / `/setkey`.

### 3. Запуск локально

```bash
python -m bot.main
```

### 4. Production-деплой через `systemd` (Linux VPS)

Создайте unit-файл `/etc/systemd/system/tarot-bot.service`:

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

Активируйте и запустите сервис:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tarot-bot
sudo systemctl status tarot-bot
```

> Запись вывода в `bot.log` позволяет скачивать последние 500 строк логов прямо в Telegram командой `/getlogs`.

### 5. Деплой в Docker

> **Важно для SQLite WAL и ключей провайдеров:** монтируйте **папку** (например `./data:/app/data` и `DB_PATH=/app/data/tarot.db`), а не одиночный файл `tarot.db`. SQLite в режиме WAL создаёт рядом файлы `tarot.db-wal` и `tarot.db-shm`, а загруженные админом ключи и модели хранятся в таблице `llm_providers` внутри этой БД.

```bash
mkdir -p data
docker run -d \
  --name tarot-bot \
  --restart unless-stopped \
  --env-file .env \
  -e DB_PATH=/app/data/tarot.db \
  -v "$(pwd)/data:/app/data" \
  tarot-nano-bot:latest
```

---

## 🤖 Управление LLM и ключами (для администратора)

Откройте диалог с ботом с аккаунта `ADMIN_ID`:

### Интерактивное меню
- `/admin` — главная админ-панель с кнопкой **«🤖 Управление LLM и ключами»**.
- `/llm` (или `/providers`) — дашборд всех 4 провайдеров (**OpenRouter**, **Groq**, **OpenAI**, **Google Gemini**):
  - **🔑 Загрузить / сменить API-ключ** — отправьте ключ сообщением; бот автоматически удалит сообщение с секретом из чата, проверит ключ и сохранит его в SQLite.
  - **🧠 Выбрать модель** — выберите модель из списка пресетов или нажмите **«✏️ Ввести свою модель вручную»** (поддерживается любой валидный ID модели провайдера, например `deepseek/deepseek-r1:free`, `llama-3.3-70b-versatile`, `gpt-4.1-mini`, `gemini-2.5-pro`).
  - **⬆️ / ⬇️ Приоритет** — изменение порядка обхода провайдеров при фоллбэке (`#1` — основной).
  - **⏸ / ▶️ Включить / Выключить** — временное отключение провайдера без удаления ключа.
  - **🩺 Проверить** — мгновенный health-check выбранного или всех провайдеров.

### Быстрые команды
- `/setkey <openrouter|groq|openai|gemini> <API_KEY>` — установить ключ одной командой (сообщение автоудаляется).
- `/setmodel <openrouter|groq|openai|gemini> <model_id>` — сменить активную модель провайдера.
- `/setpriority <openrouter|groq|openai|gemini> <N>` — задать позицию провайдера в очереди фоллбэка (`1..4`).

### Прочие команды администратора
- `/stats` — статистика пользователей, оплат Stars и конверсии FSM-состояний.
- `/users` — топ пользователей по числу раскладов и оплат.
- `/traces` — последние 20 раскладов с хэшами трейсов.
- `/give <user_id> <кол-во>` — начислить бесплатные расклады пользователю.
- `/broadcast <текст>` — рассылка сообщения всем пользователям.
- `/getdb` — выгрузить файл SQLite базы данных.
- `/getlogs` — выгрузить последние 500 строк `bot.log`.

---

## 🧪 Тестирование и проверки качества

Все LLM-вызовы и HTTP-проверки здоровья в тестах полностью замоканы (внешние API-ключи не требуются):

```bash
pytest -v
ruff check .
ruff format --check .
mypy bot/ tests/
```
