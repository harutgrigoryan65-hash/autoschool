# python -m unittest tests.test_exam_chat
"""Экзамен в чате целиком: настоящий диспетчер, а Telegram и база ненастоящие."""
import asyncio
import os
import unittest
from datetime import datetime
from unittest.mock import patch

for name in ("DB_NAME", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(name, "test")
os.environ.setdefault("BOT_TOKEN", "1:test")

from aiogram import Bot, Dispatcher  # noqa: E402
from aiogram.client.session.base import BaseSession  # noqa: E402
from aiogram.types import CallbackQuery, Chat, Message, Update, User  # noqa: E402

from bot.activity_middleware import OnePressMiddleware  # noqa: E402
from handlers import exam_mode  # noqa: E402
from tests.test_web_exam import FakeDb  # noqa: E402

USER = User(id=7, is_bot=False, first_name="U")
CHAT = Chat(id=7, type="private")


class FakeTelegram(BaseSession):
    """Помнит, какие сообщения остались в чате."""

    def __init__(self):
        super().__init__()
        self.chat = {}
        self.last = 100

    async def make_request(self, bot, method, timeout=None):
        await asyncio.sleep(0.001)
        name = type(method).__name__
        if name in ("SendMessage", "SendPhoto"):
            self.last += 1
            self.chat[self.last] = getattr(method, "text", None) or method.caption
            return self.message(self.last)
        if name == "DeleteMessage":
            return bool(self.chat.pop(method.message_id, None))
        if name in ("EditMessageText", "EditMessageCaption"):
            self.chat[method.message_id] = getattr(method, "text", None) or method.caption
        return True

    def message(self, number):
        return Message(message_id=number, date=datetime.now(), chat=CHAT, text=self.chat.get(number, ""))

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self):
        pass


class ExamChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = FakeDb()
        self.saved = []
        questions = [{"id": i, "test": 1, "question": f"q{i}", "answers": ["a", "b"], "correct": 1, "image": None} for i in range(1, 21)]
        fakes = {
            "fetch_questions_by_test_number": lambda number: list(questions),
            "should_shuffle_for_user": lambda user: False,
            "get_user_exam_auto_next": lambda user: False,
            "get_user_language": lambda *args: "hy",
            "get_gemini_settings": lambda: {},
            "get_auto_ai_after_wrong_enabled": lambda: False,
            "_can_use_ai": lambda user: False,
            "record_exam_attempt": lambda **row: self.saved.append(row),
            **{name: getattr(self.db, name) for name in (
                "start_active_exam", "get_active_exam", "add_active_exam_answer", "close_active_exam")},
        }
        for name, value in fakes.items():
            patcher = patch.object(exam_mode, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.telegram = FakeTelegram()
        self.restart()

    def restart(self):
        """Как после выкладки: память бота пустая, сообщения и база на месте."""
        exam_mode.EXAM_SESSIONS.clear()
        exam_mode.QUESTION_MESSAGES.clear()
        exam_mode.router._parent_router = None
        self.bot = Bot("1:test", session=self.telegram)
        self.dispatcher = Dispatcher()
        self.dispatcher.callback_query.middleware(OnePressMiddleware())
        self.dispatcher.include_router(exam_mode.router)

    async def press(self, message_id, data):
        call = CallbackQuery(id="1", from_user=USER, chat_instance="1", data=data, message=self.telegram.message(message_id))
        await self.dispatcher.feed_update(self.bot, Update(update_id=1, callback_query=call))

    def questions(self):
        return [number for number, text in self.telegram.chat.items() if "q" in text and "Հարց" in text]

    async def start(self):
        self.telegram.chat[1] = "test info"
        await self.press(1, "exam_start:1")
        [question] = self.questions()
        return question

    async def test_only_the_current_question_stays(self):
        shown = await self.start()
        for i in range(20):
            await self.press(shown, f"exam_ans:{i}:1")
            if i < 19:
                await self.press(shown, "exam_next")
                [shown] = self.questions()
                self.assertIn(f"{i + 2}/20", self.telegram.chat[shown])
        self.assertEqual([(row["score"], row["passed"]) for row in self.saved], [(20, True)])

    async def test_double_press_on_continue_gives_one_question(self):
        await self.start()
        self.telegram.chat[50] = "list"
        await asyncio.gather(self.press(50, "exam_resume"), self.press(50, "exam_resume"))
        self.assertEqual(len(self.questions()), 1)

    async def test_buttons_work_after_restart(self):
        shown = await self.start()
        self.restart()
        await self.press(shown, "exam_ans:0:1")
        await self.press(shown, "exam_next")
        [shown] = self.questions()
        self.assertIn("2/20", self.telegram.chat[shown])

    async def test_old_question_is_replaced_by_the_current_one(self):
        old = await self.start()
        started = self.db.get_active_exam(7)["started"]
        for i in range(4):
            self.db.add_active_exam_answer(7, started, i, 1)  # ответы на сайте
        await self.press(old, "exam_ans:0:1")
        [shown] = self.questions()
        self.assertNotIn(old, self.telegram.chat)
        self.assertIn("5/20", self.telegram.chat[shown])
        self.assertEqual(len(self.db.get_active_exam(7)["answers"]), 4)

    async def test_finish_removes_the_question(self):
        shown = await self.start()
        await self.press(shown, "exam_finish_now")
        self.assertEqual(self.questions(), [])
        self.assertEqual(len(self.saved), 1)


if __name__ == "__main__":
    unittest.main()
