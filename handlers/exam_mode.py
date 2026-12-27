import asyncio
import io
import random
import requests
import time
from datetime import datetime, timedelta, timezone
from contextlib import suppress

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from bot.states import ExamFlow
from config import SUPER_ADMIN_IDS
from keyboards.answers import answer_lines, answer_rows, next_button
from keyboards.main_menu import get_main_menu_keyboard, scene_buttons
from utils.clips import has_clip, play_scene, send_scene
from utils.db import (
    add_active_exam_answer,
    close_active_exam,
    consume_user_ai_quota,
    get_active_exam,
    get_cached_ai_advice,
    fetch_questions_by_test_number,
    fetch_test_numbers,
    get_auto_ai_after_wrong_enabled,
    get_gemini_settings,
    get_greeting_settings,
    get_user_language,
    get_user_exam_auto_next,
    get_user_ai_access,
    get_user_ai_quota,
    get_user_test_stats,
    get_user_tests_progress,
    record_exam_attempt,
    save_ai_advice,
    should_shuffle_for_user,
    start_active_exam,
    record_ai_generation,
    mark_ai_as_downloaded,
    get_ai_generation_history,
)
from utils.gemini import ask_gemini_advice, format_advice_html, format_advice_plain
from utils.i18n import tr
from utils.ui import answer_with_photo, build_personal_cabinet_text, send_main_menu

router = Router()

EXAM_SESSIONS: dict[int, dict] = {}
# Последний вопрос в чате: когда приходит следующий, этот удаляется.
QUESTION_MESSAGES: dict[int, int] = {}
LAST_EXAM_RESULTS: dict[int, dict] = {}
WRONG_REVIEW_SESSIONS: dict[int, dict] = {}
EXAM_TEST_LIST_STATE: dict[int, dict[str, int | str]] = {}
LAST_RANDOM_PICKED_TEST: dict[int, int] = {}

TESTS_PER_PAGE = 12
AI_PREPARE_MIN_SECONDS = 0.8
AI_FINALIZING_MIN_SECONDS = 0.9


async def _safe_delete_callback_message(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    try:
        await callback.message.delete()
    except Exception:
        pass


async def _safe_delete_message(message) -> None:
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


async def _show_main_menu_in_place(callback: CallbackQuery) -> None:
    if not callback.message:
        return

    user_id = callback.from_user.id if callback.from_user else None
    telegram_lang = callback.from_user.language_code if callback.from_user else None
    lang = get_user_language(user_id, telegram_lang) if user_id else "hy"

    settings = get_greeting_settings()
    text = build_personal_cabinet_text(lang, user_id)
    photo = settings["photo"]
    keyboard = get_main_menu_keyboard(lang)

    try:
        if photo:
            if callback.message.photo:
                await callback.message.edit_caption(caption=text, reply_markup=keyboard)
            else:
                await _safe_delete_callback_message(callback)
                await callback.message.answer_photo(photo=photo, caption=text, reply_markup=keyboard)
        else:
            if callback.message.photo:
                await _safe_delete_callback_message(callback)
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
        return
    except Exception:
        pass

    await _safe_delete_callback_message(callback)
    await send_main_menu(callback.message, user_id=user_id)


def _format_ai_answer(advice: str, title: str = "🤖 AI խորհուրդ") -> str:
    return (
        f"{title}\n"
        "━━━━━━━━━━━━\n"
        f"{format_advice_html(advice)}\n"
        "━━━━━━━━━━━━\n"
        "✅ Ընտրիր՝ շարունակե՞լ, թե՞ ավարտել քննությունը"
    )


def _build_exam_ai_message_text(question: dict, index: int, total: int, advice: str) -> str:
    return (
        f"<b>📘 Test {question.get('test', '-')}</b>\n"
        f"<b>Հարց {index + 1}/{total}</b>\n"
        f"{question['question']}\n"
        "────────────\n"
        "<b>🤖 AI օգնական</b>\n"
        f"{format_advice_html(advice)}"
    )


def _build_exam_ai_loading_text(question: dict, index: int, total: int, status_line: str) -> str:
    return (
        f"<b>📘 Test {question.get('test', '-')}</b>\n"
        f"<b>Հարց {index + 1}/{total}</b>\n"
        f"{question['question']}\n"
        "────────────\n"
        "<b>🤖 AI օգնական</b>\n"
        f"{status_line}"
    )


def _get_exam_ai_phase_text(phase: str) -> str:
    phase_map = {
        "prepare": "✨ Մի վայրկյան, սկսում եմ",
        "waiting_model": "🤖 Աշխատում եմ քո հարցի վրա",
        "finalizing": "✅ Գրեթե պատրաստ է",
    }
    return phase_map.get(phase, phase_map["prepare"])


def _build_exam_ai_status_line(phase: str, tick: int) -> str:
    phase_text = _get_exam_ai_phase_text(phase)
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


async def _animate_exam_ai_loading(
    callback: CallbackQuery,
    question: dict,
    index: int,
    total: int,
    loading_state: dict[str, str],
) -> asyncio.Task:
    async def _runner() -> None:
        tick = 0
        while True:
            phase = loading_state.get("phase", "prepare")
            status_line = _build_exam_ai_status_line(phase, tick)
            text = _build_exam_ai_loading_text(question, index, total, status_line)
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


def _build_exam_ai_restore_keyboard(question_index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📥 Ներբեռնել պատասխանը", callback_data=f"exam_dl:{question_index}")],
            [InlineKeyboardButton(text="✍️ Պատասխանել հարցին", callback_data=f"exam_back_q:{question_index}")],
        ]
    )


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


async def _show_tests_unavailable_with_language_picker(callback: CallbackQuery, lang: str) -> None:
    await callback.answer(tr("tests_unavailable_alert", lang), show_alert=True)
    if not callback.message:
        return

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


def _normalize_exam_filter(filter_key: str | None) -> str:
    allowed = {"all", "new", "attempted", "passed"}
    if filter_key in allowed:
        return filter_key
    return "all"


def _normalize_page(page_value: str | int | None) -> int:
    try:
        page = int(page_value)
    except (TypeError, ValueError):
        return 1
    return max(1, page)


def _build_menu_exam_callback(filter_key: str, page: int) -> str:
    return f"menu_exam:{_normalize_exam_filter(filter_key)}:{_normalize_page(page)}"


def _menu_exam_callback_for_user(user_id: int) -> str:
    state = EXAM_TEST_LIST_STATE.get(user_id, {"filter": "all", "page": 1})
    return _build_menu_exam_callback(
        str(state.get("filter", "all")),
        _normalize_page(state.get("page", 1)),
    )


def _filter_test_numbers(test_numbers: list[int], test_statuses: dict[int, str], filter_key: str) -> list[int]:
    normalized = _normalize_exam_filter(filter_key)
    if normalized == "all":
        return test_numbers
    return [number for number in test_numbers if test_statuses.get(number, "new") == normalized]


def _paginate_test_numbers(test_numbers: list[int], page: int, per_page: int = TESTS_PER_PAGE) -> tuple[list[int], int, int]:
    if not test_numbers:
        return [], 1, 1

    total_pages = (len(test_numbers) + per_page - 1) // per_page
    current_page = min(max(1, page), total_pages)
    start = (current_page - 1) * per_page
    end = start + per_page
    return test_numbers[start:end], current_page, total_pages


def _build_tests_keyboard(
    test_numbers: list[int],
    test_statuses: dict[int, str] | None = None,
    selected_filter: str = "all",
    page: int = 1,
    total_pages: int = 1,
) -> InlineKeyboardMarkup:
    test_statuses = test_statuses or {}
    selected_filter = _normalize_exam_filter(selected_filter)
    page = _normalize_page(page)
    total_pages = max(1, total_pages)

    rows: list[list[InlineKeyboardButton]] = []

    filter_labels = {
        "all": "📋 Բոլորը",
        "new": "⚪ Նոր",
        "attempted": "🟡 Փորձած",
        "passed": "✅ Անցած",
    }

    def _filter_button_text(key: str) -> str:
        label = filter_labels[key]
        return f"🔘 {label}" if key == selected_filter else label

    rows.append(
        [
            InlineKeyboardButton(text=_filter_button_text("all"), callback_data=_build_menu_exam_callback("all", 1)),
            InlineKeyboardButton(text=_filter_button_text("new"), callback_data=_build_menu_exam_callback("new", 1)),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=_filter_button_text("attempted"), callback_data=_build_menu_exam_callback("attempted", 1)
            ),
            InlineKeyboardButton(text=_filter_button_text("passed"), callback_data=_build_menu_exam_callback("passed", 1)),
        ]
    )

    row: list[InlineKeyboardButton] = []

    if not test_numbers:
        empty_text_map = {
            "all": "📭 Թեստեր չկան",
            "new": "✅ Բոլոր թեստերը արդեն փորձված են",
            "attempted": "📭 Փորձած թեստեր դեռ չկան",
            "passed": "📭 Անցած թեստեր դեռ չկան",
        }
        empty_text = empty_text_map.get(selected_filter, "📭 Բաժինը դատարկ է")
        rows.append([InlineKeyboardButton(text=empty_text, callback_data="exam_noop")])
    else:
        for number in test_numbers:
            status = test_statuses.get(number, "new")
            if status == "passed":
                prefix = "✅ "
            elif status == "attempted":
                prefix = "🟡 "
            else:
                prefix = "⚪ "

            row.append(
                InlineKeyboardButton(
                    text=f"{prefix}TEST{number}",
                    callback_data=f"exam_pick:{number}",
                )
            )
            if len(row) == 3:
                rows.append(row)
                row = []

        if row:
            rows.append(row)

    if total_pages > 1:
        prev_page = max(1, page - 1)
        next_page = min(total_pages, page + 1)
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=_build_menu_exam_callback(selected_filter, prev_page),
                ),
                InlineKeyboardButton(
                    text=f"📄 {page}/{total_pages}",
                    callback_data=_build_menu_exam_callback(selected_filter, page),
                ),
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=_build_menu_exam_callback(selected_filter, next_page),
                ),
            ]
        )

    if test_numbers:
        rows.append([InlineKeyboardButton(text="🎲 Պատահական TEST", callback_data="exam_pick_random")])

    rows.append([InlineKeyboardButton(text="🏠 Ելք", callback_data="exam_exit")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "exam_noop")
async def exam_noop(callback: CallbackQuery) -> None:
    await callback.answer("Այս բաժնում դեռ թեստ չկա")


def _build_exam_info_keyboard(test_number: int, back_callback: str | None = None) -> InlineKeyboardMarkup:
    back_callback = back_callback or "menu_exam"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Սկսել թեստը", callback_data=f"exam_start:{test_number}")],
            [InlineKeyboardButton(text="⬅️ Թեստերի ցուցակ", callback_data=back_callback)],
            [InlineKeyboardButton(text="🏠 Գլխավոր մենյու", callback_data="exam_back_main")],
        ]
    )


def _finish_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(text="Ավարտել", callback_data="exam_finish_now")


def _build_exam_answers_keyboard(question_index: int, answers: list[str], show_ai_button: bool) -> InlineKeyboardMarkup:
    small = [_finish_button()]
    if show_ai_button:
        small.insert(0, InlineKeyboardButton(text="🤖 Խորհուրդ", callback_data=f"exam_advice:{question_index}"))
    return InlineKeyboardMarkup(inline_keyboard=[*answer_rows(answers, f"exam_ans:{question_index}"), small])


def _build_exam_result_keyboard(
    auto_next: bool,
    show_ai_button: bool = False,
    ai_callback_data: str | None = None,
    scene: list[InlineKeyboardButton] | None = None,
    is_last: bool = False,
) -> InlineKeyboardMarkup:
    small = list(scene or [])
    if is_last:  # тест закончен, итог приходит следующим сообщением
        return InlineKeyboardMarkup(inline_keyboard=[small] if small else [])
    if auto_next:
        return InlineKeyboardMarkup(inline_keyboard=[])

    if show_ai_button and ai_callback_data:
        small.append(InlineKeyboardButton(text="🤖 Ինչո՞ւ", callback_data=ai_callback_data))
    small.append(_finish_button())
    return InlineKeyboardMarkup(inline_keyboard=[[next_button("exam_next")], small])


def _build_exam_finish_keyboard(test_number: int, has_wrong: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="🔁 Վերափորձարկել նույն TEST-ը", callback_data=f"exam_retry:{test_number}")],
    ]
    if has_wrong:
        rows.append([InlineKeyboardButton(text="📌 Դիտել սխալ հարցերը", callback_data="exam_view_wrong")])
    rows.append([InlineKeyboardButton(text="🏠 Գլխավոր մենյու", callback_data="exam_back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_wrong_review_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⬅️ Նախորդ", callback_data="wr_prev"),
                InlineKeyboardButton(text="➡️ Հաջորդ", callback_data="wr_next"),
            ],
            [InlineKeyboardButton(text="🏠 Փակել", callback_data="wr_close")],
        ]
    )


def _build_wrong_review_text(item: dict, pos: int, total_wrong: int) -> str:
    q = item["question"]
    selected = item["selected"]
    lines = [f"<b>Սխալ հարցեր {pos}/{total_wrong}</b>", q["question"], ""]
    for i, answer in enumerate(q["answers"]):
        if i == q["correct"]:
            marker = "🟢"
        elif i == selected:
            marker = "🔴"
        else:
            marker = "⚪"
        lines.append(f"{i + 1}) {marker} {answer}")
    return "\n".join(lines)


def _build_exam_question_text(question: dict, index: int, total: int, selected: int | None = None) -> str:
    if selected is None:
        lines = [f"<b>Հարց {index + 1}/{total}</b>", question["question"], *answer_lines(question["answers"])]
        return "\n".join(lines)

    # Компактный вид после ответа: только вопрос и варианты
    lines = [question["question"], ""]
    for i, answer in enumerate(question["answers"]):
        if i == question["correct"]:
            marker = "🟢"
        elif i == selected:
            marker = "🔴"
        else:
            marker = "⚪"
        lines.append(f"{marker} {answer}")

    return "\n".join(lines)


def _is_exam_finished(session: dict) -> bool:
    if datetime.utcnow() - session["start_time"] >= timedelta(minutes=30):
        return True
    if session["current_question"] >= len(session["questions"]):
        return True
    return False


def _get_finish_reason(session: dict) -> str | None:
    if datetime.utcnow() - session["start_time"] >= timedelta(minutes=30):
        return "⏰ Պատճառ՝ ժամանակը ավարտվել է (30 րոպե)"
    if session["current_question"] >= len(session["questions"]):
        return "✅ Պատճառ՝ ավարտվել են բոլոր 20 հարցերը"
    return None


def _build_exam_session(user_id: int, test_number: int, questions: list[dict], answers: list[int], started: float) -> dict:
    correct = sum(choice == q["correct"] for choice, q in zip(answers, questions))
    return {
        "test_number": test_number,
        "questions": questions,
        "current_question": len(answers),
        "correct_answers": correct,
        "wrong_answers": len(answers) - correct,
        "started": started,
        "start_time": datetime.fromtimestamp(started, timezone.utc).replace(tzinfo=None),
        "answers": dict(enumerate(answers)),
        "auto_next": get_user_exam_auto_next(user_id),
        "awaiting_manual_next": bool(answers),
    }


def _sync_exam_session(user_id: int) -> tuple[dict | None, bool]:
    """Начатый тест общий с сайтом и лежит в базе. Второе значение: тест успел измениться на сайте."""
    session = EXAM_SESSIONS.get(user_id)
    row = get_active_exam(user_id)
    if not row:
        EXAM_SESSIONS.pop(user_id, None)
        return None, session is not None
    if session and session["started"] == row["started"] and len(session["answers"]) == len(row["answers"]):
        return session, False

    by_id = {int(q["id"]): q for q in fetch_questions_by_test_number(row["test"])}
    if any(number not in by_id for number in row["question_ids"]):
        EXAM_SESSIONS.pop(user_id, None)
        return None, True
    questions = [by_id[number] for number in row["question_ids"]]
    EXAM_SESSIONS[user_id] = _build_exam_session(user_id, row["test"], questions, row["answers"], row["started"])
    return EXAM_SESSIONS[user_id], True


def _resume_exam_rows(user_id: int) -> list[list[InlineKeyboardButton]]:
    row = get_active_exam(user_id)
    if not row or time.time() - row["started"] >= 30 * 60:
        return []
    text = f"▶️ Շարունակել TEST{row['test']} ({len(row['answers'])}/{len(row['question_ids'])})"
    return [[InlineKeyboardButton(text=text, callback_data="exam_resume")]]


async def _send_exam_question(callback: CallbackQuery, session: dict) -> None:
    idx = session["current_question"]
    total = len(session["questions"])

    if idx >= total:
        return

    q = session["questions"][idx]
    text = _build_exam_question_text(q, idx, total)
    user_id = callback.from_user.id
    can_use_ai = _can_use_ai(user_id)
    keyboard = _build_exam_answers_keyboard(idx, q["answers"], show_ai_button=can_use_ai)

    # Сначала новый вопрос, потом убираем прежний: в чате всегда один вопрос и нет пустой паузы.
    sent = await send_scene(callback.message, q, text, keyboard) if has_clip(q, user_id) else None
    if not sent and q.get("image"):
        sent = await answer_with_photo(callback.message, q["image"], text, keyboard)
    elif not sent:
        sent = await callback.message.answer(text, reply_markup=keyboard)

    old = {callback.message.message_id, QUESTION_MESSAGES.get(user_id)} - {None, sent.message_id}
    QUESTION_MESSAGES[user_id] = sent.message_id
    for message_id in old:
        with suppress(Exception):
            await callback.bot.delete_message(callback.message.chat.id, message_id)


async def _start_exam(callback: CallbackQuery, state: FSMContext, test_number: int) -> None:
    questions = fetch_questions_by_test_number(test_number)
    if len(questions) < 20:
        await callback.message.answer("Այս թեստում 20 հարց չկա։")
        return

    questions = questions[:20]
    if should_shuffle_for_user(callback.from_user.id):
        random.shuffle(questions)

    user_id = callback.from_user.id
    started = time.time()
    start_active_exam(user_id, test_number, [int(q["id"]) for q in questions], started)
    EXAM_SESSIONS[user_id] = _build_exam_session(user_id, test_number, questions, [], started)

    await state.set_state(ExamFlow.in_progress)
    await state.update_data(test_number=test_number)

    await callback.message.answer(
        "Քննությունը սկսվեց ⏱\n"
        "⏳ Տևողություն: 30 րոպե\n"
        "❌ 2 սխալի դեպքում քննությունը հանձնված չէ, բայց կարող եք շարունակել թեստը\n\n"
        f"(TEST{test_number})"
    )

    await _send_exam_question(callback, EXAM_SESSIONS[callback.from_user.id])


async def _finish_exam(callback: CallbackQuery, user_id: int, state: FSMContext, reason: str | None = None) -> None:
    session = EXAM_SESSIONS.get(user_id)
    if not session:
        return

    total = len(session["questions"])
    answered = len(session["answers"])
    correct = session["correct_answers"]
    wrong = session["wrong_answers"]
    passed = correct >= 18 and wrong < 2 and answered == total

    # Если тест уже закончен на сайте, результат записан там.
    if close_active_exam(user_id, session["started"]):
        record_exam_attempt(
            user_id=user_id,
            test_number=session["test_number"],
            score=correct,
            total=total,
            passed=passed,
        )

    wrong_items: list[dict] = []
    for q_index, selected in session["answers"].items():
        q = session["questions"][q_index]
        if selected != q["correct"]:
            wrong_items.append({"question": q, "selected": selected})

    LAST_EXAM_RESULTS[user_id] = {
        "test_number": session["test_number"],
        "wrong_items": wrong_items,
    }

    result = "<b>Ավարտվեց 👇</b>\n\n"
    if reason:
        result += f"{reason}\n\n"

    result += (
        f"Ճիշտ պատասխաններ՝ <b>{correct}/{total}</b>\n"
        f"Սխալներ՝ <b>{wrong}</b>\n"
        f"Պատասխանված հարցեր՝ <b>{answered}/{total}</b>\n\n"
    )
    result += "Դուք անցաք 🎉" if passed else "Դուք չանցաք ❌"

    await callback.message.answer(
        result,
        reply_markup=_build_exam_finish_keyboard(session["test_number"], has_wrong=bool(wrong_items)),
    )
    EXAM_SESSIONS.pop(user_id, None)
    QUESTION_MESSAGES.pop(user_id, None)
    await state.clear()


def _format_last_results(last_results: list[dict]) -> str:
    if not last_results:
        return "Վերջին 5 արդյունք՝ դեռ չկա"

    lines = ["Վերջին 5 արդյունք՝"]
    for i, item in enumerate(last_results, start=1):
        status = "✅ անցել է" if item["passed"] else "❌ չի անցել"
        lines.append(f"{i}) {item['score']}/{item['total']} — {status}")
    return "\n".join(lines)


def _build_exam_test_info_text(test_number: int, stats: dict, shuffle_mode: bool) -> str:
    order_text = "перемешивание" if shuffle_mode else "по порядку"
    passed_already = "✅ Да" if stats["passed_count"] > 0 else "❌ Нет"
    best_score = max((item["score"] for item in stats["last_results"]), default=0)
    last_attempt_at = stats["last_results"][0]["created_at"] if stats["last_results"] else None
    last_attempt_text = last_attempt_at.strftime("%d.%m.%Y %H:%M") if last_attempt_at else "—"

    return (
        f"📝 <b>TEST{test_number}</b>\n\n"
        f"Общее количество прохождений: <b>{stats['attempts_count']}</b>\n"
        f"Лучший результат (из последних): <b>{best_score}/20</b>\n"
        f"Последняя попытка: <b>{last_attempt_text}</b>\n"
        f"Проходил успешно раньше: <b>{passed_already}</b>\n"
        f"Режим вопросов: <b>{order_text}</b>\n\n"
        f"{_format_last_results(stats['last_results'])}"
    )


@router.callback_query(F.data.startswith("menu_exam"))
async def open_exam_tests(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    if lang in {"ru", "en"}:
        await _show_tests_unavailable_with_language_picker(callback, lang)
        return
    await callback.answer()

    state = EXAM_TEST_LIST_STATE.get(user_id, {"filter": "all", "page": 1})

    filter_key = _normalize_exam_filter(state.get("filter"))
    page = _normalize_page(state.get("page"))

    if callback.data:
        parts = callback.data.split(":")
        if len(parts) >= 2:
            filter_key = _normalize_exam_filter(parts[1])
            page = 1
        if len(parts) >= 3:
            page = _normalize_page(parts[2])

    tests = fetch_test_numbers()

    if not tests:
        await callback.message.answer("Բազայում թեստեր չկան։")
        return

    tests_count = len(tests)
    total_questions = tests_count * 20
    progress = get_user_tests_progress(callback.from_user.id)

    statuses = {test_number: progress.get(test_number, {}).get("status", "new") for test_number in tests}
    visible_tests = _filter_test_numbers(tests, statuses, filter_key)
    page_tests, current_page, total_pages = _paginate_test_numbers(visible_tests, page)

    EXAM_TEST_LIST_STATE[user_id] = {"filter": filter_key, "page": current_page}

    passed_count = sum(1 for s in statuses.values() if s == "passed")
    attempted_count = sum(1 for s in statuses.values() if s == "attempted")
    new_count = tests_count - passed_count - attempted_count

    filter_title = {
        "all": "բոլոր թեստերը",
        "new": "միայն նոր",
        "attempted": "միայն փորձած",
        "passed": "միայն անցած",
    }.get(filter_key, "բոլոր թեստերը")

    text = (
        "📝 Ընտրեք թեստը\n"
        f"📚 Թեստերի քանակը՝ {tests_count}\n"
        f"❓ Ընդհանուր հարցեր՝ {total_questions}\n\n"
        f"✅ Անցած՝ {passed_count} | 🟡 Փորձած՝ {attempted_count} | ⚪ Նոր՝ {new_count}\n"
        f"🔎 Ֆիլտր՝ {filter_title} ({len(visible_tests)})\n"
        f"📄 Էջ՝ {current_page}/{total_pages}"
    )
    keyboard = _build_tests_keyboard(
        page_tests,
        statuses,
        selected_filter=filter_key,
        page=current_page,
        total_pages=total_pages,
    )
    keyboard.inline_keyboard[:0] = _resume_exam_rows(user_id)

    if callback.message:
        try:
            if callback.message.photo:
                await callback.message.edit_caption(caption=text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
            return
        except Exception:
            pass

        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("exam_pick:"))
async def exam_pick_placeholder(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    test_number = int(callback.data.split(":")[1])
    stats = get_user_test_stats(user_id, test_number)
    text = _build_exam_test_info_text(
        test_number=test_number,
        stats=stats,
        shuffle_mode=should_shuffle_for_user(user_id),
    )

    await callback.message.answer(text, reply_markup=_build_exam_info_keyboard(test_number, _menu_exam_callback_for_user(user_id)))


@router.callback_query(F.data == "exam_pick_random")
async def exam_pick_random(callback: CallbackQuery) -> None:
    await callback.answer()

    user_id = callback.from_user.id
    state = EXAM_TEST_LIST_STATE.get(user_id, {"filter": "all", "page": 1})
    filter_key = _normalize_exam_filter(state.get("filter"))

    tests = fetch_test_numbers()
    if not tests:
        await callback.answer("Բազայում թեստեր չկան", show_alert=True)
        return

    progress = get_user_tests_progress(user_id)
    statuses = {test_number: progress.get(test_number, {}).get("status", "new") for test_number in tests}
    visible_tests = _filter_test_numbers(tests, statuses, filter_key)

    if not visible_tests:
        await callback.answer("Ֆիլտրում թեստ չկա", show_alert=True)
        return

    last_picked = LAST_RANDOM_PICKED_TEST.get(user_id)
    candidates = [number for number in visible_tests if number != last_picked]
    if not candidates:
        candidates = visible_tests

    test_number = random.choice(candidates)
    LAST_RANDOM_PICKED_TEST[user_id] = test_number
    stats = get_user_test_stats(user_id, test_number)
    text = _build_exam_test_info_text(
        test_number=test_number,
        stats=stats,
        shuffle_mode=should_shuffle_for_user(user_id),
    )

    await callback.message.answer(text, reply_markup=_build_exam_info_keyboard(test_number, _menu_exam_callback_for_user(user_id)))


@router.callback_query(F.data.startswith("exam_start:"))
async def exam_start_placeholder(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    if lang in {"ru", "en"}:
        await _show_tests_unavailable_with_language_picker(callback, lang)
        return

    await callback.answer()
    test_number = int(callback.data.split(":")[1])
    await _start_exam(callback, state, test_number)


@router.callback_query(F.data == "exam_resume")
async def exam_resume(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session or _is_exam_finished(session):
        await callback.answer("Այս թեստն արդեն ավարտված է", show_alert=True)
        return
    await callback.answer()
    await state.set_state(ExamFlow.in_progress)
    await state.update_data(test_number=session["test_number"])
    session["awaiting_manual_next"] = False
    await _send_exam_question(callback, session)


@router.callback_query(F.data.startswith("exam_retry:"))
async def exam_retry(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = callback.from_user.id
    lang = get_user_language(user_id, callback.from_user.language_code if callback.from_user else None)
    if lang in {"ru", "en"}:
        await _show_tests_unavailable_with_language_picker(callback, lang)
        return

    await callback.answer()
    test_number = int(callback.data.split(":")[1])
    await _start_exam(callback, state, test_number)


@router.callback_query(F.data == "exam_view_wrong")
async def exam_view_wrong(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    last = LAST_EXAM_RESULTS.get(user_id)
    if not last or not last.get("wrong_items"):
        await callback.message.answer("Սխալ հարցեր չկան։")
        return

    WRONG_REVIEW_SESSIONS[user_id] = {"items": last["wrong_items"], "index": 0}
    item = last["wrong_items"][0]
    text = _build_wrong_review_text(item, 1, len(last["wrong_items"]))
    q = item["question"]
    keyboard = _build_wrong_review_keyboard()

    if q.get("image"):
        await answer_with_photo(callback.message, q["image"], text, keyboard)
    else:
        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.in_({"wr_prev", "wr_next"}))
async def wrong_review_navigate(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    review = WRONG_REVIEW_SESSIONS.get(user_id)
    if not review:
        await callback.message.answer("Սխալ հարցերի ցուցադրումը ավարտված է։")
        return

    if callback.data == "wr_prev":
        review["index"] = max(0, review["index"] - 1)
    else:
        review["index"] = min(len(review["items"]) - 1, review["index"] + 1)

    idx = review["index"]
    item = review["items"][idx]
    text = _build_wrong_review_text(item, idx + 1, len(review["items"]))
    q = item["question"]
    keyboard = _build_wrong_review_keyboard()

    try:
        # Если у целевого вопроса есть фото — всегда отправляем новое сообщение с фото,
        # чтобы исключить ситуацию со "старой" картинкой после edit_caption.
        if q.get("image"):
            await _safe_delete_callback_message(callback)
            await answer_with_photo(callback.message, q["image"], text, keyboard)
        else:
            if callback.message.photo:
                await _safe_delete_callback_message(callback)
                await callback.message.answer(text, reply_markup=keyboard)
            else:
                await callback.message.edit_text(text, reply_markup=keyboard)
    except Exception:
        pass


@router.callback_query(F.data == "wr_close")
async def wrong_review_close(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    WRONG_REVIEW_SESSIONS.pop(user_id, None)
    await _show_main_menu_in_place(callback)


@router.callback_query(F.data.startswith("exam_ans:"))
async def handle_exam_answer(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()

    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session:
        await callback.message.answer("Այս թեստն արդեն ավարտված է կամ չի սկսվել։")
        await state.clear()
        return

    if _is_exam_finished(session):
        await _finish_exam(callback, user_id, state, _get_finish_reason(session))
        return

    _, question_index_str, selected_str = callback.data.split(":")
    question_index = int(question_index_str)
    selected = int(selected_str)

    if question_index != session["current_question"]:
        # Старый вопрос из чата или на сайте ушли дальше: убираем его и показываем текущий.
        session["awaiting_manual_next"] = False
        await _send_exam_question(callback, session)
        return

    q = session["questions"][question_index]
    if not add_active_exam_answer(user_id, session["started"], question_index, selected):
        session, _ = _sync_exam_session(user_id)
        if session and not _is_exam_finished(session):
            await _send_exam_question(callback, session)
        return
    session["answers"][question_index] = selected
    is_wrong_answer = selected != q["correct"]

    if not is_wrong_answer:
        session["correct_answers"] += 1
    else:
        session["wrong_answers"] += 1

    result_text = _build_exam_question_text(
        q,
        index=question_index,
        total=len(session["questions"]),
        selected=selected,
    )
    # На второй ошибке экзамен провален, но тест можно пройти до конца.
    if is_wrong_answer and session["wrong_answers"] == 2:
        result_text += "\n\n❌ Սա երկրորդ սխալն է։ Քննությունը հանձնված չէ, բայց կարող եք շարունակել թեստը։"
    # Видео надо успеть посмотреть, поэтому после него следующий вопрос только по кнопке.
    with_clip = bool(callback.message.photo) and has_clip(q, user_id)

    try:
        auto_next = bool(session.get("auto_next", True)) and not with_clip
        # По запросу: после неправильного ответа всегда показываем кнопки
        # "Следующий вопрос" и "Закончить тест".
        effective_auto_next = False if is_wrong_answer else auto_next
        settings = get_gemini_settings()
        show_ai_after_wrong = (
            is_wrong_answer
            and get_auto_ai_after_wrong_enabled()
            and _can_use_ai(user_id)
            and bool(settings.get("api_key"))
        )
        ai_callback_data = f"exam_wrong_ai:{question_index}" if show_ai_after_wrong else None
        is_last = question_index + 1 >= len(session["questions"])
        if with_clip:
            scene = scene_buttons(int(q["id"]), callback.message.chat.type == "private")
            keyboard = _build_exam_result_keyboard(False, show_ai_after_wrong, ai_callback_data, scene, is_last)
            with_clip = await play_scene(callback.message, q, result_text, keyboard)
        if with_clip:
            pass
        elif callback.message.photo:
            await callback.message.edit_caption(
                caption=result_text,
                reply_markup=_build_exam_result_keyboard(
                    effective_auto_next,
                    show_ai_button=show_ai_after_wrong,
                    ai_callback_data=ai_callback_data,
                    is_last=is_last,
                ),
            )
        else:
            await callback.message.edit_text(
                result_text,
                reply_markup=_build_exam_result_keyboard(
                    effective_auto_next,
                    show_ai_button=show_ai_after_wrong,
                    ai_callback_data=ai_callback_data,
                    is_last=is_last,
                ),
            )
    except Exception:
        pass

    session["current_question"] += 1

    if _is_exam_finished(session):
        await _finish_exam(callback, user_id, state, _get_finish_reason(session))
        return

    if is_wrong_answer or with_clip:
        session["awaiting_manual_next"] = True
        return

    if session.get("auto_next", True):
        await asyncio.sleep(1.2)
        await _send_exam_question(callback, session)
    else:
        session["awaiting_manual_next"] = True


@router.callback_query(F.data == "exam_next")
async def exam_next_manual(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session:
        await callback.message.answer("Այս թեստն արդեն ավարտված է կամ չի սկսվել։")
        return

    if _is_exam_finished(session):
        await _finish_exam(callback, user_id, state, _get_finish_reason(session))
        await _safe_delete_callback_message(callback)
        return

    session["awaiting_manual_next"] = False
    await _send_exam_question(callback, session)


@router.callback_query(F.data.startswith("exam_advice:"))
async def exam_advice(callback: CallbackQuery) -> None:
    await callback.answer()

    user_id = callback.from_user.id
    settings = get_gemini_settings()
    session, _ = _sync_exam_session(user_id)

    if not session:
        await callback.message.answer("Քննությունը չի սկսվել։")
        return

    if not _can_use_ai(user_id):
        await callback.message.answer("⛔ У вас нет доступа к AI совету")
        return

    if not settings["api_key"]:
        await callback.message.answer("⚠️ Gemini API key не настроен у администратора")
        return

    q_index = int(callback.data.split(":")[1])
    if q_index < 0 or q_index >= len(session["questions"]):
        await callback.message.answer("Հարցը չի գտնվել")
        return

    if q_index in session["answers"]:
        await callback.message.answer("Այս հարցին արդեն պատասխանել եք ✅")
        return

    q = session["questions"][q_index]
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    advice = get_cached_ai_advice(user_id, int(q["id"]))
    if not advice:
        if consume_user_ai_quota(user_id, 1) is None:
            await callback.message.answer("❌ Լիմիտը սպառված է։ AI խորհուրդը ժամանակավորապես անհասանելի է")
            return

        loading_state = {"phase": "prepare"}
        loading_task = await _animate_exam_ai_loading(callback, q, q_index, len(session["questions"]), loading_state)
        try:
            await asyncio.sleep(AI_PREPARE_MIN_SECONDS)
            loading_state["phase"] = "waiting_model"
            advice = await ask_gemini_advice(
                api_key=settings["api_key"],
                model=settings["model"],
                question_text=q["question"],
                answers=q["answers"],
                correct_index=q["correct"],
            )
            loading_state["phase"] = "finalizing"
            await asyncio.sleep(AI_FINALIZING_MIN_SECONDS)
        finally:
            loading_task.cancel()
            with suppress(asyncio.CancelledError):
                await loading_task
        save_ai_advice(user_id, int(q["id"]), advice, keep_last=15)

    text = _build_exam_ai_message_text(q, q_index, len(session["questions"]), advice)
    keyboard = _build_exam_ai_restore_keyboard(q_index)
    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text=text, reply_markup=keyboard)
    except Exception:
        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("exam_back_q:"))
async def exam_back_to_question(callback: CallbackQuery) -> None:
    await callback.answer()

    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session:
        await callback.message.answer("Քննությունը չի սկսվել։")
        return

    q_index = int(callback.data.split(":")[1])
    if q_index < 0 or q_index >= len(session["questions"]):
        await callback.message.answer("Հարցը չի գտնվել")
        return

    if q_index in session["answers"]:
        await callback.message.answer("Այս հարցին արդեն պատասխանել եք ✅")
        return

    q = session["questions"][q_index]
    text = _build_exam_question_text(q, q_index, len(session["questions"]))
    keyboard = _build_exam_answers_keyboard(q_index, q["answers"], show_ai_button=_can_use_ai(user_id))
    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text=text, reply_markup=keyboard)
    except Exception:
        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("exam_dl:"))
async def exam_download_ai(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session:
        await callback.answer("Քննությունը չի սկսվել։", show_alert=True)
        return

    q_index = int(callback.data.split(":")[1])
    if q_index < 0 or q_index >= len(session["questions"]):
        await callback.answer("Հարցը չի գտնվել", show_alert=True)
        return

    q = session["questions"][q_index]
    advice = get_cached_ai_advice(user_id, int(q["id"]))
    if not advice:
        await callback.answer("AI պատասխանը դեռ պահված չէ", show_alert=True)
        return

    try:
        test_num = q.get('test', '-')
        q_id = q['id']
        
        # Build text content (keep original Armenian text for file)
        text_content = (
            f"Test {test_num} - Question #{q_id}\n"
            f"{'='*50}\n\n"
            f"QUESTION:\n"
            f"{q['question']}\n\n"
            f"{'='*50}\n"
            f"ANSWER OPTIONS:\n"
        )
        
        for i, ans in enumerate(q["answers"]):
            marker = "[✓]" if i == q["correct"] else "[ ]"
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
        if q.get("image"):
            try:
                img_response = requests.get(q["image"], timeout=5)
                if img_response.status_code == 200:
                    if callback.message:
                        img_file = BufferedInputFile(img_response.content, filename="question_image.png")
                        await callback.message.answer_photo(
                            photo=img_file,
                            caption="📸 Question Image"
                        )
            except Exception as e:
                print(f"[EXAM DL] Failed to send image: {e}", flush=True)
        
        record_ai_generation(user_id, int(q["id"]), advice)
        mark_ai_as_downloaded(user_id, int(q["id"]))
    except Exception as e:
        print(f"[EXAM DL ERROR] User {user_id}: {str(e)}", flush=True)
        await callback.answer(f"Error: {str(e)[:50]}", show_alert=True)


@router.callback_query(F.data.startswith("exam_wrong_ai:"))
async def exam_wrong_ai_advice(callback: CallbackQuery) -> None:
    await callback.answer()

    user_id = callback.from_user.id
    settings = get_gemini_settings()
    session, _ = _sync_exam_session(user_id)

    if not session:
        await callback.message.answer("Քննությունը չի սկսվել։")
        return

    if not get_auto_ai_after_wrong_enabled():
        await callback.message.answer("⚠️ AI խորհուրդը սխալից հետո անջատված է")
        return

    if not _can_use_ai(user_id):
        await callback.message.answer("⛔ У вас нет доступа к AI совету")
        return

    if not settings["api_key"]:
        await callback.message.answer("⚠️ Gemini API key не настроен у администратора")
        return

    q_index = int(callback.data.split(":")[1])
    if q_index < 0 or q_index >= len(session["questions"]):
        await callback.message.answer("Հարցը չի գտնվել")
        return

    if q_index not in session["answers"]:
        await callback.message.answer("Նախ պատասխանեք այս հարցին")
        return

    q = session["questions"][q_index]
    selected = session["answers"][q_index]
    if selected == q["correct"]:
        await callback.message.answer("Այս հարցը սխալ չէ, AI խորհուրդ պետք չէ ✅")
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    advice = get_cached_ai_advice(user_id, int(q["id"]))
    if not advice:
        if consume_user_ai_quota(user_id, 1) is None:
            await callback.message.answer("❌ Լիմիտը սպառված է։ AI խորհուրդը ժամանակավորապես անհասանելի է")
            return

        loading_state = {"phase": "prepare"}
        loading_task = await _animate_exam_ai_loading(callback, q, q_index, len(session["questions"]), loading_state)
        try:
            await asyncio.sleep(AI_PREPARE_MIN_SECONDS)
            loading_state["phase"] = "waiting_model"
            advice = await ask_gemini_advice(
                api_key=settings["api_key"],
                model=settings["model"],
                question_text=q["question"],
                answers=q["answers"],
                correct_index=q["correct"],
            )
            loading_state["phase"] = "finalizing"
            await asyncio.sleep(AI_FINALIZING_MIN_SECONDS)
        finally:
            loading_task.cancel()
            with suppress(asyncio.CancelledError):
                await loading_task
        save_ai_advice(user_id, int(q["id"]), advice, keep_last=15)
    await callback.message.answer(
        _format_ai_answer(advice, title="🤖 AI խորհուրդ (քո սխալի համար)"),
        reply_markup=_build_exam_result_keyboard(auto_next=False),
    )


@router.callback_query(F.data == "exam_finish_now")
async def finish_exam_now(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Քննությունն ավարտվեց")
    user_id = callback.from_user.id
    session, _ = _sync_exam_session(user_id)
    if not session:
        await callback.message.answer("Այս թեստն արդեն ավարտված է կամ չի սկսվել։")
        await state.clear()
        return

    await _finish_exam(callback, user_id, state, "🛑 Պատճառ՝ ավարտվել է օգտատիրոջ հրահանգով")
    await _safe_delete_callback_message(callback)


@router.callback_query(F.data == "exam_exit")
async def exam_exit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Փակվեց")
    if callback.from_user:
        EXAM_SESSIONS.pop(callback.from_user.id, None)
    await state.clear()
    await _show_main_menu_in_place(callback)


@router.callback_query(F.data == "exam_back_main")
async def exam_back_main(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if callback.from_user:
        EXAM_SESSIONS.pop(callback.from_user.id, None)
    await state.clear()
    await _show_main_menu_in_place(callback)
