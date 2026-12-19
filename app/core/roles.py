"""Мульти-роли: коды, приоритет primary, проверки has_role / has_any_role.

`users.role` остаётся primary для обратной совместимости.
В `user_roles` хранятся все роли пользователя (включая vip).
Алиас: legacy `admin` ≡ `uch_otdel`.
Кастомные роли (role_definitions) — произвольный slug; PRIMARY_RANK для них из БД.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import ADMIN_IDS
from app.core.identity import is_owner
from app.models.models import User, UserCuratorGroup, UserRole

# Коды ролей (новые + legacy admin)
ROLE_STUDENT = "student"
ROLE_VIP = "vip"
ROLE_STAROSTA = "starosta"
ROLE_ZAM_STAROSTA = "zam_starosta"
ROLE_TEACHER = "teacher"
ROLE_CURATOR = "curator"
ROLE_TECH_SUPPORT = "tech_support"
ROLE_UCH_OTDEL = "uch_otdel"
ROLE_ADMIN = "admin"  # legacy alias → uch_otdel
ROLE_DIRECTOR = "director"
ROLE_FOUNDER = "founder"

_CUSTOM_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

ALL_ROLES = (
    ROLE_STUDENT,
    ROLE_VIP,
    ROLE_STAROSTA,
    ROLE_ZAM_STAROSTA,
    ROLE_TEACHER,
    ROLE_CURATOR,
    ROLE_TECH_SUPPORT,
    ROLE_UCH_OTDEL,
    ROLE_ADMIN,
    ROLE_DIRECTOR,
    ROLE_FOUNDER,
)

# Чем выше индекс — тем выше приоритет для users.role (primary)
PRIMARY_RANK = {
    ROLE_STUDENT: 0,
    ROLE_VIP: 1,
    ROLE_STAROSTA: 2,
    ROLE_ZAM_STAROSTA: 2,
    ROLE_TEACHER: 3,
    ROLE_CURATOR: 4,
    ROLE_TECH_SUPPORT: 4,
    ROLE_UCH_OTDEL: 5,
    ROLE_ADMIN: 5,
    ROLE_DIRECTOR: 6,
    ROLE_FOUNDER: 7,
}

# Роли с доступом к staff-кабинету (сайдбар управления)
STAFF_CABINET_ROLES = frozenset({
    ROLE_STAROSTA,
    ROLE_ZAM_STAROSTA,
    ROLE_UCH_OTDEL,
    ROLE_ADMIN,
    ROLE_DIRECTOR,
    ROLE_FOUNDER,
})

# Кабинет преподавателя/куратора (TeacherPortal)
TEACHER_CABINET_ROLES = frozenset({ROLE_TEACHER, ROLE_CURATOR})

# Кто видит VIP-статус чужих пользователей
VIP_VISIBLE_TO = frozenset({
    ROLE_STAROSTA,
    ROLE_ZAM_STAROSTA,
    ROLE_FOUNDER,
    ROLE_ADMIN,  # founders often admin; starosta yes; teacher/uch_otdel/director — нет
})

# Уч. отдел / директор / teacher не видят VIP
VIP_MASK_VIEWERS = frozenset({
    ROLE_TEACHER,
    ROLE_CURATOR,
    ROLE_UCH_OTDEL,
    ROLE_ADMIN,
    ROLE_DIRECTOR,
})


def normalize_role(role: str | None) -> str:
    r = (role or ROLE_STUDENT).strip().lower()
    if r == ROLE_ADMIN:
        return ROLE_UCH_OTDEL
    if r in ALL_ROLES:
        return r
    # кастомные роли из role_definitions
    if _CUSTOM_CODE_RE.fullmatch(r):
        return r
    return ROLE_STUDENT


def expand_aliases(role: str) -> set[str]:
    """Роль и её алиасы для сравнения с users.role / user_roles."""
    n = normalize_role(role)
    if n == ROLE_UCH_OTDEL:
        return {ROLE_UCH_OTDEL, ROLE_ADMIN}
    return {n, role} if role else {n}


def compute_primary(roles: set[str], ranks: dict[str, int] | None = None) -> str:
    """Наивысшая роль; admin нормализуется в uch_otdel (legacy alias)."""
    if not roles:
        return ROLE_STUDENT
    rank_src = ranks or PRIMARY_RANK
    best = ROLE_STUDENT
    best_rank = -1
    for r in roles:
        n = normalize_role(r)
        rank = rank_src.get(n, PRIMARY_RANK.get(n, 1))
        if rank > best_rank:
            best_rank = rank
            best = n
    return best


async def fetch_roles(db: AsyncSession, user_id: int) -> set[str]:
    rows = (
        await db.execute(select(UserRole.role).where(UserRole.user_id == user_id))
    ).scalars().all()
    return {r for r in rows if r}


async def roles_of(db: AsyncSession, user: User) -> set[str]:
    """Все роли пользователя: из user_roles + primary users.role (+ founder по OWNER_IDS)."""
    roles = await fetch_roles(db, user.id)
    if user.role:
        roles.add(user.role)
    if user.is_vip:
        roles.add(ROLE_VIP)
    if is_owner(user):
        roles.add(ROLE_FOUNDER)
    if user.tg_id and user.tg_id in ADMIN_IDS:
        roles.add(ROLE_ADMIN)
        roles.add(ROLE_UCH_OTDEL)
    return roles


def has_role_sync(roles: set[str], needed: str) -> bool:
    aliases = expand_aliases(needed)
    normalized = {normalize_role(r) for r in roles} | set(roles)
    return bool(normalized & aliases) or bool(set(roles) & aliases)


async def has_role(db: AsyncSession, user: User, needed: str) -> bool:
    return has_role_sync(await roles_of(db, user), needed)


async def has_any_role(db: AsyncSession, user: User, needed: list[str] | tuple[str, ...]) -> bool:
    roles = await roles_of(db, user)
    return any(has_role_sync(roles, n) for n in needed)


def is_staff_cabinet(roles: set[str]) -> bool:
    return any(has_role_sync(roles, r) for r in STAFF_CABINET_ROLES)


def is_teacher_cabinet(roles: set[str]) -> bool:
    return any(has_role_sync(roles, r) for r in TEACHER_CABINET_ROLES)


async def curator_groups_of(db: AsyncSession, user_id: int) -> list[str]:
    rows = (
        await db.execute(
            select(UserCuratorGroup.group_name).where(UserCuratorGroup.user_id == user_id)
        )
    ).scalars().all()
    return list(rows)


async def teacher_groups_of(db: AsyncSession, user_id: int) -> list[str]:
    """Группы, в которых преподавателю назначена хотя бы одна дисциплина."""
    from app.core.groups import groups_of_stream, is_shared_tag, stream_id_of, group_exists
    from app.models.models import Subject

    raw = (
        await db.execute(select(Subject.group_name).where(Subject.teacher_user_id == user_id))
    ).scalars().all()
    out: list[str] = []
    seen: set[str] = set()
    for g in raw:
        if not g:
            continue
        if is_shared_tag(g):
            for sg in groups_of_stream(stream_id_of(g)):
                if sg not in seen:
                    seen.add(sg)
                    out.append(sg)
        elif group_exists(g) and g not in seen:
            seen.add(g)
            out.append(g)
    return out


# Короткий кэш контекста доступа: на открытии Mini App ~18 запросов, иначе каждый бьёт в БД трижды.
_ACCESS_TTL_SEC = 8.0
_access_cache: dict[int, tuple[float, set[str], list[str], list[str]]] = {}


def invalidate_access_cache(user_id: int | None = None) -> None:
    if user_id is None:
        _access_cache.clear()
    else:
        _access_cache.pop(int(user_id), None)


async def attach_access_context(db: AsyncSession, user: User | None) -> User | None:
    """Вешает на User кэш ролей/групп куратора и преподавателя для sync visible_groups / can_access_scope."""
    import time

    if user is None:
        return None
    now = time.monotonic()
    hit = _access_cache.get(user.id)
    if hit and (now - hit[0]) < _ACCESS_TTL_SEC:
        roles, curated, taught = hit[1], hit[2], hit[3]
    else:
        roles = await roles_of(db, user)
        role = user.role or ""
        need_curator = ROLE_CURATOR in roles or role == ROLE_CURATOR
        need_teacher = ROLE_TEACHER in roles or role in (ROLE_TEACHER, ROLE_CURATOR)
        curated = await curator_groups_of(db, user.id) if need_curator else []
        taught = await teacher_groups_of(db, user.id) if need_teacher else []
        _access_cache[user.id] = (now, set(roles), list(curated), list(taught))
    try:
        user._roles_cache = roles  # type: ignore[attr-defined]
        user._curator_groups = curated  # type: ignore[attr-defined]
        user._teacher_groups = taught  # type: ignore[attr-defined]
        user._is_curator = ROLE_CURATOR in roles or (user.role or "") == ROLE_CURATOR  # type: ignore[attr-defined]
    except Exception:
        pass
    return user


async def set_roles(db: AsyncSession, user: User, roles: set[str], *, sync_primary: bool = True) -> set[str]:
    """Перезаписывает user_roles. VIP-флаг синхронизируется с наличием роли vip."""
    from app.core.role_defs import known_role_codes, rank_map

    clean = {normalize_role(r) for r in roles if r}
    # admin в наборе → uch_otdel
    clean.discard(ROLE_ADMIN)
    if ROLE_ADMIN in roles:
        clean.add(ROLE_UCH_OTDEL)
    allowed = await known_role_codes(db)
    clean = {r for r in clean if r in allowed}
    if not clean:
        clean = {ROLE_STUDENT}
    existing = (
        await db.execute(select(UserRole).where(UserRole.user_id == user.id))
    ).scalars().all()
    for row in existing:
        await db.delete(row)
    await db.flush()
    for r in clean:
        db.add(UserRole(user_id=user.id, role=r))
    user.is_vip = ROLE_VIP in clean
    if sync_primary:
        ranks = await rank_map(db)
        primary = compute_primary(clean, ranks) or ROLE_STUDENT
        user.role = primary
    invalidate_access_cache(user.id)
    invalidate_access_cache(user_id)
    return clean


async def set_primary_role(db: AsyncSession, user: User, role: str) -> set[str]:
    """Ставит primary-роль. Сохраняет curator рядом с teacher; vip — флаг/роль."""
    current = await fetch_roles(db, user.id)
    if user.is_vip:
        current.add(ROLE_VIP)
    had_curator = ROLE_CURATOR in current or ROLE_CURATOR in {normalize_role(r) for r in current}
    had_teacher = ROLE_TEACHER in current
    n = normalize_role(role)
    new_roles: set[str] = {n}
    if n == ROLE_VIP:
        new_roles = {ROLE_STUDENT, ROLE_VIP}
    elif n == ROLE_STUDENT:
        new_roles = {ROLE_STUDENT}
        if ROLE_VIP in current or user.is_vip:
            new_roles.add(ROLE_VIP)
    elif n == ROLE_TEACHER and had_curator:
        new_roles.add(ROLE_CURATOR)
    elif n == ROLE_CURATOR and had_teacher:
        new_roles.add(ROLE_TEACHER)
    return await set_roles(db, user, new_roles)


async def set_curator_groups(db: AsyncSession, user_id: int, groups: list[str]) -> list[str]:
    existing = (
        await db.execute(select(UserCuratorGroup).where(UserCuratorGroup.user_id == user_id))
    ).scalars().all()
    for row in existing:
        await db.delete(row)
    await db.flush()
    clean = []
    seen = set()
    for g in groups:
        name = (g or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        db.add(UserCuratorGroup(user_id=user_id, group_name=name))
        clean.append(name)
    invalidate_access_cache(user_id)
    return clean


def serialize_user_public(viewer_roles: set[str], target: User, *, extra: dict | None = None) -> dict:
    """Сериализация пользователя для списков с маскировкой VIP."""
    role, is_vip = mask_vip_for_viewer(viewer_roles, target.role or ROLE_STUDENT, bool(target.is_vip))
    out = {
        "id": target.id,
        "full_name": target.full_name,
        "code": target.code,
        "login": getattr(target, "login", None) or "",
        "role": role,
        "group_name": target.group_name,
        "is_vip": is_vip,
        "is_blocked": bool(target.is_blocked),
        "ban_reason": target.ban_reason or "",
        "is_linked": bool(target.tg_id),
        "tg_id": target.tg_id,
        "visits_count": target.visits_count or 0,
        "last_visit_at": target.last_visit_at.isoformat() if target.last_visit_at else None,
    }
    if extra:
        out.update(extra)
    return out


async def ensure_role_row(db: AsyncSession, user: User) -> None:
    """Гарантирует строку в user_roles для текущего users.role (миграция/бэкфилл)."""
    if not user.role:
        return
    have = await fetch_roles(db, user.id)
    if user.role not in have and normalize_role(user.role) not in {normalize_role(x) for x in have}:
        db.add(UserRole(user_id=user.id, role=user.role))
    if user.is_vip and ROLE_VIP not in have:
        db.add(UserRole(user_id=user.id, role=ROLE_VIP))


def can_see_vip(viewer_roles: set[str]) -> bool:
    """VIP видят создатели и старосты/замы; teacher / уч. отдел / директор / куратор — нет."""
    if has_role_sync(viewer_roles, ROLE_FOUNDER):
        return True
    if has_role_sync(viewer_roles, ROLE_STAROSTA) or has_role_sync(viewer_roles, ROLE_ZAM_STAROSTA):
        return True
    return False


def mask_vip_for_viewer(viewer_roles: set[str], target_role: str, target_is_vip: bool) -> tuple[str, bool]:
    """Скрыть VIP от teacher / uch_otdel / director / curator."""
    is_vip = bool(target_is_vip or target_role == ROLE_VIP)
    if not is_vip:
        return target_role, False
    if can_see_vip(viewer_roles):
        return (ROLE_VIP if target_role == ROLE_VIP else target_role), True
    role_out = ROLE_STUDENT if target_role == ROLE_VIP else target_role
    return role_out, False


def public_role_label(role: str) -> str:
    labels = {
        ROLE_STUDENT: "Студент",
        ROLE_VIP: "VIP",
        ROLE_STAROSTA: "Староста",
        ROLE_ZAM_STAROSTA: "Зам. старосты",
        ROLE_TEACHER: "Преподаватель",
        ROLE_CURATOR: "Куратор",
        ROLE_TECH_SUPPORT: "Техподдержка",
        ROLE_UCH_OTDEL: "Уч. отдел",
        ROLE_ADMIN: "Уч. отдел",
        ROLE_DIRECTOR: "Директор",
        ROLE_FOUNDER: "Создатель",
    }
    return labels.get(role, role)
