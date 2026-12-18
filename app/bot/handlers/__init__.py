"""Сборка всех студенческих роутеров. Порядок важен: menu (fallback) — последним."""
from aiogram import Router

from app.bot.handlers import (
    auth, schedule, homework, attendance, cabinet, materials, campus, menu, teacher_onboard,
    teacher_broadcast, broadcast_fsm, mail,
)


def build_student_routers() -> list[Router]:
    return [
        auth.router,
        teacher_onboard.router,
        teacher_broadcast.router,
        broadcast_fsm.router,
        mail.router,
        schedule.router,
        homework.router,
        attendance.router,
        cabinet.router,
        materials.router,
        campus.router,
    ]


def build_menu_router() -> Router:
    return menu.router
