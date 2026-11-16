# Վարորդական Թեստեր — Telegram-бот для подготовки к экзамену на права

Telegram-бот с билетами экзамена на водительские права (Армения): случайные вопросы,
режим экзамена по тестам, дуэли 1 на 1, личный кабинет, AI-подсказки (Gemini) и админ-панель.

**Стек:** Python 3.12, aiogram 3, PostgreSQL, Google Gemini API.

Подробное описание логики — в [BOT_DOCUMENTATION.md](BOT_DOCUMENTATION.md).

## Запуск локально

```bash
cp .env.example .env          # заполнить токен бота, доступ к БД, ID админа
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
psql -d driving_bot -f deploy/schema.sql
.venv/bin/python import_questions_db.py   # нужен all_questions.json — в репозиторий не входит
.venv/bin/python run.py
```

## Настройки (.env)

| Переменная | Что это |
|---|---|
| `BOT_TOKEN` | токен бота от @BotFather |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | подключение к PostgreSQL |
| `SUPER_ADMIN_IDS` | Telegram ID администраторов через запятую |
| `GEMINI_API_KEY` | ключ Gemini (можно задать и из админ-панели) |
| `GEMINI_MODEL` | модель, например `gemini-3.5-flash` |
| `GEMINI_MAX_OUTPUT_TOKENS` | лимит длины ответа AI |
| `GEMINI_THINKING_LEVEL` | уровень «размышления» Gemini 3: `minimal` / `low` / `medium` / `high` |

`.env` с реальными значениями в git не хранится.

## Админ-панель

Команда `/admin` или кнопка в личном кабинете. Открывается только для ID из `SUPER_ADMIN_IDS`.

## Сервер

Бот работает как systemd-сервис `autoschool-bot` ([deploy/autoschool-bot.service](deploy/autoschool-bot.service)),
код лежит в `/opt/autoschool/app` и обновляется из этого репозитория.

Выкатить новую версию после `git push`:

```bash
ssh root@<сервер> /opt/autoschool/app/deploy/deploy.sh
```

Скрипт делает `git pull`, ставит зависимости и перезапускает бота.
