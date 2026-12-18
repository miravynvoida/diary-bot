import hmac
import hashlib
import json
import logging
import time
from urllib.parse import parse_qsl

from fastapi import Depends, Query, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import (
    BOT_TOKEN, BOT_TOKEN_VALID, ADMIN_IDS, ALLOW_UNSIGNED_TG_ID, DEV_ADMIN_FALLBACK, INITDATA_MAX_AGE,
)
from app.core.database import get_db
from app.core.errors import AppError, ErrorCode
from app.core.maintenance import enforce_maintenance
from app.core.groups import (
    can_access_scope,
    group_exists,
    is_global_admin,
    is_shared_tag,
    normalize_scope,
    scope_exists,
    scope_names,
    stream_id_of,
)
from app.models.models import User

logger = logging.getLogger(__name__)

if ALLOW_UNSIGNED_TG_ID:
    logger.warning(
        "⚠️ API принимает НЕПОДПИСАННЫЙ ?tg_id= (ALLOW_UNSIGNED_TG_ID=1). "
        "Любой может представиться любым пользователем, включая админа. Только для разработки!"
    )
elif not BOT_TOKEN_VALID:
    logger.info(
        "ℹ️ BOT_TOKEN невалиден и ALLOW_UNSIGNED_TG_ID выключен: "
        "Telegram initData / ?tg_id= не примут — только Bearer/MAX (если настроены)."
    )
if DEV_ADMIN_FALLBACK and ALLOW_UNSIGNED_TG_ID:
    logger.warning("⚠️ DEV_ADMIN_FALLBACK=1: запросы без tg_id выполняются от имени ADMIN_IDS[0].")


def verify_telegram_auth(init_data: str | None) -> int | None:
    """Проверка криптоподписи Telegram WebApp (+ свежесть auth_date). Возвращает Telegram ID или None."""
    if not init_data:
        return None
    try:
        parsed_data = dict(parse_qsl(init_data))
        hash_check = parsed_data.pop("hash", None)
        if not hash_check:
            return None

        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed_data.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(calculated_hash, hash_check):
            return None

        if INITDATA_MAX_AGE > 0:
            auth_date = int(parsed_data.get("auth_date", "0"))
            if time.time() - auth_date > INITDATA_MAX_AGE:
                return None

        user_data = json.loads(parsed_data.get("user", "{}"))
        uid = user_data.get("id")
        return int(uid) if uid else None
    except Exception:
        return None


def resolve_tg_id(
    init_data: str | None,
    tg_id: int | None,
    admin_tg_id: int | None,
) -> int:
    """Определяет Telegram ID вызывающего.

    Боевой режим: только валидная подпись initData. Неподписанные tg_id / admin_tg_id учитываются
    лишь при ALLOW_UNSIGNED_TG_ID (dev). Невалидная подпись → 401, без отката на tg_id.
    """
    signed_id = verify_telegram_auth(init_data)
    if signed_id:
        return signed_id

    if not ALLOW_UNSIGNED_TG_ID:
        if init_data:
            raise AppError(
                ErrorCode.ERR_AUTH_INVALID_HASH,
                "Подпись Telegram недействительна или устарела. Закройте и заново откройте дневник через бота.",
                status_code=401,
            )
        raise AppError(
            ErrorCode.ERR_AUTH_NO_TOKEN,
            "Откройте дневник через Telegram-бота — кнопкой «Дневник» в главном меню.",
            status_code=401,
        )

    # dev-режим: неподписанный идентификатор
    unsigned = admin_tg_id or tg_id
    if unsigned:
        return unsigned
    if DEV_ADMIN_FALLBACK:
        return ADMIN_IDS[0]
    raise AppError(
        ErrorCode.ERR_AUTH_NO_TOKEN,
        "Не указан tg_id (dev-режим). Добавьте ?tg_id=... или включите DEV_ADMIN_FALLBACK=1.",
        status_code=401,
    )


def _check_not_blocked(user: User) -> None:
    if user.is_blocked and user.role != "admin" and (not user.tg_id or user.tg_id not in ADMIN_IDS):
        raise AppError(
            ErrorCode.ERR_AUTH_FORBIDDEN,
            "⛔ Ваш аккаунт заблокирован администратором потока. Доступ к боту и электронному журналу закрыт.",
            status_code=403
        )


async def get_real_user(
    request: Request,
    tg_id: int | None = Query(default=None),
    admin_tg_id: int | None = Query(default=None),
    x_tg_init_data: str | None = Header(default=None),
    x_max_init_data: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Настоящий пользователь по подписи/сессии. Без техработ и без бета-«войти как».
    Нужен бета-панели: тестировщик остаётся собой, даже когда смотрит систему глазами другого."""
    from app.core import identity

    if authorization and authorization.lower().startswith("bearer "):
        user = await identity.user_from_session(db, authorization[7:].strip())
        if not user:
            raise AppError(
                ErrorCode.ERR_AUTH_INVALID_HASH,
                "Сессия истекла или завершена. Войдите заново.",
                status_code=401,
            )
        _check_not_blocked(user)
        request.state.platform = "web"
        request.state.real_user = user
        return user

    if x_max_init_data:
        max_id = identity.verify_max_init_data(x_max_init_data)
        if not max_id:
            raise AppError(
                ErrorCode.ERR_AUTH_INVALID_HASH,
                "Подпись MAX недействительна или устарела. Закройте и заново откройте дневник.",
                status_code=401,
            )
        user = await identity.user_by_identity(db, "max", str(max_id))
        if not user:
            raise AppError(
                ErrorCode.ERR_AUTH_MAX_NOT_LINKED,
                "Аккаунт MAX не привязан. В Telegram: /auth → код в бот MAX; или войдите в MAX по ФИО+коду / ссылке-приглашению.",
                status_code=401,
            )
        await db.commit()
        _check_not_blocked(user)
        request.state.platform = "max"
        request.state.real_user = user
        return user

    request.state.platform = "telegram"
    real_id = resolve_tg_id(x_tg_init_data, tg_id, admin_tg_id)

    res = await db.execute(select(User).where(User.tg_id == real_id))
    user = res.scalar_one_or_none()

    # Авто-создание записи только если супер-админа ещё нет в БД.
    # Создатель (OWNER_IDS): primary = student; права — через OWNER_IDS / ADMIN_IDS, не через role.
    if real_id in ADMIN_IDS and not user:
        from app.core.config import OWNER_IDS
        from app.core.groups import all_group_names
        home = (all_group_names() or ["all"])[0]
        user = User(
            tg_id=real_id,
            full_name="Создатель" if real_id in OWNER_IDS else f"Администратор {real_id}",
            role="student" if real_id in OWNER_IDS else "uch_otdel",
            is_vip=False,
            group_name=home,
        )
        db.add(user)
        await db.commit()
    elif user and real_id in ADMIN_IDS:
        from app.core.config import OWNER_IDS
        if real_id in OWNER_IDS and (user.role or "") != "student":
            user.role = "student"
            await db.commit()

    if not user:
        raise AppError(ErrorCode.ERR_AUTH_USER_NOT_FOUND, "Пользователь не найден в базе 1 курса", status_code=404)

    _check_not_blocked(user)
    request.state.real_user = user
    return user


async def get_authenticated_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    real: User = Depends(get_real_user),
) -> User:
    """Определяет пользователя для дневника/API. БЕЗ техработ. В бета-режиме тестировщик может быть
    подменён на другого человека («войти как») — тогда возвращается он; настоящий лежит в request.state.real_user."""
    from app.core import beta as core_beta
    from app.core.roles import attach_access_context

    request.state.real_user = real
    if core_beta.is_tester(real):
        target_id = core_beta.impersonated_id(real.id)
        if target_id:
            target = await db.get(User, target_id)
            if target is not None:
                _check_not_blocked(target)
                await attach_access_context(db, target)
                return target
            core_beta.set_impersonation(real.id, None)
    await attach_access_context(db, real)
    return real


async def get_current_user(
    request: Request,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Аутентификация + серверная проверка техработ (студентам — 503, персоналу — пропуск)."""
    await enforce_maintenance(request, db, user)
    return user


def require_roles(allowed_roles: list[str]):
    """Ограничение доступа по ролям (RBAC).

    Уч. отдел / admin / director / founder / OWNER_IDS — полный staff-доступ.
    Остальные — при пересечении с allowed (алиасы admin↔uch_otdel, starosta↔zam_starosta).
    """
    async def role_checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ):
        from app.core.roles import has_any_role, ROLE_ADMIN, ROLE_DIRECTOR, ROLE_FOUNDER, ROLE_UCH_OTDEL

        if user.tg_id and user.tg_id in ADMIN_IDS:
            return user
        if await has_any_role(db, user, (ROLE_ADMIN, ROLE_UCH_OTDEL, ROLE_DIRECTOR, ROLE_FOUNDER)):
            return user
        expanded = list(allowed_roles)
        if "admin" in allowed_roles and "uch_otdel" not in expanded:
            expanded.append("uch_otdel")
        if "uch_otdel" in allowed_roles and "admin" not in expanded:
            expanded.append("admin")
        if "starosta" in allowed_roles and "zam_starosta" not in expanded:
            expanded.append("zam_starosta")
        if "teacher" in allowed_roles and "curator" not in expanded:
            expanded.append("curator")
        if await has_any_role(db, user, expanded):
            return user
        # fallback без user_roles: сравнение primary
        if user.role in expanded or user.role in allowed_roles:
            return user
        raise AppError(
            ErrorCode.ERR_FORBIDDEN_ROLE,
            f"Действие доступно только для ролей: {', '.join(allowed_roles)} (ваша роль: {user.role})",
            status_code=403,
        )
    return role_checker


def require_owner():
    """Только создатели проекта (OWNER_IDS). Админ потока — не создатель. Без проверки техработ: статистика
    нужна и во время техработ."""
    from app.core.identity import is_owner

    async def owner_checker(user: User = Depends(get_authenticated_user)) -> User:
        if not is_owner(user):
            raise AppError(ErrorCode.ERR_FORBIDDEN_ROLE, "Раздел доступен только создателям проекта", status_code=403)
        return user
    return owner_checker


def verify_group_access(user: User, target_group: str) -> bool:
    """Проверяет, имеет ли пользователь право просматривать/редактировать целевую группу.

    Админ — все потоки. Преподаватель (read-only, права записи задаёт require_roles) — группы своего потока.
    Студент/староста — своя группа и общий контент СВОЕГО потока. Чужой поток недоступен никому, кроме админа."""
    return can_access_scope(user, target_group)


_MANAGEABLE_ROLES = ("student", "vip", "starosta", "zam_starosta")


def is_group_starosta(user: User) -> bool:
    """Староста/зам группы без глобальных админ-прав (уч. отдел / ADMIN_IDS / создатель)."""
    if is_global_admin(user):
        return False
    return (getattr(user, "role", None) or "") in ("starosta", "zam_starosta")


def can_manage_member(actor: User, target: User) -> bool:
    """Право менять чужую учётку: код входа, Telegram, блок, VIP.

    Уч. отдел / директор / founder — всеми (кроме ограничений создателя в эндпоинтах).
    Староста/зам — студенты, VIP и замы своей группы (ФИО/tg → модерация в update)."""
    if is_global_admin(actor):
        return True
    actor_role = getattr(actor, "role", None) or ""
    if actor_role not in ("starosta", "zam_starosta"):
        return False
    target_role = getattr(target, "role", None) or ""
    if target_role not in ("student", "vip", "zam_starosta"):
        return False
    group = getattr(target, "group_name", None)
    return bool(group) and group == actor.group_name and group_exists(group)


def resolve_scope(user: User, requested: str | None, *, write: bool = False) -> str:
    """Единая точка выбора `group_name` для запроса.

    • пусто → группа пользователя по умолчанию; литерал "all" → общий тег ЕГО потока;
    • неизвестная группа → 400; чужая группа/чужой поток → 403 (и для чтения, и для записи).
    `write` оставлен для читаемости вызовов и будущего ужесточения (напр. read-only преподаватель)."""
    from fastapi import HTTPException

    target = normalize_scope(user, requested)
    if not target:
        raise HTTPException(status_code=400, detail="Не указана группа")
    if not scope_exists(target):
        raise HTTPException(status_code=400, detail=f"Неизвестная группа: {target}")
    if not can_access_scope(user, target):
        raise HTTPException(status_code=403, detail="Доступ ограничен вашей группой или потоком")
    return target


def subject_visible_in_scope(subject_group: str, scope: str) -> bool:
    """Предмет подходит для группы/тега, если он её собственный или общий для её потока.

    При записи «на весь поток» (scope = shared_tag) допускаем и групповой предмет того же потока —
    иначе загрузка методички с выбранной дисциплины группы падала бы с 404.
    """
    if subject_group in scope_names(scope):
        return True
    if is_shared_tag(scope):
        return stream_id_of(subject_group) is not None and stream_id_of(subject_group) == stream_id_of(scope)
    return False


async def require_subject_in_scope(db: AsyncSession, subject_id: int, scope: str):
    """Предмет должен существовать и принадлежать этой группе/потоку — иначе 404 (не раскрываем чужие предметы)."""
    from fastapi import HTTPException
    from app.models.models import Subject

    subject = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    if not subject or not subject_visible_in_scope(subject.group_name, scope):
        raise HTTPException(status_code=404, detail="Предмет не найден в этой группе")
    return subject
