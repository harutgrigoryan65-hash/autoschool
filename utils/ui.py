import asyncio

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from keyboards.main_menu import get_start_menu_keyboard, get_cabinet_menu_keyboard
from utils.db import get_greeting_settings, get_user_ai_quota, get_user_language, set_greeting_photo
from utils.i18n import tr


def build_personal_cabinet_text(lang: str, user_id: int | None = None) -> str:
    settings = get_greeting_settings()
    text = settings["text"] if settings.get("has_custom_text") else tr("greeting_default", lang)

    if user_id is None:
        return text

    ai_quota = get_user_ai_quota(int(user_id))
    return f"{text}\n\n{tr('settings_ai_left', lang, count=ai_quota)}"


async def answer_with_photo(message: Message, photo: str, text: str, keyboard) -> None:
    """Вопрос с фото. Если фото по ссылке не открылось, вопрос всё равно приходит, но текстом."""
    try:
        await message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        print(f"[PHOTO] {photo}: {exc}", flush=True)
        await message.answer(f"{text}\n\n⚠️ Նկարը հասանելի չէ։", reply_markup=keyboard)


async def _resolve_menu_payload(message: Message, user_id: int | None) -> tuple[dict, str, str]:
    resolved_user_id = user_id or (message.chat.id if message.chat else None)
    telegram_language = message.from_user.language_code if message.from_user else None

    if resolved_user_id:
        settings, lang, ai_quota = await asyncio.gather(
            asyncio.to_thread(get_greeting_settings),
            asyncio.to_thread(get_user_language, int(resolved_user_id), telegram_language),
            asyncio.to_thread(get_user_ai_quota, int(resolved_user_id)),
        )
        base_text = settings["text"] if settings.get("has_custom_text") else tr("greeting_default", lang)
        text = f"{base_text}\n\n{tr('settings_ai_left', lang, count=ai_quota)}"
        return settings, lang, text

    settings = await asyncio.to_thread(get_greeting_settings)
    lang = "hy"
    text = settings["text"] if settings.get("has_custom_text") else tr("greeting_default", lang)
    return settings, lang, text


async def send_main_menu(message: Message, user_id: int | None = None) -> None:
    settings, lang, text = await _resolve_menu_payload(message, user_id)
    photo = settings["photo"]
    keyboard = get_start_menu_keyboard(lang, message.chat.type == "private")

    if not photo:
        await message.answer(text, reply_markup=keyboard)
        return

    try:
        await message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            await asyncio.to_thread(set_greeting_photo, None)
            await message.answer(text, reply_markup=keyboard)
            return
        raise


async def send_cabinet_menu(message: Message, user_id: int | None = None) -> None:
    settings, lang, text = await _resolve_menu_payload(message, user_id)
    photo = settings["photo"]
    keyboard = get_cabinet_menu_keyboard(lang, message.chat.type == "private")

    if not photo:
        await message.answer(text, reply_markup=keyboard)
        return

    try:
        await message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            await asyncio.to_thread(set_greeting_photo, None)
            await message.answer(text, reply_markup=keyboard)
            return
        raise
