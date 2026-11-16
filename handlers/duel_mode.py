import asyncio
import random
import string
import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.states import DuelFlow
from utils.db import (
    fetch_questions_by_test_number,
    fetch_test_numbers,
    get_duel_win_reward_quota,
    grant_duel_winner_ai_reward,
)
from utils.ui import send_main_menu

router = Router()

DUEL_ROOMS: dict[str, dict] = {}
PLAYER_ROOM: dict[int, str] = {}


def _duel_menu_keyboard(in_room: bool, room_code: str | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if in_room and room_code:
        rows.append([InlineKeyboardButton(text=f"🚪 Դուրս գալ սենյակից ({room_code})", callback_data=f"duel_leave:{room_code}")])
    else:
        rows.append([InlineKeyboardButton(text="➕ Ստեղծել սենյակ", callback_data="duel_create")])
        rows.append([InlineKeyboardButton(text="🔑 Մուտք գործել կոդով", callback_data="duel_join")])
    rows.append([InlineKeyboardButton(text="🏠 Հետ", callback_data="duel_back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _room_keyboard(code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚪 Դուրս գալ սենյակից", callback_data=f"duel_leave:{code}")],
        ]
    )


def _post_round_keyboard(code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭️ Սկսել նոր ռաունդ (SKIP)", callback_data=f"duel_skip_round:{code}")],
            [InlineKeyboardButton(text="▶️ Շարունակել", callback_data=f"duel_continue_round:{code}")],
            [InlineKeyboardButton(text="🚪 Դուրս գալ սենյակից", callback_data=f"duel_leave:{code}")],
        ]
    )


def _question_keyboard(code: str, q_index: int, answers: list[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for i, _ in enumerate(answers):
        rows.append([InlineKeyboardButton(text=f"{i + 1}", callback_data=f"duel_ans:{code}:{q_index}:{i}")])
    rows.append([InlineKeyboardButton(text="⏭️ SKIP ռաունդ", callback_data=f"duel_live_skip:{code}")])
    rows.append([InlineKeyboardButton(text="🚪 Դուրս գալ սենյակից", callback_data=f"duel_leave:{code}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _answers_text(answers: list[str]) -> str:
    lines = ["Պատասխաններ՝"]
    for i, ans in enumerate(answers, 1):
        lines.append(f"{i}) {ans}")
    return "\n".join(lines)


def _new_room_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(100):
        code = "".join(random.choice(alphabet) for _ in range(6))
        if code not in DUEL_ROOMS:
            return code
    return str(int(time.time()))[-6:]


def _close_room(code: str) -> None:
    room = DUEL_ROOMS.pop(code, None)
    if not room:
        return
    task = room.get("task")
    if task and not task.done():
        task.cancel()
    for uid in [room.get("host_id"), room.get("guest_id")]:
        if isinstance(uid, int):
            PLAYER_ROOM.pop(uid, None)


async def _send_to_room(bot, room: dict, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    for uid in [room.get("host_id"), room.get("guest_id")]:
        if isinstance(uid, int):
            try:
                await bot.send_message(uid, text, reply_markup=reply_markup)
            except Exception:
                pass


async def _send_question(bot, room: dict, user_id: int) -> None:
    pdata = room["players"].get(user_id)
    if not pdata:
        return

    q_index = pdata["index"]
    questions = room["questions"]
    if q_index >= len(questions):
        return

    q = questions[q_index]
    total = len(questions)
    text = (
        f"⚔️ Դուել • TEST {room['test_number']}\n"
        f"Ռաունդ {room.get('round', 1)}\n"
        f"Հարց {q_index + 1}/{total}\n"
        f"Ճիշտ՝ {pdata['correct']} | Սխալ՝ {pdata['wrong']}\n\n"
        f"{q['question']}\n\n"
        f"{_answers_text(q['answers'])}"
    )
    keyboard = _question_keyboard(room["code"], q_index, q["answers"])

    try:
        if q.get("image"):
            await bot.send_photo(user_id, photo=q["image"], caption=text, reply_markup=keyboard)
        else:
            await bot.send_message(user_id, text, reply_markup=keyboard)
    except Exception:
        await bot.send_message(user_id, text, reply_markup=keyboard)


async def _start_round(bot, room: dict) -> bool:
    tests = fetch_test_numbers()
    if not tests:
        await _send_to_room(bot, room, "❌ Հասանելի թեստեր չկան")
        return False

    test_number = random.choice(tests)
    questions = fetch_questions_by_test_number(test_number)
    if not questions:
        await _send_to_room(bot, room, "❌ Ընտրված թեստում հարցեր չկան")
        return False

    now_ts = time.time()
    room["status"] = "active"
    room["test_number"] = test_number
    room["questions"] = questions
    room["round"] = int(room.get("round", 0)) + 1
    room["next_round_votes"] = {}
    room["players"] = {
        room["host_id"]: {"index": 0, "correct": 0, "wrong": 0, "start_ts": now_ts, "finish_ts": None},
        room["guest_id"]: {"index": 0, "correct": 0, "wrong": 0, "start_ts": now_ts, "finish_ts": None},
    }

    reward = get_duel_win_reward_quota()
    reward_line = f"\n🎁 Հաղթողի պարգև՝ +{reward} AI գեներացիա" if reward > 0 else ""
    await _send_to_room(
        bot,
        room,
        f"🚀 Ռաունդ {room['round']} սկսվեց! TEST {test_number}\n🤖 Այս ռեժիմում AI-ը անջատված է։{reward_line}",
    )
    await _send_question(bot, room, room["host_id"])
    await _send_question(bot, room, room["guest_id"])
    return True


async def _finish_round(bot, code: str, forced_winner_id: int | None = None, reason: str | None = None) -> None:
    room = DUEL_ROOMS.get(code)
    if not room:
        return

    p1 = room["players"].get(room["host_id"])
    p2 = room["players"].get(room["guest_id"])
    if not p1 or not p2:
        _close_room(code)
        return

    def duration(p: dict) -> float:
        return max(0.0, float(p["finish_ts"] or time.time()) - float(p["start_ts"] or time.time()))

    d1 = duration(p1)
    d2 = duration(p2)

    if forced_winner_id is not None:
        winner_id = forced_winner_id
    else:
        if p1["correct"] > p2["correct"]:
            winner_id = room["host_id"]
        elif p2["correct"] > p1["correct"]:
            winner_id = room["guest_id"]
        else:
            if d1 < d2:
                winner_id = room["host_id"]
            elif d2 < d1:
                winner_id = room["guest_id"]
            else:
                winner_id = None

    summary = (
        f"🏁 Ռաունդ {room.get('round', 1)} ավարտվեց • TEST {room['test_number']}\n\n"
        f"Խաղացող 1 ({room['host_id']}): {p1['correct']} ճիշտ, {d1:.1f} վրկ\n"
        f"Խաղացող 2 ({room['guest_id']}): {p2['correct']} ճիշտ, {d2:.1f} վրկ\n\n"
    )
    if reason:
        summary += f"ℹ️ {reason}\n"

    reward_note = ""
    if winner_id is None:
        summary += "🤝 Ոչ-ոքի"
    else:
        summary += f"🏆 Հաղթող՝ {winner_id}"
        reward_amount, new_quota = grant_duel_winner_ai_reward(int(winner_id))
        if reward_amount > 0:
            reward_note = (
                f"\n🎁 Հաղթողը ստացավ +{reward_amount} AI գեներացիա։"
                f"\n🤖 Նոր AI բալանս՝ {new_quota}"
            )
            summary += reward_note

    room["status"] = "post_round"
    room["next_round_votes"] = {
        room["host_id"]: None,
        room["guest_id"]: None,
    }

    await _send_to_room(
        bot,
        room,
        summary + "\n\nԸնտրեք՝\n• SKIP = նոր ռաունդ\n• Շարունակել = սպասել մրցակցին",
        reply_markup=_post_round_keyboard(code),
    )


def _get_impossible_winner(room: dict) -> tuple[int, str] | None:
    """Return forced winner when opponent can no longer overtake mathematically."""
    total = len(room.get("questions") or [])
    if total <= 0:
        return None

    host_id = room["host_id"]
    guest_id = room["guest_id"]
    host = room["players"].get(host_id)
    guest = room["players"].get(guest_id)
    if not host or not guest:
        return None

    host_remaining = max(0, total - int(host.get("index", 0)))
    guest_remaining = max(0, total - int(guest.get("index", 0)))

    host_max_possible = int(host.get("correct", 0)) + host_remaining
    guest_max_possible = int(guest.get("correct", 0)) + guest_remaining

    host_correct = int(host.get("correct", 0))
    guest_correct = int(guest.get("correct", 0))

    # Եթե հյուր խաղացողը նույնիսկ տեսականորեն չի կարող անցնել հոստին
    if guest_max_possible < host_correct:
        return host_id, "Մրցակիցը այլևս չի կարող քեզ առաջ անցնել միավորներով։"

    # Եթե հոստ խաղացողը նույնիսկ տեսականորեն չի կարող անցնել հյուրին
    if host_max_possible < guest_correct:
        return guest_id, "Մրցակիցը այլևս չի կարող քեզ առաջ անցնել միավորներով։"

    return None


async def _countdown_then_start(bot, code: str) -> None:
    try:
        for sec in range(5, 0, -1):
            room = DUEL_ROOMS.get(code)
            if not room or room.get("status") != "countdown":
                return
            await _send_to_room(bot, room, f"⏳ Մեկնարկը {sec} վրկ հետո...", reply_markup=_room_keyboard(code))
            await asyncio.sleep(1)

        room = DUEL_ROOMS.get(code)
        if not room or room.get("status") != "countdown":
            return
        ok = await _start_round(bot, room)
        if not ok:
            _close_room(code)
    except Exception:
        room = DUEL_ROOMS.get(code)
        if room:
            await _send_to_room(bot, room, "❌ Դուելի մեկնարկի սխալ")
        _close_room(code)


@router.callback_query(F.data == "menu_duel")
async def menu_duel(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user or not callback.message:
        return

    user_id = callback.from_user.id
    code = PLAYER_ROOM.get(user_id)

    reward = get_duel_win_reward_quota()
    reward_hint = f"\n🎁 Հաղթողի պարգև՝ +{reward} AI գեներացիա" if reward > 0 else ""

    if code and code in DUEL_ROOMS:
        room = DUEL_ROOMS.get(code)
        mode_hint = "Դու արդեն խաղի մեջ ես։" if room and room.get("status") == "active" else "Դու արդեն սենյակում ես։"
        text = (
            "⚔️ <b>1v1 մինի խաղ</b>\n\n"
            f"Դու արդեն սենյակում ես՝ <code>{code}</code>\n"
            f"{mode_hint}\n"
            f"Սպասիր երկրորդ խաղացողին կամ դուրս եկ սենյակից։{reward_hint}"
        )
        keyboard = _duel_menu_keyboard(in_room=True, room_code=code)
    else:
        text = (
            "⚔️ <b>1v1 մինի խաղ</b>\n\n"
            "• Ստեղծիր սենյակ\n"
            "• Կոդը ուղարկիր ընկերոջդ\n"
            "• Միանալուց հետո մեկնարկը 5 վրկ հետո\n"
            "• Ով նույն թեստը ավելի արագ անցնի՝ նա հաղթում է\n"
            "• 🤖 Այս ռեժիմում AI-ը անջատված է"
            f"{reward_hint}"
        )
        keyboard = _duel_menu_keyboard(in_room=False)

    try:
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(text, reply_markup=keyboard)
        else:
            await callback.message.edit_text(text, reply_markup=keyboard)
    except Exception:
        await callback.message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data == "duel_create")
async def duel_create(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user or not callback.message:
        return

    user_id = callback.from_user.id
    if user_id in PLAYER_ROOM:
        code = PLAYER_ROOM[user_id]
        await callback.answer(f"Դու արդեն սենյակում ես՝ {code}", show_alert=True)
        await callback.message.answer(
            f"Դու արդեն սենյակում ես՝ <code>{code}</code>",
            reply_markup=_room_keyboard(code),
        )
        return

    code = _new_room_code()
    room = {
        "code": code,
        "host_id": user_id,
        "guest_id": None,
        "status": "waiting",
        "round": 0,
        "test_number": None,
        "questions": [],
        "players": {},
        "next_round_votes": {},
        "task": None,
    }
    DUEL_ROOMS[code] = room
    PLAYER_ROOM[user_id] = code

    text = (
        "✅ Սենյակը ստեղծված է\n\n"
        f"Սենյակի կոդը՝ <code>{code}</code>\n"
        "Ուղարկիր կոդը երկրորդ խաղացողին։\n"
        "Երբ նա միանա՝ կսկսվի 5 վրկ հետհաշվարկ։"
    )
    await callback.message.answer(text, reply_markup=_room_keyboard(code))


@router.callback_query(F.data == "duel_join")
async def duel_join(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not callback.from_user or not callback.message:
        return

    if callback.from_user.id in PLAYER_ROOM:
        await callback.answer("Նախ դուրս եկ գործող սենյակից", show_alert=True)
        code = PLAYER_ROOM.get(callback.from_user.id)
        if code:
            await callback.message.answer(
                f"Դու արդեն սենյակում ես՝ <code>{code}</code>",
                reply_markup=_room_keyboard(code),
            )
        return

    await state.set_state(DuelFlow.waiting_room_code)
    await callback.message.answer("Մուտքագրիր սենյակի կոդը (6 նիշ)։")


@router.message(StateFilter(DuelFlow.waiting_room_code))
async def duel_join_by_code(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        await state.clear()
        return

    user_id = message.from_user.id
    code = (message.text or "").strip().upper()
    await state.clear()

    if user_id in PLAYER_ROOM:
        await message.answer("Նախ դուրս եկ գործող սենյակից")
        return

    room = DUEL_ROOMS.get(code)
    if not room:
        await message.answer("❌ Սենյակը չի գտնվել")
        return

    if room.get("status") != "waiting" or room.get("guest_id") is not None:
        await message.answer("❌ Սենյակն արդեն զբաղված է")
        return

    if room["host_id"] == user_id:
        await message.answer("❌ Չես կարող միանալ քո սենյակին")
        return

    room["guest_id"] = user_id
    room["status"] = "countdown"
    PLAYER_ROOM[user_id] = code

    await _send_to_room(message.bot, room, f"✅ Խաղացողը միացավ սենյակին <code>{code}</code>", reply_markup=_room_keyboard(code))
    room["task"] = asyncio.create_task(_countdown_then_start(message.bot, code))


@router.callback_query(F.data.startswith("duel_leave:"))
async def duel_leave(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    user_id = callback.from_user.id
    code = callback.data.split(":", 1)[1]
    room = DUEL_ROOMS.get(code)
    if not room:
        await callback.answer("Սենյակն արդեն փակվել է", show_alert=True)
        PLAYER_ROOM.pop(user_id, None)
        return

    if user_id not in (room.get("host_id"), room.get("guest_id")):
        await callback.answer("Դու այս սենյակում չես", show_alert=True)
        return

    other_id = room.get("guest_id") if user_id == room.get("host_id") else room.get("host_id")

    if room.get("status") == "active" and isinstance(other_id, int):
        try:
            await callback.bot.send_message(other_id, "🏆 Մրցակիցը դուրս եկավ սենյակից։ Դու հաղթեցիր։")
        except Exception:
            pass
    elif isinstance(other_id, int):
        try:
            await callback.bot.send_message(other_id, "ℹ️ Մրցակիցը դուրս եկավ։ Սենյակը փակվեց։")
        except Exception:
            pass

    _close_room(code)

    if callback.message:
        await callback.message.answer("Դու դուրս եկար սենյակից։")


@router.callback_query(F.data.startswith("duel_ans:"))
async def duel_answer(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    parts = callback.data.split(":")
    if len(parts) != 4:
        return

    _, code, q_index_raw, choice_raw = parts
    room = DUEL_ROOMS.get(code)
    if not room or room.get("status") != "active":
        await callback.answer("Խաղը ակտիվ չէ", show_alert=True)
        return

    user_id = callback.from_user.id
    pdata = room.get("players", {}).get(user_id)
    if not pdata:
        await callback.answer("Դու այս խաղի մասնակից չես", show_alert=True)
        return

    q_index = int(q_index_raw)
    choice = int(choice_raw)

    if pdata["finish_ts"] is not None:
        await callback.answer("Դու արդեն ավարտել ես թեստը")
        return

    if pdata["index"] != q_index:
        await callback.answer("Այս հարցն արդեն փակված է")
        return

    q = room["questions"][q_index]
    if choice == int(q["correct"]):
        pdata["correct"] += 1
        await callback.answer("✅ Ճիշտ")
    else:
        pdata["wrong"] += 1
        await callback.answer("❌ Սխալ")

    pdata["index"] += 1
    if pdata["index"] >= len(room["questions"]):
        pdata["finish_ts"] = time.time()
        await callback.message.answer("🏁 Դու ավարտեցիր թեստը։ Սպասում ենք երկրորդ խաղացողին...")

    # Վաղ ավարտ՝ եթե մյուս խաղացողին արդեն հնարավոր չէ առաջ անցնել
    impossible = _get_impossible_winner(room)
    if impossible is not None:
        winner_id, reason = impossible
        now_ts = time.time()
        for uid in (room["host_id"], room["guest_id"]):
            p = room["players"].get(uid)
            if p is not None and p.get("finish_ts") is None:
                p["finish_ts"] = now_ts
        await _finish_round(callback.bot, code, forced_winner_id=winner_id, reason=reason)
        return

    if pdata["finish_ts"] is None:
        await _send_question(callback.bot, room, user_id)
    else:
        # արդեն ավարտել է
        pass

    host_done = room["players"][room["host_id"]]["finish_ts"] is not None
    guest_done = room["players"][room["guest_id"]]["finish_ts"] is not None
    if host_done and guest_done:
        await _finish_round(callback.bot, code)


@router.callback_query(F.data.startswith("duel_live_skip:"))
async def duel_live_skip(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    code = callback.data.split(":", 1)[1]
    room = DUEL_ROOMS.get(code)
    if not room or room.get("status") != "active":
        await callback.answer("Խաղը ակտիվ չէ", show_alert=True)
        return

    if callback.from_user.id not in (room.get("host_id"), room.get("guest_id")):
        await callback.answer("Դու այս խաղի մասնակից չես", show_alert=True)
        return

    await _finish_round(callback.bot, code, reason="Խաղացողներից մեկը սեղմեց SKIP։")


@router.callback_query(F.data.startswith("duel_skip_round:"))
async def duel_skip_round(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    code = callback.data.split(":", 1)[1]
    room = DUEL_ROOMS.get(code)
    if not room or room.get("status") != "post_round":
        await callback.answer("Այս պահին քվեարկություն չկա", show_alert=True)
        return

    user_id = callback.from_user.id
    if user_id not in (room.get("host_id"), room.get("guest_id")):
        await callback.answer("Դու այս սենյակում չես", show_alert=True)
        return

    room["next_round_votes"][user_id] = "skip"
    host_vote = room["next_round_votes"].get(room["host_id"])
    guest_vote = room["next_round_votes"].get(room["guest_id"])

    if host_vote == "skip" and guest_vote == "skip":
        await _send_to_room(callback.bot, room, "✅ Երկուսն էլ ընտրեցին SKIP։ Սկսում ենք նոր ռաունդ։")
        ok = await _start_round(callback.bot, room)
        if not ok:
            _close_room(code)
        return

    await callback.message.answer("⏳ Քո ընտրությունը գրանցվեց։ Սպասում ենք մրցակցին...")


@router.callback_query(F.data.startswith("duel_continue_round:"))
async def duel_continue_round(callback: CallbackQuery) -> None:
    await callback.answer()
    if not callback.from_user:
        return

    code = callback.data.split(":", 1)[1]
    room = DUEL_ROOMS.get(code)
    if not room or room.get("status") != "post_round":
        await callback.answer("Այս պահին քվեարկություն չկա", show_alert=True)
        return

    user_id = callback.from_user.id
    if user_id not in (room.get("host_id"), room.get("guest_id")):
        await callback.answer("Դու այս սենյակում չես", show_alert=True)
        return

    room["next_round_votes"][user_id] = "continue"
    await callback.message.answer(
        "▶️ Դու ընտրեցիր շարունակել։\n"
        "Եթե հետո ուզես նոր ռաունդ, սեղմիր SKIP։",
        reply_markup=_post_round_keyboard(code),
    )


@router.callback_query(F.data == "duel_back_main")
async def duel_back_main(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    if callback.message:
        await send_main_menu(callback.message, user_id=callback.from_user.id if callback.from_user else None)
