import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "")
DB_USER = os.getenv("DB_USER", "")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
SUPER_ADMIN_IDS = {
    int(item.strip())
    for item in os.getenv("SUPER_ADMIN_IDS", "").split(",")
    if item.strip().isdigit()
}

# Gemini AI settings (can be overridden via .env)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "2048"))
GEMINI_TEMPERATURE = float(os.getenv("GEMINI_TEMPERATURE", "0.35"))
GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "18"))
GEMINI_MAX_CONCURRENCY = int(os.getenv("GEMINI_MAX_CONCURRENCY", "10"))
# Уровень «размышления» для Gemini 3.x: minimal / low / medium / high
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "minimal").strip() or "minimal"

if not BOT_TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN. Добавь его в .env")

if not all([DB_NAME, DB_USER, DB_PASSWORD]):
    raise RuntimeError("Не найдены DB_NAME / DB_USER / DB_PASSWORD в .env")

# Веб-версия экзамена (Telegram Mini App). Без адреса https:// кнопки в боте нет.
WEB_APP_URL = os.getenv("WEB_APP_URL", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "armdriveBOT").strip().lstrip("@")
# Кому бот показывает видео сцен вместо фото: off, admins или all
SCENE_CLIPS = os.getenv("SCENE_CLIPS", "admins").strip().lower()
