"""Определения ролей (built-in + кастомные). CRUD только для OWNER."""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import roles as R
from app.models.models import RoleDefinition, User, UserRole

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

BUILTIN_DEFS: list[tuple[str, str, str, int]] = [
    # code, label, mail_inbox, rank
    (R.ROLE_STUDENT, "Студент", "none", 0),
    (R.ROLE_VIP, "VIP", "none", 1),
    (R.ROLE_STAROSTA, "Староста", "none", 2),
    (R.ROLE_ZAM_STAROSTA, "Зам. старосты", "none", 2),
    (R.ROLE_TEACHER, "Преподаватель", "none", 3),
    (R.ROLE_CURATOR, "Куратор", "none", 4),
    (R.ROLE_TECH_SUPPORT, "Техподдержка", "tech", 4),
    (R.ROLE_UCH_OTDEL, "Уч. отдел", "admin", 5),
    (R.ROLE_DIRECTOR, "Директор", "none", 6),
    (R.ROLE_FOUNDER, "Создатель", "none", 7),
]


def valid_role_code(code: str) -> bool:
    return bool(_CODE_RE.fullmatch((code or "").strip().lower()))


async def ensure_builtin_role_defs(db: AsyncSession) -> None:
    existing = {
        row.code
        for row in (await db.execute(select(RoleDefinition))).scalars().all()
    }
    for code, label, mail_inbox, rank in BUILTIN_DEFS:
        if code in existing:
            continue
        db.add(
            RoleDefinition(
                code=code,
                label=label,
                built_in=True,
                mail_inbox=mail_inbox,
                rank=rank,
                created_at=datetime.utcnow(),
            )
        )
    await db.flush()


async def list_role_defs(db: AsyncSession) -> list[RoleDefinition]:
    await ensure_builtin_role_defs(db)
    rows = (
        await db.execute(select(RoleDefinition).order_by(RoleDefinition.rank.desc(), RoleDefinition.code))
    ).scalars().all()
    return list(rows)


async def known_role_codes(db: AsyncSession) -> set[str]:
    defs = await list_role_defs(db)
    return {d.code for d in defs} | {R.ROLE_ADMIN}


async def rank_map(db: AsyncSession) -> dict[str, int]:
    defs = await list_role_defs(db)
    out = dict(R.PRIMARY_RANK)
    for d in defs:
        out[d.code] = int(d.rank)
    return out


async def codes_with_mail_inbox(db: AsyncSession, inbox: str) -> set[str]:
    await ensure_builtin_role_defs(db)
    rows = (
        await db.execute(select(RoleDefinition.code).where(RoleDefinition.mail_inbox == inbox))
    ).scalars().all()
    return set(rows)


async def create_role_def(
    db: AsyncSession,
    *,
    code: str,
    label: str,
    mail_inbox: str = "none",
    rank: int = 1,
) -> RoleDefinition:
    code = (code or "").strip().lower()
    label = (label or "").strip()
    mail_inbox = (mail_inbox or "none").strip().lower()
    if mail_inbox not in ("none", "admin", "tech"):
        raise ValueError("mail_inbox: none|admin|tech")
    if not valid_role_code(code):
        raise ValueError("Код роли: латиница, цифры, _, до 32 символов, с буквы")
    if code in R.ALL_ROLES or code == R.ROLE_ADMIN:
        raise ValueError("Этот код зарезервирован")
    if not label or len(label) > 80:
        raise ValueError("Название роли обязательно (до 80 символов)")
    exists = (
        await db.execute(select(RoleDefinition).where(RoleDefinition.code == code))
    ).scalar_one_or_none()
    if exists:
        raise ValueError("Роль с таким кодом уже есть")
    row = RoleDefinition(
        code=code,
        label=label,
        built_in=False,
        mail_inbox=mail_inbox,
        rank=max(0, min(int(rank), 6)),
        created_at=datetime.utcnow(),
    )
    db.add(row)
    await db.flush()
    return row


async def update_role_def(
    db: AsyncSession,
    code: str,
    *,
    label: str | None = None,
    mail_inbox: str | None = None,
    rank: int | None = None,
) -> RoleDefinition:
    row = (
        await db.execute(select(RoleDefinition).where(RoleDefinition.code == code))
    ).scalar_one_or_none()
    if not row:
        raise LookupError("Роль не найдена")
    if row.built_in and label is None and mail_inbox is None and rank is None:
        raise ValueError("Нечего менять")
    if label is not None:
        label = label.strip()
        if not label or len(label) > 80:
            raise ValueError("Название роли обязательно (до 80 символов)")
        if not row.built_in:
            row.label = label
        elif label:
            row.label = label  # built-in: разрешаем переименовать отображение
    if mail_inbox is not None:
        mail_inbox = mail_inbox.strip().lower()
        if mail_inbox not in ("none", "admin", "tech"):
            raise ValueError("mail_inbox: none|admin|tech")
        row.mail_inbox = mail_inbox
    if rank is not None and not row.built_in:
        row.rank = max(0, min(int(rank), 6))
    await db.flush()
    return row


async def delete_role_def(db: AsyncSession, code: str) -> None:
    row = (
        await db.execute(select(RoleDefinition).where(RoleDefinition.code == code))
    ).scalar_one_or_none()
    if not row:
        raise LookupError("Роль не найдена")
    if row.built_in:
        raise ValueError("Встроенную роль нельзя удалить")
    used = (
        await db.execute(select(func.count()).select_from(UserRole).where(UserRole.role == code))
    ).scalar() or 0
    primary_used = (
        await db.execute(select(func.count()).select_from(User).where(User.role == code))
    ).scalar() or 0
    if used or primary_used:
        raise ValueError("Роль назначена пользователям — сначала снимите её")
    await db.delete(row)
    await db.flush()


def serialize_role_def(row: RoleDefinition) -> dict:
    return {
        "code": row.code,
        "label": row.label,
        "built_in": bool(row.built_in),
        "mail_inbox": row.mail_inbox or "none",
        "rank": int(row.rank or 0),
    }
