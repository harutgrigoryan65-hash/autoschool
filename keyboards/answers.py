"""Кнопки ответов, одинаковые для экзамена, случайных вопросов и игры 1v1."""

from aiogram.types import InlineKeyboardButton

# Столько знаков помещается на кнопке во всю ширину на iPhone mini вместе с номером.
BUTTON_ANSWER_LIMIT = 28


def answers_on_buttons(answers: list[str]) -> bool:
    """Все ответы короткие: пишем их на самих кнопках, а в тексте вопроса не повторяем."""
    return all(len(answer.strip()) <= BUTTON_ANSWER_LIMIT for answer in answers)


def answer_rows(answers: list[str], callback_prefix: str) -> list[list[InlineKeyboardButton]]:
    on_buttons = answers_on_buttons(answers)
    buttons = [
        InlineKeyboardButton(
            text=f"{i + 1}. {answer.strip()}" if on_buttons else str(i + 1),
            callback_data=f"{callback_prefix}:{i}",
            style="primary",
        )
        for i, answer in enumerate(answers)
    ]
    return [[button] for button in buttons] if on_buttons else [buttons]


def answer_lines(answers: list[str]) -> list[str]:
    """Ответы в тексте вопроса: пусто, если они уже на кнопках."""
    if answers_on_buttons(answers):
        return []
    return ["", *(f"<b>{i}.</b> {answer}" for i, answer in enumerate(answers, 1))]


def next_button(callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text="Հաջորդ հարց ▶", callback_data=callback_data, style="primary")
