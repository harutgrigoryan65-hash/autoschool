# python -m unittest tests.test_keyboards
import os
import unittest

for name in ("DB_NAME", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(name, "test")
os.environ.setdefault("BOT_TOKEN", "1:test")

from aiogram.types import InlineKeyboardButton  # noqa: E402

from handlers import duel_mode, exam_mode, random_mode  # noqa: E402
from keyboards.answers import BUTTON_ANSWER_LIMIT  # noqa: E402

SHORT = {"id": 5, "test": 1, "question": "q", "answers": ["yes ", "no"], "correct": 0}
LONG = {**SHORT, "answers": ["yes", "n" * (BUTTON_ANSWER_LIMIT + 1), "x"]}


def texts(keyboard):
    return [[button.text for button in row] for row in keyboard.inline_keyboard]


def data(keyboard):
    return [button.callback_data for row in keyboard.inline_keyboard for button in row]


class AnswerButtonTests(unittest.TestCase):
    def test_short_answers_are_on_buttons_and_not_in_text(self):
        keyboard = exam_mode._build_exam_answers_keyboard(3, SHORT["answers"], True)
        self.assertEqual(texts(keyboard)[:2], [["1. yes"], ["2. no"]])
        self.assertEqual(data(keyboard), ["exam_ans:3:0", "exam_ans:3:1", "exam_advice:3", "exam_finish_now"])
        self.assertEqual(exam_mode._build_exam_question_text(SHORT, 0, 20), "<b>Հարց 1/20</b>\nq")
        self.assertNotIn("yes", random_mode._build_question_text(SHORT))

    def test_long_answers_are_in_text_and_buttons_have_numbers(self):
        keyboard = exam_mode._build_exam_answers_keyboard(0, LONG["answers"], False)
        self.assertEqual(texts(keyboard)[0], ["1", "2", "3"])
        for text in (exam_mode._build_exam_question_text(LONG, 0, 20), random_mode._build_question_text(LONG)):
            for i, answer in enumerate(LONG["answers"], 1):
                self.assertIn(f"<b>{i}.</b> {answer}", text)

    def test_answers_stay_in_text_after_the_choice(self):
        for text in (exam_mode._build_exam_question_text(SHORT, 0, 20, 1), random_mode._build_question_text(SHORT, 1)):
            self.assertIn("🟢 yes", text)
            self.assertIn("🔴 no", text)

    def test_random_and_duel_use_the_same_buttons(self):
        self.assertEqual(data(random_mode.build_answers_keyboard(SHORT, 0))[:2], ["rnd:5:0", "rnd:5:1"])
        duel = duel_mode._question_keyboard("AB", 2, LONG["answers"])
        self.assertEqual(texts(duel)[0], ["1", "2", "3"])
        self.assertEqual(data(duel)[:3], ["duel_ans:AB:2:0", "duel_ans:AB:2:1", "duel_ans:AB:2:2"])

    def test_after_answer_next_is_the_main_button(self):
        scene = [InlineKeyboardButton(text="3D", callback_data="x")]
        keyboard = exam_mode._build_exam_result_keyboard(False, True, "exam_wrong_ai:0", scene)
        self.assertEqual(data(keyboard), ["exam_next", "x", "exam_wrong_ai:0", "exam_finish_now"])
        self.assertEqual(len(keyboard.inline_keyboard), 2)
        last = exam_mode._build_exam_result_keyboard(False, True, "exam_wrong_ai:19", scene, is_last=True)
        self.assertEqual(data(last), ["x"])
        self.assertEqual(texts(exam_mode._build_exam_result_keyboard(False, is_last=True)), [])


if __name__ == "__main__":
    unittest.main()
