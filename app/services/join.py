"""Вход по ссылке-приглашению группы — замена раздаче личных кодов.

Основная ссылка для чата: `{WEBAPP_URL}/join/{token}` (кнопки Telegram / MAX / сайт).
Запасные диплинки: `t.me/<бот>?start=join_<токен>` и `max.ru/<бот>?start=join_<токен>`.
Человек в боте выбирает себя из списка группы (ещё не привязанные) либо вводит ФИО. Дальше по режиму:
  off      — ссылка не работает;
  approve  — заявку подтверждает староста/админ одним нажатием (по умолчанию);
  auto     — выбор себя из списка привязывает сразу (риск: любой со ссылкой может занять свободное имя);
             заявка с вручную введённым ФИО в любом режиме требует подтверждения.
Личные коды остаются запасным путём (вход на сайте, старый онбординг).
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.groups import can_access_scope, group_exists, is_global_admin
from app.core.identity import RateLimiter, is_owner
from app.core.seed_data import normalize_fio
from app.models.models import Group, JoinRequest, User, UserIdentity

logger = logging.getLogger(__name__)

JOIN_MODES = ("off", "approve", "auto")
JOIN_PROVIDERS = ("telegram", "max")
MAX_PENDING_PER_TG = 3
ROSTER_LIMIT = 60

# Перебор токенов/заявок: неудачные открытия ссылок и спам заявками (процесс один — лимитер в памяти)
bad_token_limiter = RateLimiter(limit=10, window_sec=600)
request_limiter = RateLimiter(limit=6, window_sec=3600)


class JoinError(Exception):
    """Ошибка, текст которой можно показать человеку."""


async def can_decide_join(db: AsyncSession, decider: User, group_name: str) -> bool:
    """Создатель / уч. отдел / староста / зам старосты своей группы."""
    from app.core.roles import has_any_role

    if is_owner(decider) or is_global_admin(decider):
        return True
    if not await has_any_role(
        db, decider, ("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta"),
    ):
        return False
    return can_access_scope(decider, group_name)


def new_invite_token() -> str:
    return secrets.token_urlsafe(9)  # ≈12 символов, 72 бита


async def group_by_token(db: AsyncSession, token: str) -> Group | None:
    token = (token or "").strip()
    if not token or len(token) > 40:
        return None
    return (await db.execute(select(Group).where(Group.invite_token == token))).scalar_one_or_none()


async def _max_bound_user_ids(db: AsyncSession) -> set[int]:
    rows = (await db.execute(
        select(UserIdentity.user_id).where(UserIdentity.provider == "max")
    )).scalars().all()
    return set(rows)


async def roster(db: AsyncSession, group_name: str) -> list[User]:
    """Свободные места: студенты без Telegram и без привязки MAX. Админов/преподавателей не предлагаем."""
    rows = (await db.execute(
        select(User).where(
            User.group_name == group_name, User.tg_id.is_(None),
            User.role.in_(("student", "vip", "starosta")), User.is_blocked.is_(False),
        ).order_by(User.full_name).limit(ROSTER_LIMIT * 2)
    )).scalars().all()
    taken_max = await _max_bound_user_ids(db)
    free = [u for u in rows if u.id not in taken_max]
    return free[:ROSTER_LIMIT]


async def _slot_free(db: AsyncSession, target: User, group_name: str) -> bool:
    if (not target or target.group_name != group_name or target.tg_id is not None
            or target.role not in ("student", "vip", "starosta") or target.is_blocked):
        return False
    has_max = (await db.execute(
        select(UserIdentity.id).where(
            UserIdentity.user_id == target.id, UserIdentity.provider == "max",
        )
    )).first()
    return has_max is None


async def _attach_max(db: AsyncSession, user: User, max_id: int) -> None:
    ext = str(max_id)
    taken = (await db.execute(
        select(UserIdentity).where(UserIdentity.provider == "max", UserIdentity.external_id == ext)
    )).scalar_one_or_none()
    if taken and taken.user_id != user.id:
        raise JoinError("Этот аккаунт MAX уже привязан к другому студенту.")
    mine = (await db.execute(
        select(UserIdentity).where(UserIdentity.provider == "max", UserIdentity.user_id == user.id)
    )).scalar_one_or_none()
    if mine and mine.external_id != ext:
        raise JoinError("К этому студенту уже привязан другой аккаунт MAX.")
    if not mine:
        db.add(UserIdentity(
            user_id=user.id, provider="max", external_id=ext, last_seen_at=datetime.utcnow(),
        ))


async def submit_join(
    db: AsyncSession, group: Group, tg_id: int, tg_name: str, user_id: int | None, typed_name: str = "",
    *, provider: str = "telegram",
) -> tuple[str, User | None, JoinRequest | None]:
    """Возвращает ('approved', user, None) при мгновенной привязке или ('pending', None, request).

    provider=telegram|max: tg_id — внешний id мессенджера (Telegram user id или MAX user id).
    """
    if provider not in JOIN_PROVIDERS:
        provider = "telegram"
    if group.join_mode == "off":
        raise JoinError("Вход по ссылке для этой группы отключён. Обратись к старосте.")
    lim_key = f"{provider}:{tg_id}"
    if not request_limiter.allow(lim_key):
        raise JoinError("Слишком много заявок. Попробуй позже или напиши старосте.")

    if provider == "telegram":
        if (await db.execute(select(User.id).where(User.tg_id == tg_id))).first():
            raise JoinError("Этот Telegram-аккаунт уже привязан к студенту.")
    else:
        from app.core.identity import user_by_identity
        if await user_by_identity(db, "max", str(tg_id)):
            raise JoinError("Этот аккаунт MAX уже привязан к студенту.")

    # введённое ФИО потом попадает в меню/HTML сообщений: оставляем только буквы, пробелы, дефис, точку, апостроф
    typed = " ".join(re.sub(r"[^\w\s\-.'’]|[\d_]", "", typed_name or "").split())[:100]
    if user_id is None and len(typed) < 5:
        raise JoinError("Введи фамилию и имя полностью (минимум 5 символов).")

    target: User | None = None
    if user_id is not None:
        target = await db.get(User, user_id)
        if not await _slot_free(db, target, group.name):
            raise JoinError("Это место уже занято или недоступно. Выбери другое или напиши старосте.")

    if target is not None and group.join_mode == "auto":
        if provider == "max":
            await _attach_max(db, target, tg_id)
        else:
            target.tg_id = tg_id
        await db.execute(update(JoinRequest).where(
            JoinRequest.tg_id == tg_id, JoinRequest.status == "pending",
        ).values(status="rejected", decided_at=datetime.utcnow()))
        await db.commit()
        return "approved", target, None

    pending = (await db.execute(select(JoinRequest).where(
        JoinRequest.tg_id == tg_id, JoinRequest.status == "pending",
    ))).scalars().all()
    for p in pending:  # повторная заявка в ту же группу заменяет прежнюю
        if p.group_name == group.name:
            p.status = "rejected"
            p.decided_at = datetime.utcnow()
    open_left = [p for p in pending if p.status == "pending"]
    if len(open_left) >= MAX_PENDING_PER_TG:
        raise JoinError("У тебя уже есть неподтверждённые заявки. Дождись ответа старосты.")

    req = JoinRequest(
        group_name=group.name, user_id=target.id if target else None,
        typed_name="" if target else typed, tg_id=tg_id, tg_name=(tg_name or "")[:100],
        provider=provider,
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return "pending", None, req


def request_title(req: JoinRequest, target: User | None) -> str:
    return target.full_name if target else f"{req.typed_name} (нет в списке)"


async def approve_request(db: AsyncSession, req_id: int, decider: User) -> tuple[JoinRequest, User]:
    """Подтверждает заявку: привязывает Telegram или MAX к строке списка / создаёт студента по ФИО."""
    req = await db.get(JoinRequest, req_id)
    if not req:
        raise JoinError("Заявка не найдена.")
    if not await can_decide_join(db, decider, req.group_name):
        raise JoinError("Нет прав на эту группу.")
    if req.status != "pending":
        raise JoinError("Заявка уже обработана.")
    if not group_exists(req.group_name):
        raise JoinError("Группа не найдена.")

    provider = getattr(req, "provider", None) or "telegram"
    if provider == "telegram":
        if (await db.execute(select(User.id).where(User.tg_id == req.tg_id))).first():
            req.status, req.decided_at, req.decided_by = "rejected", datetime.utcnow(), decider.id
            await db.commit()
            raise JoinError("Этот Telegram-аккаунт уже привязан к другому студенту.")
    else:
        from app.core.identity import user_by_identity
        if await user_by_identity(db, "max", str(req.tg_id)):
            req.status, req.decided_at, req.decided_by = "rejected", datetime.utcnow(), decider.id
            await db.commit()
            raise JoinError("Этот аккаунт MAX уже привязан к другому студенту.")

    if req.user_id:
        user = await db.get(User, req.user_id)
        if not user or user.group_name != req.group_name:
            raise JoinError("Это место уже занято (возможно, другой заявкой).")
        if provider == "telegram":
            if user.tg_id is not None:
                raise JoinError("Это место уже занято (возможно, другой заявкой).")
            user.tg_id = req.tg_id
        else:
            if not await _slot_free(db, user, req.group_name):
                raise JoinError("Это место уже занято (возможно, другой заявкой).")
            await _attach_max(db, user, req.tg_id)
    else:
        norm = normalize_fio(req.typed_name)
        dup = (await db.execute(select(User).where(User.group_name == req.group_name, User.fio_norm == norm))).scalar_one_or_none()
        if dup is not None:
            if provider == "telegram":
                if dup.tg_id is not None:
                    raise JoinError("Студент с таким ФИО уже есть в группе и привязан. Отклоните заявку или сбросьте привязку.")
                dup.tg_id = req.tg_id
            else:
                if not await _slot_free(db, dup, req.group_name):
                    raise JoinError("Студент с таким ФИО уже есть в группе и привязан. Отклоните заявку или сбросьте привязку.")
                await _attach_max(db, dup, req.tg_id)
            user = dup
        else:
            user = User(
                full_name=req.typed_name, fio_norm=norm, group_name=req.group_name, role="student",
                tg_id=req.tg_id if provider == "telegram" else None, code="",
            )
            db.add(user)
            await db.flush()
            from app.core.login_gen import ensure_user_login
            await ensure_user_login(db, user)
            if provider == "max":
                await _attach_max(db, user, req.tg_id)

    req.status, req.decided_at, req.decided_by = "approved", datetime.utcnow(), decider.id
    # остальные заявки этого человека и на это же место теряют смысл
    same_person = [JoinRequest.tg_id == req.tg_id]
    if req.user_id:
        same_person.append(JoinRequest.user_id == req.user_id)
    await db.execute(update(JoinRequest).where(
        JoinRequest.id != req.id, JoinRequest.status == "pending", or_(*same_person),
    ).values(status="rejected", decided_at=datetime.utcnow(), decided_by=decider.id))
    await db.commit()
    await db.refresh(user)
    return req, user


async def reject_request(db: AsyncSession, req_id: int, decider: User) -> JoinRequest:
    req = await db.get(JoinRequest, req_id)
    if not req:
        raise JoinError("Заявка не найдена.")
    if not await can_decide_join(db, decider, req.group_name):
        raise JoinError("Нет прав на эту группу.")
    if req.status != "pending":
        raise JoinError("Заявка уже обработана.")
    req.status, req.decided_at, req.decided_by = "rejected", datetime.utcnow(), decider.id
    await db.commit()
    return req


async def approvers_tg_ids(db: AsyncSession, group_name: str) -> list[int]:
    """Кому слать уведомление о заявке: старосты группы + главные админы (личные tg_id)."""
    from app.core.config import ADMIN_IDS
    ids = set((await db.execute(select(User.tg_id).where(
        User.group_name == group_name, User.role == "starosta", User.tg_id.is_not(None),
    ))).scalars().all())
    ids.update(ADMIN_IDS)
    return sorted(i for i in ids if i)


async def notify_approvers(req: JoinRequest, who: str) -> None:
    """Пуш старостам/админам о новой заявке (Telegram-кнопки jr:ok/jr:no)."""
    from app.core.config import BOT_TOKEN_VALID
    from app.core.database import AsyncSessionLocal
    from app.services import schedule_utils as su

    provider = getattr(req, "provider", None) or "telegram"
    channel = "MAX" if provider == "max" else "Telegram"
    text = (
        f"🆕 <b>Заявка на вход</b> — группа {su.esc(req.group_name)}\n"
        f"Кто: <b>{su.esc(who)}</b>\n"
        f"{channel}: {su.esc(req.tg_name or '—')}\n\n"
        f"Подтверждай, только если знаешь этого человека."
    )
    try:
        from app.models.models import User
        from app.services.notify import NotifyButton, notify_user
        from sqlalchemy import select

        buttons = [[
            NotifyButton(text="✅ Принять", callback=f"jr:ok:{req.id}"),
            NotifyButton(text="✖ Отклонить", callback=f"jr:no:{req.id}"),
        ]]
        async with AsyncSessionLocal() as session:
            ids = await approvers_tg_ids(session, req.group_name)
            if not ids:
                return
            users = (
                await session.execute(select(User).where(User.tg_id.in_(ids)))
            ).scalars().all()
        for u in users:
            try:
                await notify_user(u, text, buttons=buttons)
            except Exception:
                logger.info("join: не удалось уведомить user_id=%s", getattr(u, "id", None))
    except Exception:
        logger.info("join: notify_approvers failed", exc_info=True)


async def notify_applicant(req: JoinRequest, notice: str) -> None:
    """Сообщение заявителю после решения (Telegram или MAX)."""
    provider = getattr(req, "provider", None) or "telegram"
    if provider == "max":
        from app.services.max_svc.join_flow import notify_applicant as max_notify
        await max_notify(req, notice)
        return
    if not req.tg_id:
        return
    try:
        from app.models.models import User
        from app.services.notify import notify_user
        from sqlalchemy import select

        async with AsyncSessionLocal() as session:
            u = (
                await session.execute(select(User).where(User.tg_id == req.tg_id))
            ).scalar_one_or_none()
        if not u:
            # Ещё не в users — одноразово в TG
            from app.core.config import BOT_TOKEN_VALID
            if not BOT_TOKEN_VALID:
                return
            from app.bot.loader import bot
            await bot.send_message(req.tg_id, notice)
            return
        await notify_user(u, notice)
    except Exception:
        logger.info("join: не удалось уведомить %s", req.tg_id)


# --- Ссылка-приглашение ---------------------------------------------------------------------------------------

_username_cache: str | None = None


async def bot_username() -> str | None:
    """Имя бота для t.me-ссылки: BOT_USERNAME из env или getMe (кэш). None — бот не настроен (dev)."""
    global _username_cache
    import os
    env = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
    if env:
        return env
    if _username_cache:
        return _username_cache
    from app.core.config import BOT_TOKEN_VALID
    if not BOT_TOKEN_VALID:
        return None
    try:
        from app.bot.loader import bot
        _username_cache = (await bot.get_me()).username
    except Exception:
        logger.warning("join: не удалось получить имя бота (getMe)", exc_info=True)
    return _username_cache


def page_invite_link(token: str | None) -> str | None:
    """Универсальная страница приглашения — основная ссылка для копирования в чат."""
    from app.core.config import WEBAPP_URL
    if not token or not WEBAPP_URL:
        return None
    return f"{WEBAPP_URL.rstrip('/')}/join/{token}"


async def telegram_invite_link(token: str | None) -> str | None:
    """Диплинк в Telegram-бота (запасной путь)."""
    name = await bot_username()
    return f"https://t.me/{name}?start=join_{token}" if (name and token) else None


def max_bot_username() -> str | None:
    from app.core.config import MAX_BOT_USERNAME
    return MAX_BOT_USERNAME or None


def max_invite_link(token: str | None) -> str | None:
    """Диплинк в MAX-бота (запасной путь). Обработка payload join_ — отдельно в MaxService."""
    name = max_bot_username()
    return f"https://max.ru/{name}?start=join_{token}" if (name and token) else None


async def invite_link(token: str | None) -> str | None:
    """Совместимость: предпочитаем страницу /join, иначе Telegram-диплинк."""
    return page_invite_link(token) or await telegram_invite_link(token)


async def ensure_invite(db: AsyncSession, group_name: str, rotate: bool = False) -> Group:
    group = (await db.execute(select(Group).where(Group.name == group_name))).scalar_one_or_none()
    if group is None:
        raise JoinError("Группа не найдена.")
    if rotate or not group.invite_token:
        group.invite_token = new_invite_token()
        await db.commit()
        await db.refresh(group)
    return group
