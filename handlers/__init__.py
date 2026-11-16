from aiogram import Router
from handlers.start import router as start_router
from handlers.random_mode import router as random_mode_router
from handlers.exam_mode import router as exam_mode_router
from handlers.duel_mode import router as duel_mode_router
from handlers.cabinet_mode import router as cabinet_mode_router
from handlers.admin_mode import router as admin_mode_router

router = Router()
router.include_router(start_router)
router.include_router(random_mode_router)
router.include_router(exam_mode_router)
router.include_router(duel_mode_router)
router.include_router(cabinet_mode_router)
router.include_router(admin_mode_router)
