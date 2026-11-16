from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from contextlib import suppress
import asyncio
import time

from config import SUPER_ADMIN_IDS
from utils.db import (
    consume_user_ai_quota,
    get_cached_ai_advice,
    fetch_question_by_id,
    fetch_random_question,
    get_auto_ai_after_wrong_enabled,
    get_gemini_settings,
    get_user_language,
    get_user_ai_access,
    get_user_ai_quota,
    save_ai_advice,
    record_ai_generation,
    mark_ai_as_downloaded,
    check_ai_generation_exists,
)
from utils.gemini import ask_gemini_advice, format_advice_html, format_advice_plain
from utils.i18n import tr
from utils.ui import send_main_menu

router = Router()

RANDOM_MODE_TEXT = "🎲 Պատահական հարցեր"

# Простое хранение истории случайных вопросов по пользователю
RANDOM_SESSIONS: dict[int, dict] = {}
AI_PREPARE_MIN_SECONDS = 0.8
AI_FINALIZING_MIN_SECONDS = 0.9
SETTINGS_CACHE_TTL_SECONDS = 15.0
USER_CACHE_TTL_SECONDS = 20.0

NUM_EMOJI = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


_SETTINGS_CACHE: dict[str, tuple[float, dict]] = {}
_USER_AI_CACHE: dict[int, tuple[float, bool]] = {}


async def _safe_delete_message(message: Message | None) -> None:
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


async def _cached_gemini_settings() -> dict:
    now = time.monotonic()
    cached = _SETTINGS_CACHE.get("gemini")
    if cached and now - cached[0] < SETTINGS_CACHE_TTL_SECONDS:
        return cached[1]

    settings = await asyncio.to_thread(get_gemini_settings)
    _SETTINGS_CACHE["gemini"] = (now, settings)
    return settings


async def _cached_user_can_use_ai(user_id: int) -> bool:
    now = time.monotonic()
    cached = _USER_AI_CACHE.get(user_id)
    if cached and now - cached[0] < USER_CACHE_TTL_SECONDS:
        return cached[1]

    settings = await _cached_gemini_settings()
    if settings["enabled"]:
        has_access = True
    elif settings.get("per_user_mode"):
        has_access = user_id in SUPER_ADMIN_IDS or await asyncio.to_thread(get_user_ai_access, user_id)
    else:
        has_access = False

    can_use = has_access and await asyncio.to_thread(get_user_ai_quota, user_id) > 0
    _USER_AI_CACHE[user_id] = (now, can_use)
    return can_use


def _invalidate_user_ai_cache(user_id: int) -> None:
    _USER_AI_CACHE.pop(user_id, None)


def _format_ai_answer(advice: str, title: str = "🤖 AI խորհուրդ") -> str:
    return (
        f"{title}\n"
        "━━━━━━━━━━━━\n"
        f"{format_advice_html(advice)}\n"
        "━━━━━━━━━━━━\n"
        "⬇️ Կարող ես անցնել հաջորդ հարցին"
    )


def _build_ai_message_text(question: dict, advice: str) -> str:
    return (
        f"<b>📘 Test {question['test']}</b>\n"
        f"<b>❓ Հարց</b>\n{question['question']}\n"
        "────────────\n"
        "<b>🤖 AI օգնական</b>\n"
        f"{format_advice_html(advice)}"
    )


def _build_ai_loading_text(question: dict, status_line: str) -> str:
    return (
        f"<b>📘 Test {question['test']}</b>\n"
        f"<b>❓ Հարց</b>\n{question['question']}\n"
        "────────────\n"
        "<b>🤖 AI օգնական</b>\n"
        f"{status_line}"
    )


def _get_ai_phase_text(phase: str) -> str:
    phase_map = {
        "prepare": "✨ Մի վայրկյան, սկսում եմ",
        "waiting_model": "🤖 Աշխատում եմ քո հարցի վրա",
        "finalizing": "✅ Գրեթե պատրաստ է",
    }
    return phase_map.get(phase, phase_map["prepare"])


def _build_ai_status_line(phase: str, tick: int) -> str:
    phase_text = _get_ai_phase_text(phase)
    spins = ["◜", "◠", "◝", "◞", "◡", "◟"]
    spin = spins[tick % len(spins)]

    if phase == "prepare":
        bar = "▰▱▱"
    elif phase == "finalizing":
        bar = "▰▰▰"
    else:
        pulse = ["▰▱▱", "▰▰▱", "▰▰▰", "▰▰▱"]
        bar = pulse[tick % len(pulse)]

    return f"{spin} {phase_text}\n{bar}"


async def _animate_ai_loading(callback: CallbackQuery, question: dict, loading_state: dict[str, str]) -> asyncio.Task:
    async def _runner() -> None:
        tick = 0
        while True:
            phase = loading_state.get("phase", "prepare")
            status_line = _build_ai_status_line(phase, tick)
            text = _build_ai_loading_text(question, status_line)
            try:
                if callback.message and callback.message.photo:
                    await callback.message.edit_caption(caption=text, reply_markup=None)
                elif callback.message:
                    await callback.message.edit_text(text=text, reply_markup=None)
            except Exception:
                pass
            tick += 1
            await asyncio.sleep(1.15)

    task = asyncio.create_task(_runner())
    return task


def _num_icon(index: int) -> str:
    if 0 <= index < len(NUM_EMOJI):
        return NUM_EMOJI[index]
    return f"{index + 1}."


def _build_language_picker_keyboard(lang: str) -> InlineKeyboardMarkup:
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


def _build_question_text(question: dict, selected: int | None = None) -> str:
    lines: list[str] = []

    if selected is not None:
        if selected == question["correct"]:
            lines.append("✅ <b>Ճիշտ պատասխան</b>")
        else:
            lines.append("❌ <b>Սխալ պատասխան</b>")
        lines.append("")

    lines.append(f"<b>📘 Test {question['test']}</b>")
    lines.append("<b>❓ Հարց</b>")
    lines.append(question["question"])
    lines.append("────────────")
    lines.append("<b>Պատասխանների տարբերակներ</b>")
    lines.append("")

    for i, answer in enumerate(question["answers"]):
        icon = _num_icon(i)
        if selected is None:
            lines.append(f"{icon} {answer}")
        else:
            if i == question["correct"]:
                marker = "🟢"
            elif i == selected:
                marker = "🔴"
            else:
                marker = "⚪"
            lines.append(f"{icon} {marker} {answer}")

    return "\n".join(lines)


def _build_nav_row(index: int) -> list[InlineKeyboardButton]:
    return [
        InlineKeyboardButton(text="⬅️ Նախորդ", callback_data="rnd_prev"),
        InlineKeyboardButton(text="➡️ Հաջորդ", callback_data="rnd_next"),
        InlineKeyboardButton(text="🏠 Ելք", callback_data="rnd_exit"),
    ]


def build_answers_keyboard(question: dict, index: int, show_ai_button: bool = False) -> InlineKeyboardMarkup:
    # Компактные красивые кнопки-номера, полный текст вариантов уже в сообщении
    answer_buttons = [
        InlineKeyboardButton(text=_num_icon(i), callback_data=f"rnd:{question['id']}:{i}")
        for i, _ in enumerate(question["answers"])
    ]

    rows: list[list[InlineKeyboardButton]] = []
    chunk = 4
    for i in range(0, len(answer_buttons), chunk):
        rows.append(answer_buttons[i : i + chunk])

    rows.append(_build_nav_row(index))

    if show_ai_button:
        rows.append([InlineKeyboardButton(text="🤖 AI Ասիստենտ", callback_data=f"rnd_advice:{question['id']}")])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_result_keyboard(
    index: int,
    show_ai_button: bool = False,
    ai_callback_data: str | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if show_ai_button and ai_callback_data:
        rows.append([InlineKeyboardButton(text="🤖 AI խորհուրդ", callback_data=ai_callback_data)])
    rows.append(_build_nav_row(index))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_ai_restore_keyboard(question_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📥 Ներբերնել պատասխանը", callback_data=f"rnd_dl:{question_id}")],
            [InlineKeyboardButton(text="✍️ Պատասխանել հարցին", callback_data=f"rnd_back_q:{question_id}")],
        ]
    )


def _get_or_create_session(user_id: int) -> dict:
    session = RANDOM_SESSIONS.get(user_id)
    if not session:
        session = {"order": [], "index": -1, "wrong_answer_ids": set()}
        RANDOM_SESSIONS[user_id] = session
    else:
        session.setdefault("wrong_answer_ids", set())
    return session


def _ensure_new_question_in_session(session: dict) -> dict | None:
    used_ids = set(session["order"])
    question = None

    for _ in range(10):
        candidate = fetch_random_question()
        if not candidate:
            return None
        if candidate["id"] not in used_ids:
            question = candidate
            break

    if question is None:
        question = fetch_random_question()
        if not question:
            return None

    session["order"].append(question["id"])
    session["index"] = len(session["order"]) - 1
    return question


def _can_use_ai(user_id: int) -> bool:
    settings = get_gemini_settings()
    if settings["enabled"]:
        has_access = True
    elif settings.get("per_user_mode"):
        has_access = user_id in SUPER_ADMIN_IDS or get_user_ai_access(user_id)
    else:
        has_access = False

    if not has_access:
        return False
    return get_user_ai_quota(user_id) > 0


async def _send_question(target: Message, question: dict, index: int, user_id: int | None = None) -> None:
    text = _build_question_text(question)
    uid = user_id or (target.from_user.id if target.from_user else None)
    show_ai = await _cached_user_can_use_ai(uid) if uid else False
    keyboard = build_answers_keyboard(question, index, show_ai_button=show_ai)
    if question.get("image"):
        await target.answer_photo(photo=question["image"], caption=text, reply_markup=keyboard)
    else:
        await target.answer(text, reply_markup=keyboard)


async def _edit_question_message(callback: CallbackQuery, question: dict, index: int, selected: int | None = None) -> None:
    text = _build_question_text(question, selected=selected)
    uid = callback.from_user.id if callback.from_user else None
    show_ai = await _cached_user_can_use_ai(uid) if uid else False
    keyboard: InlineKeyboardMarkup
    if selected is None:
        keyboard = build_answers_keyboard(question, index, show_ai_button=show_ai)
    else:
        settings = await _cached_gemini_settings()
        show_ai_after_wrong = (
            selected != question["correct"]
            and await asyncio.to_thread(get_auto_ai_after_wrong_enabled)
            and bool(uid)
            and await _cached_user_can_use_ai(uid)
            and bool(settings.get("api_key"))
        )
        ai_callback_data = f"rnd_wrong_ai:{question['id']}" if show_ai_after_wrong else None
        keyboard = build_result_keyboard(index, show_ai_button=show_ai_after_wrong, ai_callback_data=ai_callback_data)

    if not callback.message:
        return

    need_photo = bool(question.get("image"))
    has_photo = bool(callback.message.photo)

    # Для перехода к другому вопросу стараемся редактировать текущее сообщение,
    # чтобы не засорять чат.
    if selected is None:
        try:
            # ВАЖНО: если новый вопрос с картинкой, всегда отправляем новое сообщение,
            # иначе Telegram оставляет старое фото при edit_caption и картинка может быть неактуальной.
            if need_photo:
                await _safe_delete_message(callback.message)
                await callback.message.answer_photo(photo=question["image"], caption=text, reply_markup=keyboard)
            else:
                if has_photo:
                    await _safe_delete_message(callback.message)
                    await callback.message.answer(text, reply_markup=keyboard)
                else:
                    await callback.message.edit_text(text=text, reply_markup=keyboard)
            return
        except Exception:
            pass

        try:
            await _safe_delete_message(callback.message)
        except Exception:
            pass

        if need_photo:
            await callback.message.answer_photo(
                photo=question["image"],
                caption=text,
                reply_markup=keyboard,
            )
        else:
            await callback.message.answer(text, reply_markup=keyboard)
        return

    # Telegram не умеет менять тип сообщения text <-> photo через edit_*.
    # Если тип отличается, отправляем новое сообщение и у старого убираем inline-кнопки.
    if need_photo != has_photo:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        if need_photo:
            await callback.message.answer_photo(
                photo=question["image"],
                caption=text,
                reply_markup=keyboard,
            )
        else:
            await callback.message.answer(text, reply_markup=keyboard)
        return

    try:
        if has_photo:
            await callback.message.edit_caption(caption=text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text=text, reply_markup=keyboard)
    except Exception:
        pass


async def _start_random_mode(message: Message) -> None:
    user_id = message.from_user.id
    session = {"order": [], "index": -1, "wrong_answer_ids": set()}
    RANDOM_SESSIONS[user_id] = session

    question = await asyncio.to_thread(_ensure_new_question_in_session, session)
    if not question:
        await message.answer("Բազայում հարցեր չկան։")
        return

    await _send_question(message, question, session["index"], user_id=user_id)


@router.message(F.text == RANDOM_MODE_TEXT)
async def start_random_mode_from_text(message: Message) -> None:
    await _start_random_mode(message)


@router.callback_query(F.data == "menu_random")
async def start_random_mode_from_menu(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id if callback.from_user else None
    lang = (
        await asyncio.to_thread(
            get_user_language,
            user_id,
            callback.from_user.language_code if callback.from_user else None,
        )
        if user_id
        else "hy"
    )
    if lang in {"ru", "en"}:
        await callback.answer(tr("tests_unavailable_alert", lang), show_alert=True)
        if callback.message:
            text = f"{tr('tests_unavailable', lang)}\n\n{tr('tests_switch_to_hy', lang)}"
            keyboard = _build_language_picker_keyboard(lang)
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
        return

    await callback.answer()
    if callback.message:
        session = {"order": [], "index": -1, "wrong_answer_ids": set()}
        if user_id:
            RANDOM_SESSIONS[user_id] = session
        question = await asyncio.to_thread(_ensure_new_question_in_session, session)
        if not question:
            try:
                if callback.message.photo:
                    await callback.message.edit_caption(caption="Բազայում հարցեր չկան։", reply_markup=None)
                else:
                    await callback.message.edit_text("Բազայում հարցեր չկան։", reply_markup=None)
            except Exception:
                await callback.message.answer("Բազայում հարցեր չկան։")
            return
        await _edit_question_message(callback, question, session["index"])


@router.callback_query(F.data.startswith("rnd:"))
async def handle_random_answer(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return

    _, question_id_str, selected_str = callback.data.split(":")
    question = await asyncio.to_thread(fetch_question_by_id, int(question_id_str))
    if not question:
        await callback.answer("Հարցը չգտնվեց։", show_alert=True)
        return

    user_id = callback.from_user.id
    session = _get_or_create_session(user_id)

    if question["id"] not in session["order"]:
        session["order"].append(question["id"])
        session["index"] = len(session["order"]) - 1
    else:
        session["index"] = session["order"].index(question["id"])

    selected = int(selected_str)
    is_correct = selected == question["correct"]
    wrong_set = session.setdefault("wrong_answer_ids", set())
    if is_correct:
        wrong_set.discard(question["id"])
    else:
        wrong_set.add(question["id"])
    await callback.answer("✅ Ճիշտ" if is_correct else "❌ Սխալ")

    await _edit_question_message(callback, question, session["index"], selected=selected)


@router.callback_query(F.data == "rnd_prev")
async def prev_random_question(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return

    session = _get_or_create_session(callback.from_user.id)
    if session["index"] <= 0:
        await callback.answer("Սա առաջին հարցն է")
        return

    session["index"] -= 1
    question_id = session["order"][session["index"]]
    question = await asyncio.to_thread(fetch_question_by_id, question_id)
    if not question:
        await callback.answer("Հարցը չգտնվեց։", show_alert=True)
        return

    await callback.answer()
    await _edit_question_message(callback, question, session["index"])


@router.callback_query(F.data == "rnd_next")
async def next_random_question(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return

    session = _get_or_create_session(callback.from_user.id)

    if session["index"] + 1 < len(session["order"]):
        session["index"] += 1
        question_id = session["order"][session["index"]]
        question = await asyncio.to_thread(fetch_question_by_id, question_id)
    else:
        question = await asyncio.to_thread(_ensure_new_question_in_session, session)

    if not question:
        await callback.answer("Բազայում հարցեր չկան։", show_alert=True)
        return

    await callback.answer()
    await _edit_question_message(callback, question, session["index"])


@router.callback_query(F.data.startswith("rnd_advice:"))
async def handle_random_advice(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    settings = await _cached_gemini_settings()

    if not await _cached_user_can_use_ai(user_id):
        await callback.message.answer("⛔ У вас нет доступа к AI совету")
        return

    if not settings["api_key"]:
        await callback.message.answer("⚠️ Gemini API key не настроен у администратора")
        return

    question_id_str = callback.data.split(":")[1].rstrip("]")
    question = await asyncio.to_thread(fetch_question_by_id, int(question_id_str))
    if not question:
        await callback.message.answer("Հարցը չի գտնվել")
        return

    session = _get_or_create_session(user_id)
    if question["id"] in session["order"]:
        session["index"] = session["order"].index(question["id"])
    else:
        session["order"].append(question["id"])
        session["index"] = len(session["order"]) - 1

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    advice = await asyncio.to_thread(get_cached_ai_advice, user_id, int(question["id"]))
    if not advice:
        # Check if already generated before
        existing = await asyncio.to_thread(check_ai_generation_exists, user_id, int(question["id"]))
        if existing:
            # Already generated - show notification with copy button
            filename = f"test{question.get('test', 0)}_q{question['id']}.txt"
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📋 Պատճենել ֆայլի անունը", callback_data=f"copy_filename:{filename}")]
            ])
            await callback.message.answer(
                f"ℹ️ Դուք արդեն այս հարցի համար AI խորհուրդ ստացել եք։\n\n"
                f"Փնտրեք ձեր չատում՝ ֆայլի անունով:",
                reply_markup=keyboard
            )
            return
        
        if await asyncio.to_thread(consume_user_ai_quota, user_id, 1) is None:
            await callback.message.answer("❌ Լիմիտը սպառված է։ AI խորհուրդը ժամանակավորապես անհասանելի է")
            return

        _invalidate_user_ai_cache(user_id)
        _invalidate_user_ai_cache(user_id)
        loading_state = {"phase": "prepare"}
        loading_task = await _animate_ai_loading(callback, question, loading_state)
        try:
            loading_state["phase"] = "waiting_model"
            advice = await ask_gemini_advice(
                api_key=settings["api_key"],
                model=settings["model"],
                question_text=question["question"],
                answers=question["answers"],
                correct_index=question["correct"],
            )
            loading_state["phase"] = "finalizing"
            await asyncio.sleep(0.15)
        finally:
            loading_task.cancel()
            with suppress(asyncio.CancelledError):
                await loading_task
        await asyncio.to_thread(save_ai_advice, user_id, int(question["id"]), advice, 15)

    text = _build_ai_message_text(question, advice)
    keyboard = build_ai_restore_keyboard(question["id"])
    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text=text, reply_markup=keyboard)
    except Exception:
        # fallback: если редактирование не удалось, отправляем новый компактный блок
        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("rnd_dl:"))
async def handle_random_download(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    question_id = int(callback.data.split(":")[1])
    question = await asyncio.to_thread(fetch_question_by_id, question_id)
    if not question:
        await callback.answer("Հարցը չի գտնվել", show_alert=True)
        return

    advice = await asyncio.to_thread(get_cached_ai_advice, user_id, question_id)
    if not advice:
        await callback.answer("AI պատասխանը դեռ պահվել չի", show_alert=True)
        return

    try:
        test_num = question.get('test', '-')
        q_id = question['id']
        
        # Build text content (keep original Armenian text for file)
        text_content = (
            f"Test {test_num} - Question #{q_id}\n"
            f"{'='*50}\n\n"
            f"QUESTION:\n"
            f"{question['question']}\n\n"
            f"{'='*50}\n"
            f"ANSWER OPTIONS:\n"
        )
        
        for i, ans in enumerate(question["answers"]):
            marker = "[✓]" if i == question["correct"] else "[ ]"
            text_content += f"{marker} {i + 1}) {ans}\n"
        
        text_content += (
            f"\n{'='*50}\n"
            f"AI ASSISTANT:\n"
            f"{format_advice_plain(advice)}\n"
        )
        
        # Send text file
        text_bytes = text_content.encode('utf-8')
        filename = f"test{test_num}_q{q_id}.txt"
        text_file = BufferedInputFile(text_bytes, filename=filename)
        
        if callback.message:
            await callback.message.answer_document(
                text_file, 
                caption=f"📄 Test {test_num} - Question #{q_id}"
            )
        
        # Send image if exists
        if question.get("image"):
            try:
                if callback.message:
                    await callback.message.answer_photo(
                        photo=question["image"],
                            caption="📸 Question Image"
                        )
            except Exception as e:
                print(f"[RANDOM DL] Failed to send image: {e}", flush=True)
        
        await asyncio.to_thread(record_ai_generation, user_id, question_id, advice)
        await asyncio.to_thread(mark_ai_as_downloaded, user_id, question_id)
    except Exception as e:
        print(f"[RANDOM DL ERROR] User {user_id}: {str(e)}", flush=True)
        await callback.answer(f"Error: {str(e)[:50]}", show_alert=True)


@router.callback_query(F.data.startswith("rnd_back_q:"))
async def restore_random_question_after_ai(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    question_id = int(callback.data.split(":")[1])
    question = await asyncio.to_thread(fetch_question_by_id, question_id)
    if not question:
        await callback.message.answer("Հարցը չի գտնվել")
        return

    session = _get_or_create_session(user_id)
    if question_id in session["order"]:
        session["index"] = session["order"].index(question_id)
    else:
        session["order"].append(question_id)
        session["index"] = len(session["order"]) - 1

    show_ai = await _cached_user_can_use_ai(user_id)
    question_text = _build_question_text(question)
    keyboard = build_answers_keyboard(question, session["index"], show_ai_button=show_ai)

    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=question_text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text=question_text, reply_markup=keyboard)
    except Exception:
        await callback.message.answer(question_text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("rnd_wrong_ai:"))
async def handle_random_wrong_ai_advice(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    settings = await _cached_gemini_settings()
    session = _get_or_create_session(user_id)

    if not await asyncio.to_thread(get_auto_ai_after_wrong_enabled):
        await callback.message.answer("⚠️ AI խորհուրդը սխալից հետո անջատված է")
        return

    if not await _cached_user_can_use_ai(user_id):
        await callback.message.answer("⛔ У вас нет доступа к AI совету")
        return

    if not settings["api_key"]:
        await callback.message.answer("⚠️ Gemini API key не настроен у администратора")
        return

    question_id = int(callback.data.split(":")[1])
    wrong_set = session.setdefault("wrong_answer_ids", set())
    if question_id not in wrong_set:
        await callback.message.answer("Сначала нужно ответить на вопрос неправильно, чтобы получить этот совет")
        return

    question = await asyncio.to_thread(fetch_question_by_id, question_id)
    if not question:
        await callback.message.answer("Հարցը չի գտնվել")
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    advice = await asyncio.to_thread(get_cached_ai_advice, user_id, int(question["id"]))
    if not advice:
        if await asyncio.to_thread(consume_user_ai_quota, user_id, 1) is None:
            await callback.message.answer("❌ Լիմիտը սպառված է։ AI խորհուրդը ժամանակավորապես անհասանելի է")
            return

        loading_state = {"phase": "prepare"}
        loading_task = await _animate_ai_loading(callback, question, loading_state)
        try:
            loading_state["phase"] = "waiting_model"
            advice = await ask_gemini_advice(
                api_key=settings["api_key"],
                model=settings["model"],
                question_text=question["question"],
                answers=question["answers"],
                correct_index=question["correct"],
            )
            loading_state["phase"] = "finalizing"
            await asyncio.sleep(0.15)
        finally:
            loading_task.cancel()
            with suppress(asyncio.CancelledError):
                await loading_task
        await asyncio.to_thread(save_ai_advice, user_id, int(question["id"]), advice, 15)

    if question["id"] in session["order"]:
        session["index"] = session["order"].index(question["id"])
    else:
        session["order"].append(question["id"])
        session["index"] = len(session["order"]) - 1

    await callback.message.answer(
        _format_ai_answer(advice, title="🤖 AI խորհուրդ (քո սխալի համար)"),
        reply_markup=build_result_keyboard(session["index"]),
    )


@router.callback_query(F.data == "rnd_exit")
async def exit_random_mode(callback: CallbackQuery) -> None:
    if callback.from_user:
        RANDOM_SESSIONS.pop(callback.from_user.id, None)

    await callback.answer()

    if callback.message:
        try:
            if callback.message.photo:
                await callback.message.edit_reply_markup(reply_markup=None)
            else:
                await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    await send_main_menu(callback.message, user_id=callback.from_user.id if callback.from_user else None)


@router.callback_query(F.data.startswith("copy_filename:"))
async def copy_filename_to_search(callback: CallbackQuery) -> None:
    if not callback.from_user:
        return
    
    filename = callback.data.split(":", 1)[1]
    
    # Show file name in a copyable message
    msg_text = (
        f"📋 <b>Имя файла для поиска в чате:</b>\n\n"
        f"<code>{filename}</code>\n\n"
        f"Скопируйте текст выше (нажмите на код) и используйте Ctrl+F или встроенный поиск в Telegram"
    )
    
    await callback.answer()
    await callback.message.answer(msg_text, parse_mode="HTML")
