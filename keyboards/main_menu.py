from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from config import WEB_APP_URL
from utils.i18n import tr


def _web_exam_rows(lang: str, private: bool) -> list[list[InlineKeyboardButton]]:
    # В группах Telegram не принимает сообщения с такой кнопкой.
    if not private or not WEB_APP_URL.startswith("https://"):
        return []
    return [[InlineKeyboardButton(text=tr("menu_web_exam", lang), web_app=WebAppInfo(url=WEB_APP_URL))]]


def scene_row(question_id: int, private: bool) -> list[list[InlineKeyboardButton]]:
    """Кнопка, которая открывает сцену вопроса в веб-версии, где её можно крутить."""
    if not private or not WEB_APP_URL.startswith("https://"):
        return []
    url = f"{WEB_APP_URL.rstrip('/')}/?scene={question_id}"
    return [[InlineKeyboardButton(text="🔄 Պտտել 3D տեսքով", web_app=WebAppInfo(url=url))]]


def get_start_menu_keyboard(lang: str = "hy", private: bool = True) -> InlineKeyboardMarkup:
    """Главное меню после /start - 2 кнопки"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            *_web_exam_rows(lang, private),
            [InlineKeyboardButton(text=tr("menu_cabinet", lang), callback_data="menu_cabinet_main")],
            [InlineKeyboardButton(text=tr("menu_about", lang), callback_data="menu_about_us")],
        ]
    )


def get_cabinet_menu_keyboard(lang: str = "hy", private: bool = True) -> InlineKeyboardMarkup:
    """Меню Личного кабинета - все основные функции"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            *_web_exam_rows(lang, private),
            [InlineKeyboardButton(text=tr("menu_random", lang), callback_data="menu_random")],
            [InlineKeyboardButton(text=tr("menu_exam", lang), callback_data="menu_exam")],
            [InlineKeyboardButton(text=tr("menu_duel", lang), callback_data="menu_duel")],
            [InlineKeyboardButton(text=tr("menu_settings", lang), callback_data="menu_settings")],
            [InlineKeyboardButton(text=tr("menu_language", lang), callback_data="menu_language")],
        ]
    )


def get_main_menu_keyboard(lang: str = "hy", private: bool = True) -> InlineKeyboardMarkup:
    """Старая функция для обратной совместимости"""
    return get_cabinet_menu_keyboard(lang, private)
