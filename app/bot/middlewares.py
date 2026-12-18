from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.filters import BaseFilter
from aiogram.types import Message, CallbackQuery, TelegramObject
from sqlalchemy import select

from app.core import beta as core_beta
from app.core.config import ADMIN_IDS
from app.core.database import AsyncSessionLocal
from app.core.identity import is_owner
from app.models.models import User, SystemSetting


def _is_admin(user: User | None, tg_id: int) -> bool:
    role = (user.role if user else None) or ""
    return bool(
        user
        and (
            role in ("admin", "uch_otdel", "director", "founder")
            or (user.tg_id and user.tg_id in ADMIN_IDS)
            or tg_id in ADMIN_IDS
        )
    )


def _is_staff(user: User | None, tg_id: int) -> bool:
    """Староста/уч. отдел — сводка посещаемости и staff-функции своей группы."""
    role = (user.role if user else None) or ""
    return _is_admin(user, tg_id) or bool(user and role in ("starosta", "zam_starosta"))


async def effective_user(session, tg_id: int) -> tuple[User | None, User | None]:
    """(эффективный пользователь, настоящий). Обычно один и тот же; в бета-режиме тестировщик может «войти как»
    другой человек — тогда эффективный = он, настоящий = тестировщик."""
    real = (await session.execute(select(User).where(User.tg_id == tg_id))).scalar_one_or_none()
    if real is not None and core_beta.is_tester(real):
        target_id = core_beta.impersonated_id(real.id)
        if target_id:
            target = await session.get(User, target_id)
            if target is not None:
                return target, real
            core_beta.set_impersonation(real.id, None)
    return real, real


async def _maintenance_text(session) -> str | None:
    res = await session.execute(select(SystemSetting).where(SystemSetting.key == "maintenance"))
    s = res.scalar_one_or_none()
    if not s or s.value != "true":
        return None
    until = (await session.execute(
        select(SystemSetting).where(SystemSetting.key == "maint_until")
    )).scalar_one_or_none()
    if until and until.value:
        return f"🛠 <b>Ведутся технические работы</b> (до {until.value}). Попробуй позже."
    return "🛠 <b>Ведутся технические работы</b>. Попробуй позже."


class AuthMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = getattr(event, "from_user", None)
        if not tg_user or tg_user.is_bot:
            return await handler(event, data)
        tg_id = tg_user.id

        async with AsyncSessionLocal() as session:
            user, real_user = await effective_user(session, tg_id)

            # ЖЕЛЕЗНЫЙ ФИКС: если это админ, а записи в новой базе нет — создаем сразу:
            if not user and tg_id in ADMIN_IDS:
                from app.core.groups import all_group_names
                home = (all_group_names() or ["all"])[0]
                from app.core.config import OWNER_IDS
                user = User(
                    tg_id=tg_id,
                    full_name="Создатель" if tg_id in OWNER_IDS else f"Администратор {tg_id}",
                    role="student" if tg_id in OWNER_IDS else "uch_otdel",
                    is_vip=False,
                    group_name=home,
                )
                session.add(user)
                await session.commit()
                await session.refresh(user)
                real_user = user

            if user is not None:
                from app.core.roles import attach_access_context
                await attach_access_context(session, user)

        if user is not None and user is real_user:
            # статистика создателей: действие в боте (ошибки записи глотаются внутри). «Войти как» не считаем.
            from app.services.usage import record_bot_event
            await record_bot_event(user)

        data["user"] = user
        data["real_user"] = real_user
        data["is_admin"] = _is_admin(user, tg_id)
        data["is_staff"] = _is_staff(user, tg_id)
        data["is_owner"] = is_owner(user)
        return await handler(event, data)

class IsAdmin(BaseFilter):
    """Фильтр админ-роутера: роль admin из БД или вхождение в ADMIN_IDS (с учётом бета-«войти как»)."""

    async def __call__(self, event: TelegramObject) -> bool:
        tg_user = getattr(event, "from_user", None)
        if not tg_user:
            return False
        async with AsyncSessionLocal() as session:
            user, real = await effective_user(session, tg_user.id)
        if user is real and tg_user.id in ADMIN_IDS:
            return True
        return bool(user and (user.role or "") in ("admin", "uch_otdel", "director", "founder"))


class IsStaff(BaseFilter):
    """Староста или уч. отдел."""

    async def __call__(self, event: TelegramObject) -> bool:
        tg_user = getattr(event, "from_user", None)
        if not tg_user:
            return False
        async with AsyncSessionLocal() as session:
            user, real = await effective_user(session, tg_user.id)
        if user is real and tg_user.id in ADMIN_IDS:
            return True
        role = (user.role if user else None) or ""
        return bool(
            user
            and (
                role in ("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta")
                or (user.tg_id and user.tg_id in ADMIN_IDS)
            )
        )


def now_msk():
    from app.services.schedule_utils import now as su_now
    return su_now()
