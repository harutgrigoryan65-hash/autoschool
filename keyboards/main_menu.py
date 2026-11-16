from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils.i18n import tr


def get_start_menu_keyboard(lang: str = "hy") -> InlineKeyboardMarkup:
    """Главное меню после /start - 2 кнопки"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr("menu_cabinet", lang), callback_data="menu_cabinet_main")],
            [InlineKeyboardButton(text=tr("menu_about", lang), callback_data="menu_about_us")],
        ]
    )


def get_cabinet_menu_keyboard(lang: str = "hy") -> InlineKeyboardMarkup:
    """Меню Личного кабинета - все основные функции"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr("menu_random", lang), callback_data="menu_random")],
            [InlineKeyboardButton(text=tr("menu_exam", lang), callback_data="menu_exam")],
            [InlineKeyboardButton(text=tr("menu_duel", lang), callback_data="menu_duel")],
            [InlineKeyboardButton(text=tr("menu_settings", lang), callback_data="menu_settings")],
            [InlineKeyboardButton(text=tr("menu_language", lang), callback_data="menu_language")],
        ]
    )


def get_main_menu_keyboard(lang: str = "hy") -> InlineKeyboardMarkup:
    """Старая функция для обратной совместимости"""
    return get_cabinet_menu_keyboard(lang)
