from aiogram.fsm.state import State, StatesGroup


class ExamFlow(StatesGroup):
    in_progress = State()


class AdminFlow(StatesGroup):
    waiting_default_ai_quota = State()
    waiting_greeting_text = State()
    waiting_greeting_photo = State()
    waiting_gemini_api_key = State()
    waiting_gemini_model = State()
    waiting_about_text = State()
    waiting_about_photo = State()
    waiting_ai_quota = State()
    waiting_developer_contact = State()
    waiting_for_user_id_search = State()
    waiting_duel_win_reward = State()
    waiting_broadcast_all_text = State()
    waiting_broadcast_user_id = State()
    waiting_broadcast_user_text = State()


class DuelFlow(StatesGroup):
    waiting_room_code = State()
