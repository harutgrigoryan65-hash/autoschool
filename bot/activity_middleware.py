import asyncio
import time

from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import SUPER_ADMIN_IDS
from utils.db import upsert_user_presence


class OnePressMiddleware(BaseMiddleware):
    """Пока нажатие обрабатывается, повторное нажатие той же кнопки пропускается."""

    def __init__(self) -> None:
        self._busy: set[tuple] = set()

    async def __call__(self, handler, event: CallbackQuery, data: dict):
        message_id = event.message.message_id if event.message else event.inline_message_id
        key = (event.from_user.id, message_id, (event.data or "").split(":")[0])
        if key in self._busy:
            await event.answer()
            return None
        self._busy.add(key)
        try:
            return await handler(event, data)
        finally:
            self._busy.discard(key)


class ActivityMiddleware(BaseMiddleware):
    _UPDATE_INTERVAL_SECONDS = 20.0
    _last_presence_update: dict[int, float] = {}

    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = None
        last_action = None

        if isinstance(event, Message):
            user = event.from_user
            last_action = (event.text or event.caption or "").strip()[:250] or "message"
        elif isinstance(event, CallbackQuery):
            user = event.from_user
            last_action = f"cb:{(event.data or '').strip()[:240]}"

        if user:
            role = "super_admin" if user.id in SUPER_ADMIN_IDS else "user"
            state_name = "-"
            state_obj = data.get("state")
            if isinstance(state_obj, FSMContext):
                state_value = await state_obj.get_state()
                state_name = state_value or "-"

            full_name = " ".join(part for part in [user.first_name, user.last_name] if part).strip()
            try:
                now = time.monotonic()
                last_update = self._last_presence_update.get(user.id, 0.0)
                if now - last_update >= self._UPDATE_INTERVAL_SECONDS:
                    self._last_presence_update[user.id] = now
                    asyncio.create_task(
                        asyncio.to_thread(
                            upsert_user_presence,
                            user_id=user.id,
                            username=user.username,
                            full_name=full_name,
                            role=role,
                            current_state=state_name,
                            last_action=last_action,
                        )
                    )
            except Exception:
                pass

        return await handler(event, data)
