from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto

from config import SUPER_ADMIN_IDS
from keyboards.main_menu import get_cabinet_menu_keyboard, get_start_menu_keyboard
from utils.db import (
    get_about_settings,
    get_auto_ai_after_wrong_enabled,
    get_developer_contact,
    get_gemini_settings,
    get_greeting_settings,
    get_user_exam_auto_next,
    get_user_language,
    get_user_ordered_mode,
    set_auto_ai_after_wrong_enabled,
    set_user_exam_auto_next,
    set_user_language,
    set_user_ordered_mode,
    set_about_photo,
    set_greeting_photo,
)
from utils.i18n import normalize_lang, tr
from utils.ui import build_personal_cabinet_text

router = Router()


async def _show_main_in_place(callback: CallbackQuery, lang: str) -> None:
    """Отправляет главное меню (2 кнопки) на месте"""
    if not callback.message:
        return

    user_id = callback.from_user.id if callback.from_user else None
    greeting = get_greeting_settings()
    text = build_personal_cabinet_text(lang, user_id)
    photo = greeting["photo"]
    keyboard = get_start_menu_keyboard(lang, callback.message.chat.type == "private")

    try:
        if photo:
            if callback.message.photo:
                await callback.message.edit_media(
                    media=InputMediaPhoto(media=photo, caption=text),
                    reply_markup=keyboard,
                )
            else:
                await callback.message.delete()
                await callback.message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
        else:
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
        return
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            set_greeting_photo(None)
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
            return
        raise
    except Exception:
        pass

    await callback.message.answer(text, reply_markup=keyboard)


async def _show_cabinet_in_place(
    callback: CallbackQuery,
    lang: str,
    ordered_mode: bool,
    auto_next: bool,
    show_admin_ai_toggle: bool,
    auto_ai_after_wrong: bool,
    is_admin: bool = False,
) -> None:
    if not callback.message:
        return

    text = _cabinet_text(lang, show_admin_ai_toggle)
    keyboard = _cabinet_keyboard(
        lang,
        ordered_mode,
        auto_next,
        show_admin_ai_toggle=show_admin_ai_toggle,
        auto_ai_after_wrong=auto_ai_after_wrong,
        is_admin=is_admin,
    )

    try:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text, reply_markup=keyboard)
        return
    except Exception:
        pass

    await callback.message.answer(text, reply_markup=keyboard)


def _cabinet_text(lang: str, show_admin_ai_toggle: bool) -> str:
    text = f"{tr('settings_title', lang)}\n\n{tr('settings_desc', lang)}"
    if show_admin_ai_toggle:
        text += f"\n\n{tr('cabinet_admin_hint', lang)}"
    return text


def _cabinet_keyboard(
    lang: str,
    ordered_mode: bool,
    auto_next: bool,
    show_admin_ai_toggle: bool = False,
    auto_ai_after_wrong: bool = False,
    is_admin: bool = False,
) -> InlineKeyboardMarkup:
    status = tr("status_on", lang) if ordered_mode else tr("status_off", lang)
    auto_status = tr("status_on", lang) if auto_next else tr("status_off", lang)

    rows = [
        [InlineKeyboardButton(text=f"{tr('cab_order', lang)}: {status}", callback_data="cab_toggle_order")],
        [InlineKeyboardButton(text=f"{tr('cab_auto_next', lang)}: {auto_status}", callback_data="cab_toggle_auto_next")],
    ]

    if show_admin_ai_toggle:
        ai_status = tr("status_on", lang) if auto_ai_after_wrong else tr("status_off", lang)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{tr('cab_ai_after_wrong', lang)}: {ai_status}",
                    callback_data="cab_toggle_auto_ai_after_wrong",
                )
            ]
        )

    if is_admin:
        rows.append([InlineKeyboardButton(text=tr("admin_panel", lang), callback_data="open_admin_panel")])

    rows.append([InlineKeyboardButton(text=tr("back_to_main", lang), callback_data="cab_back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _language_keyboard(lang: str) -> InlineKeyboardMarkup:
    hy_text = "✅ 🇦🇲" if lang == "hy" else "🇦🇲 Հայերեն"
    ru_text = "✅ 🇷🇺" if lang == "ru" else "🇷🇺 Русский"
    en_text = "✅ 🇬🇧" if lang == "en" else "🇬🇧 English"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=hy_text, callback_data="cab_lang:hy")],
            [InlineKeyboardButton(text=ru_text, callback_data="cab_lang:ru")],
            [InlineKeyboardButton(text=en_text, callback_data="cab_lang:en")],
            [InlineKeyboardButton(text=tr("back_to_main", lang), callback_data="cab_back_main")],
        ]
    )


def _about_keyboard(lang: str) -> InlineKeyboardMarkup:
    contact = get_developer_contact()
    rows: list[list[InlineKeyboardButton]] = []

    if contact.get("username"):
        username = str(contact["username"]).lstrip("@")
        rows.append([InlineKeyboardButton(text=tr("about_contact_dev", lang), url=f"https://t.me/{username}")])
    elif contact.get("user_id"):
        rows.append([InlineKeyboardButton(text=tr("about_contact_dev", lang), url=f"tg://user?id={int(contact['user_id'])}")])
    else:
        rows.append([InlineKeyboardButton(text=tr("about_contact_dev", lang), callback_data="cab_dev_not_set")])

    rows.append([InlineKeyboardButton(text=tr("about_back_to_cabinet", lang), callback_data="cab_back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _get_cabinet_state(user_id: int) -> tuple[str, bool, bool, bool, bool]:
    lang = get_user_language(user_id)
    ordered_mode = get_user_ordered_mode(user_id)
    auto_next = get_user_exam_auto_next(user_id)
    gemini_enabled = get_gemini_settings()["enabled"]
    show_admin_ai_toggle = user_id in SUPER_ADMIN_IDS and gemini_enabled
    auto_ai_after_wrong = get_auto_ai_after_wrong_enabled() if show_admin_ai_toggle else False
    return lang, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong


@router.callback_query(F.data.in_({"menu_settings", "menu_cabinet"}))
async def open_cabinet(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    _, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong = _get_cabinet_state(user_id)
    is_admin = user_id in SUPER_ADMIN_IDS

    await _show_cabinet_in_place(
        callback,
        lang,
        ordered_mode,
        auto_next,
        show_admin_ai_toggle,
        auto_ai_after_wrong,
        is_admin,
    )


@router.callback_query(F.data == "menu_cabinet_main")
async def open_cabinet_menu(callback: CallbackQuery) -> None:
    """Открывает основное меню Личного кабинета со всеми функциями"""
    await callback.answer()
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    
    if not callback.message:
        return
    
    greeting = get_greeting_settings()
    text = build_personal_cabinet_text(lang, user_id)
    photo = greeting["photo"]
    keyboard = get_cabinet_menu_keyboard(lang, callback.message.chat.type == "private")
    
    try:
        if photo:
            if callback.message.photo:
                await callback.message.edit_media(
                    media=InputMediaPhoto(media=photo, caption=text),
                    reply_markup=keyboard,
                )
            else:
                await callback.message.delete()
                await callback.message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
        else:
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
        return
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            set_greeting_photo(None)
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
            return
        raise
    except Exception:
        pass

    await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data == "cab_toggle_order")
async def toggle_order_mode(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    current = get_user_ordered_mode(user_id)
    new_value = not current
    set_user_ordered_mode(user_id, new_value)
    await callback.answer(tr("saved", lang))
    _, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong = _get_cabinet_state(user_id)
    is_admin = user_id in SUPER_ADMIN_IDS
    await _show_cabinet_in_place(callback, lang, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong, is_admin)


@router.callback_query(F.data == "cab_toggle_auto_next")
async def toggle_auto_next_mode(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    current = get_user_exam_auto_next(user_id)
    new_value = not current
    set_user_exam_auto_next(user_id, new_value)
    await callback.answer(tr("saved", lang))
    _, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong = _get_cabinet_state(user_id)
    is_admin = user_id in SUPER_ADMIN_IDS
    await _show_cabinet_in_place(callback, lang, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong, is_admin)


@router.callback_query(F.data == "cab_toggle_auto_ai_after_wrong")
async def toggle_auto_ai_after_wrong(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    if user_id not in SUPER_ADMIN_IDS:
        await callback.answer(tr("no_access", lang), show_alert=True)
        return

    if not get_gemini_settings()["enabled"]:
        await callback.answer(tr("global_ai_off", lang), show_alert=True)
        return

    current = get_auto_ai_after_wrong_enabled()
    new_value = not current
    set_auto_ai_after_wrong_enabled(new_value)

    ordered_mode = get_user_ordered_mode(user_id)
    auto_next = get_user_exam_auto_next(user_id)
    await callback.answer(tr("saved", lang))
    await _show_cabinet_in_place(callback, lang, ordered_mode, auto_next, True, new_value)


@router.callback_query(F.data.startswith("cab_lang:"))
async def set_cabinet_language(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    selected = callback.data.split(":", 1)[1]
    selected_lang = normalize_lang(selected)
    current_lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)

    if selected_lang == current_lang:
        await callback.answer(tr("lang_already_selected", current_lang), show_alert=False)
        return

    set_user_language(user_id, selected)

    lang, _, _, _, _ = _get_cabinet_state(user_id)

    await callback.answer(tr("saved", lang))
    if callback.message:
        await callback.message.edit_text(
            tr("cab_select_language", lang),
            reply_markup=_language_keyboard(lang),
        )


@router.callback_query(F.data == "menu_language")
async def open_language_picker(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    await callback.answer()

    if callback.message is None:
        return

    text = tr("cab_select_language", lang)
    keyboard = _language_keyboard(lang)

    try:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text, reply_markup=keyboard)
        return
    except Exception:
        pass

    await callback.message.answer(text, reply_markup=keyboard)

    await callback.message.answer(tr("cab_select_language", lang), reply_markup=_language_keyboard(lang))


@router.callback_query(F.data == "cab_back_to_settings")
async def back_to_cabinet_settings(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    lang, ordered_mode, auto_next, show_admin_ai_toggle, auto_ai_after_wrong = _get_cabinet_state(user_id)
    is_admin = user_id in SUPER_ADMIN_IDS
    if callback.message:
        await callback.message.edit_text(
            _cabinet_text(lang, show_admin_ai_toggle),
            reply_markup=_cabinet_keyboard(
                lang,
                ordered_mode,
                auto_next,
                show_admin_ai_toggle=show_admin_ai_toggle,
                auto_ai_after_wrong=auto_ai_after_wrong,
                is_admin=is_admin,
            ),
        )


@router.callback_query(F.data == "menu_about")
async def open_about(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    about = get_about_settings()
    text = about.get("text") if about.get("has_custom_text") else tr("about_default_text", lang)
    keyboard = _about_keyboard(lang)

    await callback.answer()
    if not callback.message:
        return

    try:
        if about.get("photo"):
            if callback.message.photo:
                await callback.message.edit_media(
                    media=InputMediaPhoto(media=about["photo"], caption=text),
                    reply_markup=keyboard,
                )
            else:
                await callback.message.delete()
                await callback.message.answer_photo(photo=about["photo"], caption=text, reply_markup=keyboard)
        else:
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            set_about_photo(None)
            try:
                await callback.message.answer(text, reply_markup=keyboard)
            except TelegramBadRequest:
                pass
            return
        raise
    except Exception:
        try:
            await callback.message.answer(text, reply_markup=keyboard)
        except TelegramBadRequest:
            pass


@router.callback_query(F.data == "menu_about_us")
async def open_about_us(callback: CallbackQuery) -> None:
    """Открывает страницу 'О нас' из главного меню"""
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    about = get_about_settings()
    text = about.get("text") if about.get("has_custom_text") else tr("about_default_text", lang)
    
    # Создаём клавиатуру с кнопкой возврата в главное меню
    rows: list[list[InlineKeyboardButton]] = []
    contact = get_developer_contact()
    
    if contact.get("username"):
        username = str(contact["username"]).lstrip("@")
        rows.append([InlineKeyboardButton(text=tr("about_contact_dev", lang), url=f"https://t.me/{username}")])
    elif contact.get("user_id"):
        rows.append([InlineKeyboardButton(text=tr("about_contact_dev", lang), url=f"tg://user?id={int(contact['user_id'])}")])
    
    rows.append([InlineKeyboardButton(text=tr("back_to_main", lang), callback_data="cab_back_main")])
    keyboard = InlineKeyboardMarkup(inline_keyboard=rows)

    await callback.answer()
    if not callback.message:
        return

    try:
        if about.get("photo"):
            if callback.message.photo:
                await callback.message.edit_media(
                    media=InputMediaPhoto(media=about["photo"], caption=text),
                    reply_markup=keyboard,
                )
            else:
                await callback.message.delete()
                await callback.message.answer_photo(photo=about["photo"], caption=text, reply_markup=keyboard)
        else:
            if callback.message.photo:
                await callback.message.delete()
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as exc:
        if "wrong file identifier/HTTP URL specified" in str(exc):
            set_about_photo(None)
            try:
                await callback.message.answer(text, reply_markup=keyboard)
            except TelegramBadRequest:
                pass
            return
        raise
    except Exception:
        try:
            await callback.message.answer(text, reply_markup=keyboard)
        except TelegramBadRequest:
            pass


@router.callback_query(F.data == "cab_dev_not_set")
async def cab_dev_not_set(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    await callback.answer(tr("about_dev_not_set", lang), show_alert=True)


@router.callback_query(F.data == "open_admin_panel")
async def open_admin_panel(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    if user_id not in SUPER_ADMIN_IDS:
        lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
        await callback.answer(tr("no_access", lang), show_alert=True)
        return
    
    await callback.answer()
    # Импортируем функции админ-панели
    from handlers.admin_mode import _admin_panel_text, _admin_main_keyboard
    
    if callback.message:
        await callback.message.answer(_admin_panel_text(), reply_markup=_admin_main_keyboard())


@router.callback_query(F.data == "cab_back_main")
async def cabinet_back(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    await _show_main_in_place(callback, lang)
