from aiogram import Router

from app.bot.handlers.admin import (
    panel, homework, students, teachers, broadcast, schedule, disciplines, statistics, textbooks,
)
from app.bot.middlewares import IsAdmin


def build_admin_router() -> Router:
    """Админ-роутер целиком под фильтром IsAdmin; включает подмодули панели."""
    router = Router(name="admin")
    router.message.filter(IsAdmin())
    router.callback_query.filter(IsAdmin())
    router.include_router(panel.router)
    router.include_router(homework.router)
    router.include_router(schedule.router)
    router.include_router(students.router)
    router.include_router(teachers.router)
    router.include_router(broadcast.router)
    router.include_router(disciplines.router)
    router.include_router(statistics.router)
    router.include_router(textbooks.router)
    return router
