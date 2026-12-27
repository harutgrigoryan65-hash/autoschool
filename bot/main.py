import logging

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

from bot.activity_middleware import ActivityMiddleware, OnePressMiddleware
from handlers import router as main_router
from config import BOT_TOKEN

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


def create_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.message.middleware(ActivityMiddleware())
    dp.callback_query.middleware(OnePressMiddleware())
    dp.callback_query.middleware(ActivityMiddleware())
    dp.include_router(main_router)
    return dp


async def run_bot() -> None:
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = create_dispatcher()
    me = await bot.get_me()
    logger.info("Bot started: @%s (id=%s)", me.username, me.id)
    await dp.start_polling(bot)
