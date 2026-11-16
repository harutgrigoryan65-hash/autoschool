import asyncio

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from utils.db import get_connection, get_user_language, set_user_language
from utils.i18n import tr
from utils.ui import send_main_menu

router = Router()


def get_language_picker_keyboard(selected: str = "hy") -> InlineKeyboardMarkup:
	hy_text = "вњ… рџ‡¦рџ‡І" if selected == "hy" else "рџ‡¦рџ‡І ХЂХЎХµХҐЦЂХҐХ¶"
	ru_text = "вњ… рџ‡·рџ‡є" if selected == "ru" else "рџ‡·рџ‡є Р СѓСЃСЃРєРёР№"
	en_text = "вњ… рџ‡¬рџ‡§" if selected == "en" else "рџ‡¬рџ‡§ English"
	return InlineKeyboardMarkup(
		inline_keyboard=[
			[InlineKeyboardButton(text=hy_text, callback_data="start_lang:hy")],
			[InlineKeyboardButton(text=ru_text, callback_data="start_lang:ru")],
			[InlineKeyboardButton(text=en_text, callback_data="start_lang:en")],
		]
	)


def _has_explicit_language_choice(user_id: int) -> bool:
	with get_connection() as conn:
		with conn.cursor() as cur:
			cur.execute("SELECT language_code FROM user_settings WHERE user_id = %s", (user_id,))
			row = cur.fetchone()
			return bool(row and row[0])


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
	user_id = message.from_user.id if message.from_user else None
	telegram_lang = message.from_user.language_code if message.from_user else None
	lang = await asyncio.to_thread(get_user_language, user_id, telegram_lang) if user_id else "hy"
	chosen = await asyncio.to_thread(_has_explicit_language_choice, user_id) if user_id else False

	if not chosen:
		await message.answer(tr("cab_select_language", lang), reply_markup=get_language_picker_keyboard(lang))
		return
	await send_main_menu(message)


@router.callback_query(lambda c: c.data and c.data.startswith("start_lang:"))
async def process_start_language(callback):
	user_id = callback.from_user.id
	selected = callback.data.split(":", 1)[1]
	await asyncio.to_thread(set_user_language, user_id, selected)
	await callback.answer(tr("saved", selected))
	await send_main_menu(callback.message, user_id=user_id)


@router.message(F.text == "рџЋІ ХЉХЎХїХЎХ°ХЎХЇХЎХ¶ Х°ХЎЦЂЦЃХҐЦЂ")
@router.message(F.text == "рџ“ќ Х”Х¶Х¶ХёЦ‚Х©ХµХёЦ‚Х¶")
@router.message(F.text == "вљ”пёЏ 1v1 Х„Х«Х¶Х« Х­ХЎХІ")
@router.message(F.text == "вљ™пёЏ ФїХЎЦЂХЈХЎХѕХёЦЂХёЦ‚ХґХ¶ХҐЦЂ")
@router.message(F.text == "рџЊђ ФјХҐХ¦ХёЦ‚")
@router.message(F.text == "в„№пёЏ Х„ХҐЦЂ ХґХЎХЅХ«Х¶")
@router.message(F.text == "рџ‘¤ Ф±Х¶Х±Х¶ХЎХЇХЎХ¶ ХЇХЎХўХ«Х¶ХҐХї")
@router.message(F.text == "рџ‘¤ Ф±Х¶Х±Х¶ХЎХЇХЎХ¶ Х§Х»")
async def legacy_bottom_buttons(message: Message) -> None:
	await send_main_menu(message)
