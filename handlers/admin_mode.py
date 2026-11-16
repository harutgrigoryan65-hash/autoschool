from html import escape

from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from bot.states import AdminFlow
from config import SUPER_ADMIN_IDS
from utils.db import (
    change_user_ai_quota,
    get_about_settings,
    get_default_ai_quota,
    get_developer_contact,
    fetch_test_numbers,
    get_user_presence_details,
    get_gemini_settings,
    get_duel_win_reward_quota,
    get_global_shuffle_enabled,
    get_greeting_settings,
    get_user_ai_quota,
    get_test_active_status,
    list_user_presence,
    list_all_known_user_ids,
    set_about_photo,
    set_about_text,
    reset_all_user_ai_quota_to_default,
    set_gemini_api_key,
    set_gemini_enabled,
    set_gemini_per_user_mode,
    set_gemini_model,
    set_default_ai_quota,
    set_duel_win_reward_quota,
    set_global_shuffle_enabled,
    set_greeting_photo,
    set_greeting_text,
    set_user_ai_access,
    set_user_ai_quota,
    set_test_active_status,
    set_developer_contact,
)
from utils.ui import send_main_menu

router = Router()

PENDING_TEST_EDIT: dict[int, dict] = {}
USERS_PAGE_SIZE = 8


def _is_admin(user_id: int) -> bool:
    return user_id in SUPER_ADMIN_IDS


def _yes_no(value: bool) -> str:
    return "✅ ВКЛ" if value else "❌ ВЫКЛ"


def _admin_panel_text() -> str:
    gemini = get_gemini_settings()
    default_quota = get_default_ai_quota()
    duel_reward = get_duel_win_reward_quota()
    shuffle_enabled = get_global_shuffle_enabled()
    developer = get_developer_contact()
    developer_value = (
        f"@{developer['username']}"
        if developer.get("username")
        else (str(developer.get("user_id")) if developer.get("user_id") else "не назначен")
    )

    return (
        "⚙️ <b>Админ-панель</b>\n\n"
        f"• Глобальное перемешивание: <b>{_yes_no(shuffle_enabled)}</b>\n"
        f"• Gemini: <b>{_yes_no(gemini['enabled'])}</b>\n"
        f"• Точечный AI-доступ: <b>{_yes_no(bool(gemini.get('per_user_mode')))}</b>\n"
        f"• AI попыток по умолчанию: <b>{default_quota}</b>\n"
        f"• Награда за победу 1v1: <b>{duel_reward}</b>\n"
        f"• Разработчик: <b>{escape(developer_value)}</b>"
    )


def _admin_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚙️ Общие настройки", callback_data="admin_section:general")],
            [InlineKeyboardButton(text="🤖 AI и попытки", callback_data="admin_section:ai")],
            [InlineKeyboardButton(text="� История AI генераций", callback_data="admin_ai_history")],
            [InlineKeyboardButton(text="�🖼 Контент и контакты", callback_data="admin_section:content")],
            [InlineKeyboardButton(text="👥 Пользователи / состояния", callback_data="admin_users")],
            [InlineKeyboardButton(text="📣 Рассылка", callback_data="admin_broadcast")],
            [InlineKeyboardButton(text="🧩 Редактировать тест", callback_data="admin_edit_test")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="admin_back_main")],
        ]
    )


def _admin_broadcast_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 Отправить всем", callback_data="admin_broadcast_all")],
            [InlineKeyboardButton(text="👤 Отправить конкретному", callback_data="admin_broadcast_user")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="admin_broadcast_cancel")],
        ]
    )


def _admin_general_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Глобальное перемешивание: {_yes_no(get_global_shuffle_enabled())}",
                    callback_data="admin_toggle_shuffle",
                )
            ],
            [InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_back_panel")],
        ]
    )


def _admin_ai_keyboard() -> InlineKeyboardMarkup:
    gemini = get_gemini_settings()
    default_quota = get_default_ai_quota()
    duel_reward = get_duel_win_reward_quota()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"AI совет (Gemini): {_yes_no(gemini['enabled'])}",
                    callback_data="admin_toggle_gemini",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"AI доступ точечно (при OFF): {_yes_no(bool(gemini.get('per_user_mode')))}",
                    callback_data="admin_toggle_gemini_per_user",
                )
            ],
            [InlineKeyboardButton(text="🔑 Указать Gemini API Key", callback_data="admin_set_gemini_key")],
            [InlineKeyboardButton(text="🧠 Указать Gemini модель", callback_data="admin_set_gemini_model")],
            [
                InlineKeyboardButton(
                    text=f"🎚 AI попытки по умолчанию: {default_quota}",
                    callback_data="admin_set_default_ai_quota",
                )
            ],
            [InlineKeyboardButton(text="➕➖ Изменить попытки пользователя", callback_data="admin_set_ai_quota")],
            [
                InlineKeyboardButton(
                    text=f"🏆 Награда победителю 1v1: {duel_reward}",
                    callback_data="admin_set_duel_win_reward",
                )
            ],
            [InlineKeyboardButton(text="♻️ Сбросить всем попытки по умолчанию", callback_data="admin_reset_ai_quota_all")],
            [InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_back_panel")],
        ]
    )


def _admin_content_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👋 Приветствие / личный кабинет", callback_data="admin_content:greeting")],
            [InlineKeyboardButton(text="ℹ️ Блок О НАС", callback_data="admin_content:about")],
            [InlineKeyboardButton(text="📩 Контакт разработчика", callback_data="admin_set_developer")],
            [InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_back_panel")],
        ]
    )


def _admin_entity_keyboard(entity: str) -> InlineKeyboardMarkup:
    if entity == "greeting":
        title = "Приветствие"
        text_callback = "admin_edit_greeting_text"
        photo_callback = "admin_edit_greeting_photo"
        preview_callback = "admin_preview_greeting"
    else:
        title = "О НАС"
        text_callback = "admin_edit_about_text"
        photo_callback = "admin_edit_about_photo"
        preview_callback = "admin_preview_about"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"✏️ Изменить текст: {title}", callback_data=text_callback)],
            [InlineKeyboardButton(text=f"🖼 Изменить фото: {title}", callback_data=photo_callback)],
            [InlineKeyboardButton(text=f"👀 Предпросмотр: {title}", callback_data=preview_callback)],
            [InlineKeyboardButton(text="⬅️ К разделу контента", callback_data="admin_section:content")],
        ]
    )


def _users_page_keyboard(page: int, total_pages: int, items: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in items:
        username = f"@{item['username']}" if item.get("username") else "без username"
        role = item.get("role", "user")
        text = f"{item['user_id']} | {username} | {role}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=text[:64],
                    callback_data=f"admin_user:{item['user_id']}:{page}",
                )
            ]
        )

    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin_users_page:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{max(total_pages, 1)}", callback_data="admin_users_page_noop"))
    if page + 1 < total_pages:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"admin_users_page:{page + 1}"))
    rows.append(nav_row)

    rows.append([InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_back_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _user_detail_keyboard(page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ К списку пользователей", callback_data=f"admin_users_page:{page}")],
            [InlineKeyboardButton(text="⚙️ В админ-панель", callback_data="admin_back_panel")],
        ]
    )


def _format_dt(value) -> str:
    if not value:
        return "-"
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _test_edit_keyboard(test_number: int, is_active: bool) -> InlineKeyboardMarkup:
    status = "✅ Активен" if is_active else "⛔ Отключен"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Статус: {status}", callback_data="admin_test_toggle")],
            [InlineKeyboardButton(text="💾 Сохранить", callback_data="admin_test_save")],
            [InlineKeyboardButton(text="❌ Отменить изменения", callback_data="admin_test_cancel")],
            [InlineKeyboardButton(text="⬅️ К списку тестов", callback_data="admin_edit_test")],
        ]
    )


def _tests_select_keyboard() -> InlineKeyboardMarkup:
    tests = fetch_test_numbers(include_inactive=True)
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for number in tests:
        row.append(InlineKeyboardButton(text=f"TEST{number}", callback_data=f"admin_test_pick:{number}"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="admin_back_panel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# /admin и /admin<telegram_id> для каждого ID из SUPER_ADMIN_IDS (.env).
# Доступ в любом случае проверяется по ID внутри обработчика.
@router.message(Command("admin", *(f"admin{admin_id}" for admin_id in SUPER_ADMIN_IDS)))
async def admin_panel(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        return

    await message.answer(_admin_panel_text(), reply_markup=_admin_main_keyboard())


@router.callback_query(F.data == "admin_back_panel")
async def admin_back_panel(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await callback.message.answer(_admin_panel_text(), reply_markup=_admin_main_keyboard())


@router.callback_query(F.data == "admin_section:general")
async def admin_section_general(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer(
        "⚙️ <b>Общие настройки</b>\n\nЗдесь находятся глобальные переключатели бота.",
        reply_markup=_admin_general_keyboard(),
    )


@router.callback_query(F.data == "admin_section:ai")
async def admin_section_ai(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer(
        "🤖 <b>AI и попытки</b>\n\n"
        "Настрой Gemini, значение по умолчанию и лимиты для пользователей.",
        reply_markup=_admin_ai_keyboard(),
    )


@router.callback_query(F.data == "admin_section:content")
async def admin_section_content(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer(
        "🖼 <b>Контент и контакты</b>\n\n"
        "Сначала выбери раздел, затем конкретное действие: текст, фото или предпросмотр.",
        reply_markup=_admin_content_keyboard(),
    )


@router.callback_query(F.data.startswith("admin_content:"))
async def admin_content_entry(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    entity = callback.data.split(":", 1)[1]
    if entity == "greeting":
        title = "👋 <b>Личный кабинет / приветствие</b>"
    else:
        title = "ℹ️ <b>Блок О НАС</b>"

    await callback.message.answer(title, reply_markup=_admin_entity_keyboard(entity))


@router.callback_query(F.data == "admin_users")
async def admin_users(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()

    data = list_user_presence(page=0, page_size=USERS_PAGE_SIZE)
    items = data["items"]
    text = (
        "👥 <b>Пользователи и состояния</b>\n"
        f"Всего: <b>{data['total']}</b>\n"
        "Выбери пользователя для деталей"
    )
    await callback.message.answer(
        text,
        reply_markup=_users_page_keyboard(data["page"], data["total_pages"], items),
    )


@router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_entry(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    await callback.answer()
    await callback.message.answer(
        "📣 <b>Рассылка</b>\n\nВыберите действие:",
        reply_markup=_admin_broadcast_keyboard(),
    )


@router.callback_query(F.data == "admin_broadcast_all")
async def admin_broadcast_all_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await state.set_state(AdminFlow.waiting_broadcast_all_text)
    await callback.message.answer(
        "Отправьте текст рассылки для <b>всех</b> пользователей.\n\n"
        "Для отмены нажмите «❌ Отмена».",
        reply_markup=_admin_broadcast_keyboard(),
    )


@router.callback_query(F.data == "admin_broadcast_user")
async def admin_broadcast_user_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await state.set_state(AdminFlow.waiting_broadcast_user_id)
    await callback.message.answer(
        "Введите Telegram ID получателя (только число).\n\n"
        "Для отмены нажмите «❌ Отмена».",
        reply_markup=_admin_broadcast_keyboard(),
    )


@router.callback_query(F.data == "admin_broadcast_cancel")
async def admin_broadcast_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    await callback.answer("Отменено")
    await callback.message.answer(_admin_panel_text(), reply_markup=_admin_main_keyboard())


@router.message(StateFilter(AdminFlow.waiting_broadcast_user_id))
async def admin_broadcast_user_take_id(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    payload = (message.text or "").strip()
    if not payload.isdigit():
        await message.answer("ID должен быть числом")
        return

    target_id = int(payload)
    await state.update_data(broadcast_target_id=target_id)
    await state.set_state(AdminFlow.waiting_broadcast_user_text)
    await message.answer(
        f"Введите текст рассылки для пользователя <b>{target_id}</b>.",
        reply_markup=_admin_broadcast_keyboard(),
    )


@router.message(StateFilter(AdminFlow.waiting_broadcast_user_text))
async def admin_broadcast_send_single(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer("Текст не может быть пустым")
        return

    data = await state.get_data()
    target_id = int(data.get("broadcast_target_id", 0))
    if target_id <= 0:
        await state.clear()
        await message.answer("Не найден ID получателя. Запустите рассылку заново.")
        return

    try:
        await message.bot.send_message(target_id, text)
    except (TelegramForbiddenError, TelegramBadRequest):
        await message.answer(
            f"❌ Не удалось отправить пользователю <b>{target_id}</b> (бот заблокирован или ID неверный)."
        )
        return

    await state.clear()
    await message.answer(
        f"✅ Сообщение отправлено пользователю <b>{target_id}</b>",
        reply_markup=_admin_main_keyboard(),
    )


@router.message(StateFilter(AdminFlow.waiting_broadcast_all_text))
async def admin_broadcast_send_all(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer("Текст не может быть пустым")
        return

    user_ids = list_all_known_user_ids()
    if not user_ids:
        await state.clear()
        await message.answer("Нет пользователей для рассылки", reply_markup=_admin_main_keyboard())
        return

    ok_count = 0
    fail_count = 0

    for user_id in user_ids:
        try:
            await message.bot.send_message(user_id, text)
            ok_count += 1
        except (TelegramForbiddenError, TelegramBadRequest):
            fail_count += 1

    await state.clear()
    await message.answer(
        "✅ Рассылка завершена\n"
        f"• Отправлено: <b>{ok_count}</b>\n"
        f"• Не доставлено: <b>{fail_count}</b>\n"
        f"• Всего в базе: <b>{len(user_ids)}</b>",
        reply_markup=_admin_main_keyboard(),
    )


@router.callback_query(F.data.startswith("admin_users_page:"))
async def admin_users_page(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    page = int(callback.data.split(":")[1])
    data = list_user_presence(page=page, page_size=USERS_PAGE_SIZE)
    text = (
        "👥 <b>Пользователи и состояния</b>\n"
        f"Всего: <b>{data['total']}</b>\n"
        "Выбери пользователя для деталей"
    )
    if callback.message:
        try:
            await callback.message.edit_text(
                text,
                reply_markup=_users_page_keyboard(data["page"], data["total_pages"], data["items"]),
            )
            return
        except Exception:
            pass

    await callback.message.answer(
        text,
        reply_markup=_users_page_keyboard(data["page"], data["total_pages"], data["items"]),
    )


@router.callback_query(F.data == "admin_users_page_noop")
async def admin_users_page_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data.startswith("admin_user:"))
async def admin_user_detail(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()

    _, user_id_str, page_str = callback.data.split(":")
    user_id = int(user_id_str)
    page = int(page_str)
    details = get_user_presence_details(user_id)
    if not details:
        await callback.message.answer("Пользователь не найден в журнале активности")
        return

    username = f"@{details['username']}" if details.get("username") else "без username"
    safe_username = escape(username)
    safe_full_name = escape(details.get("full_name") or "-")
    safe_role = escape(details["role"])
    safe_state = escape(details["current_state"])
    safe_action = escape(details["last_action"])
    safe_last_seen = escape(_format_dt(details["last_seen_at"]))
    text = (
        "👤 <b>Карточка пользователя</b>\n\n"
        f"ID: <b>{details['user_id']}</b>\n"
        f"Username: <b>{safe_username}</b>\n"
        f"Имя: <b>{safe_full_name}</b>\n"
        f"Роль: <b>{safe_role}</b>\n"
        f"FSM state: <b>{safe_state}</b>\n"
        f"Последнее действие: <b>{safe_action}</b>\n"
        f"Последняя активность: <b>{safe_last_seen}</b>\n\n"
        "<b>Настройки</b>\n"
        f"• Тесты по порядку: <b>{'ON' if details['ordered_mode'] else 'OFF'}</b>\n"
        f"• Авто-следующий: <b>{'ON' if details['exam_auto_next'] else 'OFF'}</b>\n"
        f"• AI доступ (точечно): <b>{'ON' if details['ai_access'] else 'OFF'}</b>\n\n"
        f"• AI лимит: <b>{details['ai_quota']}</b>\n\n"
        "<b>Экзамены</b>\n"
        f"• Попыток: <b>{details['attempts_count']}</b>\n"
        f"• Успешных: <b>{details['passed_count']}</b>"
    )
    await callback.message.answer(text, reply_markup=_user_detail_keyboard(page))


@router.callback_query(F.data == "admin_toggle_shuffle")
async def toggle_global_shuffle(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    current = get_global_shuffle_enabled()
    new_value = not current
    set_global_shuffle_enabled(new_value)

    await callback.answer("Обновлено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=_admin_general_keyboard())


@router.callback_query(F.data == "admin_toggle_gemini")
async def toggle_gemini(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    settings = get_gemini_settings()
    new_value = not settings["enabled"]
    set_gemini_enabled(new_value)
    await callback.answer("Обновлено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=_admin_ai_keyboard())


@router.callback_query(F.data == "admin_toggle_gemini_per_user")
async def toggle_gemini_per_user(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    settings = get_gemini_settings()
    new_value = not bool(settings.get("per_user_mode"))
    set_gemini_per_user_mode(new_value)
    await callback.answer("Обновлено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=_admin_ai_keyboard())


@router.callback_query(F.data == "admin_set_default_ai_quota")
async def admin_set_default_ai_quota_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_default_ai_quota()
    await state.set_state(AdminFlow.waiting_default_ai_quota)
    await callback.message.answer(
        "Отправьте новое значение AI попыток по умолчанию в диапазоне 0..999.\n\n"
        f"Текущее значение: {current}"
    )


@router.message(StateFilter(AdminFlow.waiting_default_ai_quota))
async def admin_save_default_ai_quota(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    payload = (message.text or "").strip()
    try:
        amount = int(payload)
    except ValueError:
        await message.answer("Введите число в диапазоне 0..999")
        return

    if amount < 0 or amount > 999:
        await message.answer("Значение должно быть в диапазоне 0..999")
        return

    saved = set_default_ai_quota(amount)
    await state.clear()
    await message.answer(
        f"✅ Значение по умолчанию сохранено: {saved}",
        reply_markup=_admin_ai_keyboard(),
    )


@router.callback_query(F.data == "admin_reset_ai_quota_all")
async def admin_reset_ai_quota_all(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    reset_value = reset_all_user_ai_quota_to_default()
    await callback.answer("Сброшено")
    await callback.message.answer(
        f"♻️ Всем пользователям установлено значение по умолчанию: {reset_value}",
        reply_markup=_admin_ai_keyboard(),
    )


@router.callback_query(F.data == "admin_set_duel_win_reward")
async def admin_set_duel_win_reward_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_duel_win_reward_quota()
    await state.set_state(AdminFlow.waiting_duel_win_reward)
    await callback.message.answer(
        "Отправьте количество AI-генераций, которое получит победитель 1v1 (0..999).\n\n"
        f"Текущее значение: {current}"
    )


@router.message(StateFilter(AdminFlow.waiting_duel_win_reward))
async def admin_save_duel_win_reward(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    payload = (message.text or "").strip()
    try:
        amount = int(payload)
    except ValueError:
        await message.answer("Введите число в диапазоне 0..999")
        return

    if amount < 0 or amount > 999:
        await message.answer("Значение должно быть в диапазоне 0..999")
        return

    saved = set_duel_win_reward_quota(amount)
    await state.clear()
    await message.answer(
        f"✅ Награда победителю 1v1 сохранена: {saved}",
        reply_markup=_admin_ai_keyboard(),
    )


@router.callback_query(F.data == "admin_set_gemini_key")
async def admin_set_gemini_key(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await state.set_state(AdminFlow.waiting_gemini_api_key)
    await callback.message.answer("Отправьте Gemini API Key (одной строкой)")


@router.message(StateFilter(AdminFlow.waiting_gemini_api_key))
async def admin_save_gemini_key(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    key = (message.text or "").strip()
    if not key:
        await message.answer("API key не может быть пустым")
        return

    set_gemini_api_key(key)
    await state.clear()
    await message.answer("✅ Gemini API key сохранён")


@router.callback_query(F.data == "admin_set_gemini_model")
async def admin_set_gemini_model(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_gemini_settings()["model"]
    await state.set_state(AdminFlow.waiting_gemini_model)
    await callback.message.answer(f"Отправьте название модели Gemini\nТекущая: {current}")


@router.callback_query(F.data == "admin_set_ai_quota")
async def admin_set_ai_quota_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await state.set_state(AdminFlow.waiting_ai_quota)
    await callback.message.answer(
        "Отправьте команду для конкретного пользователя:\n"
        "• &lt;telegram_id&gt; +N — добавить попытки\n"
        "• &lt;telegram_id&gt; -N — снять попытки\n"
        "• &lt;telegram_id&gt; =N — установить точное значение\n\n"
        "Примеры:\n"
        "123456789 +5\n"
        "123456789 -2\n"
        "123456789 =20"
    )


@router.message(StateFilter(AdminFlow.waiting_ai_quota))
async def admin_save_ai_quota(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("Формат: &lt;telegram_id&gt; &lt;+N|-N|=N&gt;")
        return

    try:
        target_id = int(parts[0])
    except ValueError:
        await message.answer("telegram_id должен быть числом")
        return

    operation = parts[1].strip()
    if not operation:
        await message.answer("Укажите операцию: +N, -N или =N")
        return

    if operation[0] not in {"+", "-", "="}:
        operation = f"={operation}"

    sign = operation[0]
    value_raw = operation[1:].strip()
    try:
        value = int(value_raw)
    except ValueError:
        await message.answer("После знака должно быть число")
        return

    if value < 0 or value > 999:
        await message.answer("Число должно быть в диапазоне 0..999")
        return

    if sign == "+":
        saved = change_user_ai_quota(target_id, value)
        action_text = f"увеличены на {value}"
    elif sign == "-":
        saved = change_user_ai_quota(target_id, -value)
        action_text = f"уменьшены на {value}"
    else:
        saved = set_user_ai_quota(target_id, value)
        action_text = f"установлены в {value}"

    await state.clear()
    await message.answer(
        f"✅ AI попытки для {target_id} {action_text}.\nТекущий остаток: {saved}",
        reply_markup=_admin_ai_keyboard(),
    )


@router.message(Command("ai_quota"))
async def admin_set_ai_quota_command(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Формат: /ai_quota &lt;telegram_id&gt; &lt;лимит 0..999&gt;")
        return

    try:
        target_id = int(parts[1])
        amount = int(parts[2])
    except ValueError:
        await message.answer("ID и лимит должны быть числами")
        return

    if amount < 0 or amount > 999:
        await message.answer("Лимит должен быть в диапазоне 0..999")
        return

    saved = set_user_ai_quota(target_id, amount)
    await message.answer(f"✅ Лимит AI для {target_id}: {saved}")


@router.message(StateFilter(AdminFlow.waiting_gemini_model))
async def admin_save_gemini_model(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    model = (message.text or "").strip()
    if not model:
        await message.answer("Модель не может быть пустой")
        return

    set_gemini_model(model)
    await state.clear()
    await message.answer("✅ Gemini модель сохранена")


@router.message(Command("ai_access"))
async def admin_set_ai_access(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        return

    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Формат: /ai_access &lt;telegram_id&gt; &lt;on|off&gt;")
        return

    try:
        target_id = int(parts[1])
    except ValueError:
        await message.answer("telegram_id должен быть числом")
        return

    mode = parts[2].lower()
    if mode not in {"on", "off"}:
        await message.answer("Третий параметр: on или off")
        return

    set_user_ai_access(target_id, mode == "on")
    settings = get_gemini_settings()
    if settings["enabled"]:
        note = "Сейчас глобальный AI включен: кнопка AI доступна всем пользователям."
    elif settings.get("per_user_mode"):
        note = "Глобальный AI выключен, но точечный режим включен: доступ применен к этому пользователю."
    else:
        note = "Глобальный AI выключен и точечный режим выключен: включите 'AI доступ точечно (при OFF)'."

    await message.answer(
        f"✅ AI доступ для {target_id}: {'ON' if mode == 'on' else 'OFF'}\n{note}"
    )


@router.callback_query(F.data == "admin_edit_greeting_text")
async def admin_edit_greeting_text(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_greeting_settings()["text"]
    await state.set_state(AdminFlow.waiting_greeting_text)
    await callback.message.answer(
        "Отправьте новый текст приветствия одним сообщением.\n\n"
        f"Текущий текст:\n{current}"
    )


@router.message(StateFilter(AdminFlow.waiting_greeting_text))
async def admin_save_greeting_text(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    new_text = (message.text or "").strip()
    if not new_text:
        await message.answer("Текст не может быть пустым")
        return

    set_greeting_text(new_text)
    await state.clear()
    await message.answer("✅ Приветствие обновлено")


@router.callback_query(F.data == "admin_edit_greeting_photo")
async def admin_edit_greeting_photo(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current_photo = get_greeting_settings()["photo"]
    await state.set_state(AdminFlow.waiting_greeting_photo)
    await callback.message.answer(
        "Отправьте новую фото-обложку для приветствия (прямо фото в чат)\n"
        "или отправьте URL картинки (http/https).\n"
        "Отправьте OFF, чтобы убрать фото.\n\n"
        f"Текущее фото: {current_photo or 'не задано'}"
    )


@router.callback_query(F.data == "admin_preview_greeting")
async def admin_preview_greeting(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer("👀 Предпросмотр текущего приветствия:")
    await send_main_menu(callback.message)


@router.callback_query(F.data == "admin_edit_about_text")
async def admin_edit_about_text(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_about_settings()["text"] or "(пусто)"
    await state.set_state(AdminFlow.waiting_about_text)
    await callback.message.answer(
        "Отправьте новый текст блока О НАС одним сообщением.\n\n"
        f"Текущий текст:\n{current}"
    )


@router.message(StateFilter(AdminFlow.waiting_about_text))
async def admin_save_about_text(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    new_text = (message.text or "").strip()
    if not new_text:
        await message.answer("Текст не может быть пустым")
        return

    set_about_text(new_text)
    await state.clear()
    await message.answer("✅ Блок О НАС обновлен")


@router.callback_query(F.data == "admin_edit_about_photo")
async def admin_edit_about_photo(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current_photo = get_about_settings()["photo"]
    await state.set_state(AdminFlow.waiting_about_photo)
    await callback.message.answer(
        "Отправьте новую фото-обложку для блока О НАС (фото в чат)\n"
        "или отправьте URL картинки (http/https).\n"
        "Отправьте OFF, чтобы убрать фото.\n\n"
        f"Текущее фото: {current_photo or 'не задано'}"
    )


@router.message(StateFilter(AdminFlow.waiting_about_photo))
async def admin_save_about_photo(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    if message.photo:
        largest = message.photo[-1]
        set_about_photo(largest.file_id)
        await state.clear()
        await message.answer("✅ Фото блока О НАС обновлено")
        return

    payload = (message.text or "").strip()
    if payload.upper() == "OFF":
        set_about_photo(None)
        await state.clear()
        await message.answer("✅ Фото блока О НАС удалено")
        return

    if not payload.startswith("http://") and not payload.startswith("https://"):
        await message.answer("Отправьте фото в чат, корректный URL (http/https) или OFF")
        return

    set_about_photo(payload)
    await state.clear()
    await message.answer("✅ Фото блока О НАС обновлено")


@router.callback_query(F.data == "admin_preview_about")
async def admin_preview_about(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    about = get_about_settings()
    text = about["text"] or "ℹ️ О НАС\n(текст не задан)"
    await callback.message.answer("👀 Предпросмотр блока О НАС:")
    if about.get("photo"):
        await callback.message.answer_photo(photo=about["photo"], caption=text)
    else:
        await callback.message.answer(text)


@router.callback_query(F.data == "admin_set_developer")
async def admin_set_developer_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    current = get_developer_contact()
    current_text = (
        f"@{current['username']}" if current.get("username") else (str(current.get("user_id")) if current.get("user_id") else "не задан")
    )
    await state.set_state(AdminFlow.waiting_developer_contact)
    await callback.message.answer(
        "Отправьте контакт разработчика:\n"
        "• telegram_id супер-админа (число)\n"
        "• или @username\n"
        "• OFF — очистить\n\n"
        f"Текущее значение: {current_text}"
    )


@router.message(StateFilter(AdminFlow.waiting_developer_contact))
async def admin_save_developer_contact(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    payload = (message.text or "").strip()
    if not payload:
        await message.answer("Значение не может быть пустым")
        return

    if payload.upper() == "OFF":
        set_developer_contact(user_id=None, username=None)
        await state.clear()
        await message.answer("✅ Контакт разработчика очищен")
        return

    if payload.startswith("@"):
        set_developer_contact(user_id=None, username=payload)
        await state.clear()
        await message.answer(f"✅ Контакт разработчика сохранен: {payload}")
        return

    try:
        dev_id = int(payload)
    except ValueError:
        await message.answer("Введите число (telegram_id), @username или OFF")
        return

    if dev_id not in SUPER_ADMIN_IDS:
        await message.answer("Укажите ID из списка SUPER_ADMIN_IDS")
        return

    set_developer_contact(user_id=dev_id, username=None)
    await state.clear()
    await message.answer(f"✅ Контакт разработчика сохранен: {dev_id}")


@router.message(StateFilter(AdminFlow.waiting_greeting_photo))
async def admin_save_greeting_photo(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        await state.clear()
        return

    # 1) Если админ прислал фото в чат — сохраняем file_id (самый надежный способ)
    if message.photo:
        largest = message.photo[-1]
        set_greeting_photo(largest.file_id)
        await state.clear()
        await message.answer("✅ Фото приветствия обновлено (из чата)")
        return

    payload = (message.text or "").strip()
    if payload.upper() == "OFF":
        set_greeting_photo(None)
        await state.clear()
        await message.answer("✅ Фото приветствия удалено")
        return

    # 2) Текстом принимаем только URL http/https
    if not payload.startswith("http://") and not payload.startswith("https://"):
        await message.answer("Отправьте фото в чат, корректный URL (http/https) или OFF")
        return

    set_greeting_photo(payload)
    await state.clear()
    await message.answer("✅ Фото приветствия обновлено")


@router.callback_query(F.data == "admin_edit_test")
async def admin_edit_test(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer("Выберите тест для редактирования:", reply_markup=_tests_select_keyboard())


@router.callback_query(F.data.startswith("admin_test_pick:"))
async def admin_test_pick(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer()
    test_number = int(callback.data.split(":")[1])
    current = get_test_active_status(test_number)
    PENDING_TEST_EDIT[callback.from_user.id] = {
        "test_number": test_number,
        "original": current,
        "new": current,
    }

    await callback.message.answer(
        f"Редактирование TEST{test_number}\n"
        f"Текущий статус: {'Активен' if current else 'Отключен'}",
        reply_markup=_test_edit_keyboard(test_number, current),
    )


@router.callback_query(F.data == "admin_test_toggle")
async def admin_test_toggle(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    pending = PENDING_TEST_EDIT.get(callback.from_user.id)
    if not pending:
        await callback.answer("Сначала выберите тест", show_alert=True)
        return

    pending["new"] = not pending["new"]
    await callback.answer("Изменено")
    await callback.message.edit_reply_markup(
        reply_markup=_test_edit_keyboard(pending["test_number"], pending["new"])
    )


@router.callback_query(F.data == "admin_test_save")
async def admin_test_save(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    pending = PENDING_TEST_EDIT.get(callback.from_user.id)
    if not pending:
        await callback.answer("Нет данных для сохранения", show_alert=True)
        return

    set_test_active_status(pending["test_number"], pending["new"])
    await callback.answer("Сохранено")
    await callback.message.answer(
        f"✅ TEST{pending['test_number']} сохранен. Новый статус: {'Активен' if pending['new'] else 'Отключен'}"
    )
    PENDING_TEST_EDIT.pop(callback.from_user.id, None)


@router.callback_query(F.data == "admin_test_cancel")
async def admin_test_cancel(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    pending = PENDING_TEST_EDIT.pop(callback.from_user.id, None)
    await callback.answer("Отменено")
    if pending:
        await callback.message.answer(f"❎ Изменения TEST{pending['test_number']} отменены")


@router.callback_query(F.data == "admin_ai_history")
async def admin_ai_history_menu(callback: CallbackQuery) -> None:
    """Меню для просмотра истории AI генераций"""
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()
    
    text = (
        "📋 <b>История AI генераций</b>\n\n"
        "Выберите опцию:\n"
        "• Поиск по пользователю\n"
        "• Статистика"
    )
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Поиск по пользователю", callback_data="admin_history_search")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_history_stats")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_back_panel")],
    ])
    
    if callback.message:
        try:
            await callback.message.edit_text(text=text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            await callback.message.answer(text=text, reply_markup=keyboard, parse_mode="HTML")


@router.callback_query(F.data == "admin_history_search")
async def admin_history_search_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    """Запросить user_id для поиска"""
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()
    await state.set_state(AdminFlow.waiting_for_user_id_search)
    
    if callback.message:
        await callback.message.answer(
            "🔍 Введите <code>telegram_id</code> пользователя:\n\n"
            "Формат: <code>123456789</code>",
            parse_mode="HTML"
        )


@router.message(AdminFlow.waiting_for_user_id_search)
async def admin_history_show_user(message: Message, state: FSMContext) -> None:
    """Показать историю для пользователя"""
    await state.clear()
    if not _is_admin(message.from_user.id):
        await message.answer("Нет доступа")
        return
    
    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите корректный telegram_id")
        return
    
    from utils.db import get_all_user_ai_generations
    
    history = get_all_user_ai_generations(user_id, limit=50)
    
    if not history:
        await message.answer(f"❌ История не найдена для пользователя {user_id}")
        return
    
    # Build text
    text = f"📋 <b>История пользователя {user_id}</b>\n\n"
    
    for i, record in enumerate(history, 1):
        q_id = record['question_id']
        gen_date = record['generated_at'].strftime("%d.%m %H:%M") if record['generated_at'] else "—"
        down_status = "✅ Скачан" if record['downloaded'] else "⏳ Не скачан"
        
        text += f"{i}. Вопрос #{q_id} | {gen_date} | {down_status}\n"
    
    text += f"\n<i>Всего: {len(history)} генераций</i>"
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_ai_history")],
    ])
    
    await message.answer(text, reply_markup=keyboard, parse_mode="HTML")


@router.callback_query(F.data == "admin_history_stats")
async def admin_history_stats(callback: CallbackQuery) -> None:
    """Показать статистику"""
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await callback.answer()
    
    from utils.db import get_connection
    
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                # Total generations
                cur.execute("SELECT COUNT(*) FROM ai_generation_history")
                total = cur.fetchone()[0]
                
                # Downloaded
                cur.execute("SELECT COUNT(*) FROM ai_generation_history WHERE downloaded = true")
                downloaded = cur.fetchone()[0]
                
                # Users count
                cur.execute("SELECT COUNT(DISTINCT user_id) FROM ai_generation_history")
                users_count = cur.fetchone()[0]
                
                # Most popular question
                cur.execute("""
                    SELECT question_id, COUNT(*) as cnt 
                    FROM ai_generation_history 
                    GROUP BY question_id 
                    ORDER BY cnt DESC 
                    LIMIT 1
                """)
                popular = cur.fetchone()
    except Exception as e:
        await callback.answer(f"Ошибка: {str(e)[:50]}", show_alert=True)
        return
    
    text = (
        "📊 <b>Статистика AI генераций</b>\n\n"
        f"📈 Всего генераций: <b>{total}</b>\n"
        f"✅ Скачано: <b>{downloaded}</b> ({round(downloaded/total*100, 1) if total else 0}%)\n"
        f"👥 Уникальных пользователей: <b>{users_count}</b>\n"
    )
    
    if popular:
        text += f"🔥 Самый популярный вопрос: <b>#{popular[0]}</b> ({popular[1]} раз)"
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_ai_history")],
    ])
    
    if callback.message:
        try:
            await callback.message.edit_text(text=text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            await callback.message.answer(text=text, reply_markup=keyboard, parse_mode="HTML")


@router.callback_query(F.data == "admin_back_main")
async def admin_back_main(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await send_main_menu(callback.message)
