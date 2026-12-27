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
| `WEB_APP_URL` | https address of the web exam; the bot shows its button only when this is set |
| `GEMINI_API_KEY` | Gemini key (can also be set from the admin panel) |
| `GEMINI_MODEL` | model name, e.g. `gemini-3.5-flash` |
| `GEMINI_MAX_OUTPUT_TOKENS` | max length of an AI answer |
| `GEMINI_THINKING_LEVEL` | Gemini 3 thinking level: `minimal` / `low` / `medium` / `high` |

`.env` with real values is not stored in git.

## Admin panel

The `/admin` command or the button in the personal account. Available only to IDs from `SUPER_ADMIN_IDS`.

## Web exam

`web/` is the same exam as a Telegram Mini App: animated 3D crossroads that can be turned with a finger, the original exam pictures and step-by-step explanations. It uses only the Python standard library.

```bash
web/start          # on this computer, without sign-in
web/start phone    # also for a phone in the same Wi-Fi network
```

In production it runs as `autoschool-web` ([deploy/autoschool-web.service](deploy/autoschool-web.service)) behind an HTTPS reverse proxy to `127.0.0.1:8099`. Users are verified by the signature Telegram adds to a Mini App, and results go to the same database as in the bot. `web/scenes.json` with the crossroad scenes is not stored in git, just like the questions.

The bot can also show the crossroad scenes in the chat: a picture with the question and a short video after the answer. The files `clips/<question id>.jpg` and `.mp4` are not stored in git. `SCENE_CLIPS` in `.env` decides who sees them: `off`, `admins` (default) or `all`.

Tests: `python3 -m unittest tests.test_web_exam` and `node --test tests/scene.test.mjs`.

## Deployment

The bot runs as the systemd service `autoschool-bot` ([deploy/autoschool-bot.service](deploy/autoschool-bot.service)). The code lives in `/opt/autoschool/app` and is updated from this repository:

```bash
ssh root@<server> /opt/autoschool/app/deploy/deploy.sh
```

The script pulls the latest code, installs dependencies and restarts the bot.
