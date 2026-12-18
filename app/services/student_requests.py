"""Заявки старосты/зама на CRUD карточки студента."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.groups import group_exists, shared_tag_for
from app.core.roles import ROLE_TEACHER, normalize_role, set_primary_role, set_roles
from app.core.seed_data import normalize_fio, new_unique_code
from app.models.models import StudentChangeRequest, User


def dumps_payload(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def loads_payload(raw: str | None) -> dict:
    try:
        return json.loads(raw or "{}")
    except Exception:
        return {}


def needs_approval(actor: User) -> bool:
    return (actor.role or "") in ("starosta", "zam_starosta")


async def create_request(
    db: AsyncSession,
    *,
    actor: User,
    action: str,
    group_name: str,
    payload: dict,
    target_user_id: int | None = None,
) -> StudentChangeRequest:
    row = StudentChangeRequest(
        action=action,
        status="pending",
        group_name=group_name,
        target_user_id=target_user_id,
        payload_json=dumps_payload(payload),
        requester_id=actor.id,
        requester_name=actor.full_name or "",
    )
    db.add(row)
    await db.flush()
    return row


async def apply_create(db: AsyncSession, payload: dict) -> User:
    role = normalize_role(payload.get("role") or "student")
    group_name = payload.get("group_name") or ""
    if role == ROLE_TEACHER:
        tag = shared_tag_for(group_name) if group_name else None
        if not tag:
            raise ValueError("Для преподавателя укажите группу его потока")
        group_name = tag
    elif not group_exists(group_name):
        raise ValueError("Неизвестная группа")

    full_name = (payload.get("full_name") or "").strip()
    if not full_name:
        raise ValueError("Укажите ФИО")
    norm = normalize_fio(full_name)
    if role != ROLE_TEACHER:
        dup = (await db.execute(select(User.id).where(
            User.fio_norm == norm, User.group_name == group_name
        ))).first()
        if dup:
            raise ValueError("Студент с таким ФИО уже есть в этой группе")

    code = (payload.get("code") or "").strip().upper()
    if code:
        if (await db.execute(select(User.id).where(User.code == code))).first():
            raise ValueError("Такой код входа уже выдан другому пользователю")
    else:
        code = await new_unique_code(db)

    tg_id = payload.get("tg_id")
    if tg_id:
        busy = (await db.execute(select(User.id).where(User.tg_id == tg_id))).first()
        if busy:
            raise ValueError("Этот Telegram ID уже привязан к другому пользователю")

    is_vip = bool(payload.get("is_vip") or role == "vip")
    new_user = User(
        full_name=full_name,
        fio_norm=norm,
        group_name=group_name,
        code=code,
        tg_id=tg_id if tg_id else None,
        role=role if role != "vip" else "vip",
        is_vip=is_vip,
        is_blocked=False,
    )
    db.add(new_user)
    await db.flush()
    from app.core.login_gen import ensure_user_login
    await ensure_user_login(db, new_user)
    roles = {role}
    if is_vip:
        roles.add("vip")
        if role == "vip":
            roles.add("student")
    await set_roles(db, new_user, roles)
    return new_user


async def apply_update(db: AsyncSession, target: User, payload: dict) -> User:
    if payload.get("full_name"):
        target.full_name = str(payload["full_name"]).strip()
        target.fio_norm = normalize_fio(target.full_name)
    if payload.get("group_name") and payload["group_name"] != target.group_name:
        if not group_exists(payload["group_name"]):
            raise ValueError("Неизвестная группа")
        target.group_name = payload["group_name"]
    if payload.get("code"):
        new_code = str(payload["code"]).strip().upper()
        if new_code != target.code and (await db.execute(
            select(User.id).where(User.code == new_code, User.id != target.id)
        )).first():
            raise ValueError("Такой код входа уже выдан другому пользователю")
        if new_code != (target.code or "").upper():
            from app.core.entry_code import reset_entry_code_usage
            reset_entry_code_usage(target)
        target.code = new_code
    if "tg_id" in payload:
        new_tg = payload["tg_id"] if payload["tg_id"] else None
        if new_tg and (await db.execute(
            select(User.id).where(User.tg_id == new_tg, User.id != target.id)
        )).first():
            raise ValueError("Этот Telegram ID уже привязан к другому пользователю")
        target.tg_id = new_tg
    if payload.get("role"):
        await set_primary_role(db, target, str(payload["role"]))
    if "is_vip" in payload and payload["is_vip"] is not None:
        from app.core.roles import fetch_roles
        want_vip = bool(payload["is_vip"])
        cur = await fetch_roles(db, target.id)
        cur.add(target.role or "student")
        if want_vip:
            cur.add("vip")
        else:
            cur.discard("vip")
            if (target.role or "") == "vip":
                cur.discard("vip")
                cur.add("student")
        await set_roles(db, target, cur)
    if "is_blocked" in payload and payload["is_blocked"] is not None:
        target.is_blocked = bool(payload["is_blocked"])
    from app.core.login_gen import ensure_user_login
    await ensure_user_login(db, target)
    return target


async def apply_delete(db: AsyncSession, target: User) -> None:
    from sqlalchemy import delete as sa_delete, update as sa_update
    from app.models.models import AuthSession, LinkCode, Subject, UserIdentity, UserRole, UserCuratorGroup

    # Преподаватель удаляется — дисциплины остаются без привязки (teacher_user_id не FK)
    await db.execute(
        sa_update(Subject).where(Subject.teacher_user_id == target.id).values(teacher_user_id=None)
    )
    for model in (UserIdentity, AuthSession, LinkCode, UserRole, UserCuratorGroup):
        await db.execute(sa_delete(model).where(model.user_id == target.id))
    await db.delete(target)


async def decide_request(
    db: AsyncSession,
    req: StudentChangeRequest,
    *,
    approver: User,
    approve: bool,
    note: str = "",
) -> dict:
    if req.status != "pending":
        raise ValueError("Заявка уже рассмотрена")
    req.decided_at = datetime.utcnow()
    req.decided_by = approver.id
    req.decision_note = (note or "")[:200]
    if not approve:
        req.status = "rejected"
        return {"status": "rejected", "id": req.id}

    payload = loads_payload(req.payload_json)
    if req.action == "create":
        user = await apply_create(db, payload)
        req.status = "approved"
        return {"status": "approved", "id": req.id, "user_id": user.id}
    if req.action == "update":
        if not req.target_user_id:
            raise ValueError("Нет целевого пользователя")
        target = await db.get(User, req.target_user_id)
        if not target:
            raise ValueError("Пользователь удалён")
        await apply_update(db, target, payload)
        req.status = "approved"
        return {"status": "approved", "id": req.id, "user_id": target.id}
    if req.action == "delete":
        if not req.target_user_id:
            raise ValueError("Нет целевого пользователя")
        target = await db.get(User, req.target_user_id)
        if target:
            await apply_delete(db, target)
        req.status = "approved"
        return {"status": "approved", "id": req.id}
    raise ValueError(f"Неизвестное действие: {req.action}")
