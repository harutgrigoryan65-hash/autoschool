"""Видео 3D-сцен в чате: до ответа картинка сцены, после ответа машины едут.

Файлы clips/<id вопроса>.jpg и .mp4 готовятся заранее и копируются на сервер отдельно.
Нет файлов или режим выключен: вопрос идёт с обычным фото.
"""

import html
import json
from functools import lru_cache
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, InputMediaAnimation, Message

from config import SCENE_CLIPS, SUPER_ADMIN_IDS

ROOT = Path(__file__).resolve().parent.parent
CLIPS = ROOT / "clips"
SCENES = ROOT / "web" / "scenes.json"
CAPTION_LIMIT = 1024

# Telegram хранит отправленный файл у себя. Второй раз достаточно назвать его номер.
_sent: dict[Path, str] = {}


@lru_cache(maxsize=1)
def _steps() -> dict[int, list[tuple[str, str]]]:
    if not SCENES.exists():
        return {}
    scenes = json.loads(SCENES.read_text(encoding="utf-8"))
    return {int(key): [(step["who"], step["why"]) for step in scene["steps"]] for key, scene in scenes.items()}


def has_clip(question: dict, user_id: int) -> bool:
    if SCENE_CLIPS != "all" and not (SCENE_CLIPS == "admins" and user_id in SUPER_ADMIN_IDS):
        return False
    number = int(question["id"])
    return number in _steps() and all((CLIPS / f"{number}.{kind}").exists() for kind in ("jpg", "mp4"))


def explain(question: dict, text: str) -> str:
    """Дописывает к ответу, кто за кем едет и почему. Подпись к видео не длиннее 1024 знаков."""
    steps = _steps()[int(question["id"])]
    full = "\n".join(f"<b>{i}. {html.escape(who)}</b> {html.escape(why)}".rstrip() for i, (who, why) in enumerate(steps, 1))
    short = "\n".join(f"<b>{i}. {html.escape(who)}</b>" for i, (who, _) in enumerate(steps, 1))
    for extra in (full, short):
        if len(f"{text}\n\n{extra}") <= CAPTION_LIMIT:
            return f"{text}\n\n{extra}"
    return text


async def _deliver(path: Path, send):
    """send получает номер файла в Telegram или сам файл, если номера ещё нет или он устарел."""
    if path in _sent:
        try:
            return await send(_sent[path])
        except TelegramBadRequest:
            del _sent[path]
    return await send(FSInputFile(path))


async def send_scene(message: Message, question: dict, text: str, keyboard: InlineKeyboardMarkup) -> Message | None:
    """Вопрос с картинкой 3D-сцены. None: не получилось, нужно обычное фото."""
    path = CLIPS / f"{int(question['id'])}.jpg"
    try:
        sent = await _deliver(path, lambda file: message.answer_photo(photo=file, caption=text, reply_markup=keyboard))
        _sent[path] = sent.photo[-1].file_id
        return sent
    except Exception as exc:
        print(f"[CLIP] {path.name}: {exc}", flush=True)
        return None


async def play_scene(message: Message, question: dict, text: str, keyboard: InlineKeyboardMarkup) -> bool:
    """После ответа меняет картинку в том же сообщении на видео. False: сообщение осталось прежним."""
    path = CLIPS / f"{int(question['id'])}.mp4"
    caption = explain(question, text)
    try:
        sent = await _deliver(path, lambda file: message.edit_media(
            media=InputMediaAnimation(media=file, caption=caption, width=800, height=560), reply_markup=keyboard))
        if isinstance(sent, Message) and sent.animation:
            _sent[path] = sent.animation.file_id
        return True
    except Exception as exc:
        print(f"[CLIP] {path.name}: {exc}", flush=True)
        return False
