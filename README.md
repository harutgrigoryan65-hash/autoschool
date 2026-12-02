# Վարորդական Թեստեր — Driving exam prep bot

Telegram bot for the Armenian driving licence theory exam: **[@armdriveBOT](https://t.me/armdriveBOT)**.

- Practice with random questions or a full exam by ticket
- 1v1 duels with friends
- Personal account with progress
- AI explanations of answers (Gemini)
- Admin panel inside Telegram

**Stack:** Python 3.12, aiogram 3, PostgreSQL, Google Gemini API. Runs as a systemd service on a Linux server.

The detailed bot logic is described in [BOT_DOCUMENTATION.md](BOT_DOCUMENTATION.md) (in Russian).

## Run locally

```bash
cp .env.example .env          # bot token, database access, admin IDs
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
psql -d driving_bot -f deploy/schema.sql
.venv/bin/python import_questions_db.py   # needs all_questions.json, not included in the repo
.venv/bin/python run.py
```

## Settings (.env)

| Variable | Meaning |
|---|---|
| `BOT_TOKEN` | bot token from @BotFather |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | PostgreSQL connection |
| `SUPER_ADMIN_IDS` | comma-separated Telegram IDs of admins |
| `GEMINI_API_KEY` | Gemini key (can also be set from the admin panel) |
| `GEMINI_MODEL` | model name, e.g. `gemini-3.5-flash` |
| `GEMINI_MAX_OUTPUT_TOKENS` | max length of an AI answer |
| `GEMINI_THINKING_LEVEL` | Gemini 3 thinking level: `minimal` / `low` / `medium` / `high` |

`.env` with real values is not stored in git.

## Admin panel

The `/admin` command or the button in the personal account. Available only to IDs from `SUPER_ADMIN_IDS`.

## Deployment

The bot runs as the systemd service `autoschool-bot` ([deploy/autoschool-bot.service](deploy/autoschool-bot.service)). The code lives in `/opt/autoschool/app` and is updated from this repository:

```bash
ssh root@<server> /opt/autoschool/app/deploy/deploy.sh
```

The script pulls the latest code, installs dependencies and restarts the bot.
