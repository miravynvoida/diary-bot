"""Уведомления об отчислении: выдача админом → полный экран → ack → плашка → clear."""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import ADMIN_IDS
from app.core.database import get_db
from app.core.security import (
    can_manage_member,
    get_authenticated_user,
    is_group_starosta,
    require_roles,
)
from app.models.models import ExpulsionNotice, User

router = APIRouter(tags=["Expulsion"])

_ACTIVE = ("pending", "acknowledged")
_MAX_DEBTS = 12


class DebtItem(BaseModel):
    label: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., min_length=1, max_length=40)


class ExpulsionCreate(BaseModel):
    user_id: int
    semester_label: str = Field(default="1 семестр", max_length=80)
    deadline_text: str = Field(default="", max_length=120)
    instruction: str = Field(
        default="Обратитесь к старосте группы и преподавателям",
        max_length=300,
    )
    debts: list[DebtItem] = Field(default_factory=list)


def _parse_debts(raw: str | None) -> list[dict]:
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()[:120]
        value = str(item.get("value") or "").strip()[:40]
        if label and value:
            out.append({"label": label, "value": value})
    return out


def serialize_notice(n: ExpulsionNotice) -> dict:
    return {
        "id": n.id,
        "target_user_id": n.target_user_id,
        "status": n.status,
        "semester_label": n.semester_label or "",
        "deadline_text": n.deadline_text or "",
        "instruction": n.instruction or "",
        "debts": _parse_debts(n.debts_json),
        "created_at": n.created_at.isoformat() + "Z" if n.created_at else None,
        "acknowledged_at": n.acknowledged_at.isoformat() + "Z" if n.acknowledged_at else None,
    }


async def active_for_user(db: AsyncSession, user_id: int) -> ExpulsionNotice | None:
    return (
        await db.execute(
            select(ExpulsionNotice)
            .where(
                ExpulsionNotice.target_user_id == user_id,
                ExpulsionNotice.status.in_(_ACTIVE),
            )
            .order_by(ExpulsionNotice.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _assert_manageable(actor: User, target: User) -> None:
    if not can_manage_member(actor, target):
        raise HTTPException(status_code=403, detail="Нет прав на этого пользователя")
    if (target.role or "") in ("admin", "uch_otdel", "director", "founder") or (
        target.tg_id and target.tg_id in ADMIN_IDS
    ):
        raise HTTPException(status_code=400, detail="Нельзя выдать уведомление администратору")


@router.post("/api/expulsion/{notice_id}/ack")
async def ack_expulsion(
    notice_id: int,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    n = (
        await db.execute(select(ExpulsionNotice).where(ExpulsionNotice.id == notice_id))
    ).scalar_one_or_none()
    if not n:
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    if n.target_user_id != user.id:
        raise HTTPException(status_code=403, detail="Не ваше уведомление")
    if n.status == "cleared":
        raise HTTPException(status_code=400, detail="Уведомление уже снято")
    if n.status == "pending":
        n.status = "acknowledged"
        n.acknowledged_at = datetime.utcnow()
        await db.commit()
        await db.refresh(n)
    return serialize_notice(n)


@router.get("/api/admin/expulsion")
async def get_admin_expulsion(
    user_id: int = Query(...),
    user: User = Depends(require_roles(["admin", "uch_otdel", "director"])),
    db: AsyncSession = Depends(get_db),
):
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Староста не выдаёт уведомления об отчислении")
    target = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")
    if not can_manage_member(user, target):
        raise HTTPException(status_code=403, detail="Нет доступа")
    n = await active_for_user(db, user_id)
    return {"notice": serialize_notice(n) if n else None}


@router.post("/api/admin/expulsion")
async def create_expulsion(
    payload: ExpulsionCreate,
    user: User = Depends(require_roles(["admin", "uch_otdel", "director"])),
    db: AsyncSession = Depends(get_db),
):
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Староста не выдаёт уведомления об отчислении")
    target = (await db.execute(select(User).where(User.id == payload.user_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")
    _assert_manageable(user, target)

    debts = [
        {"label": d.label.strip()[:120], "value": d.value.strip()[:40]}
        for d in (payload.debts or [])
        if d.label.strip() and d.value.strip()
    ][:_MAX_DEBTS]
    if not debts:
        raise HTTPException(status_code=400, detail="Добавьте хотя бы одну задолженность")

    existing = await active_for_user(db, target.id)
    if existing:
        existing.status = "cleared"
        existing.cleared_at = datetime.utcnow()
        existing.cleared_by = user.id

    notice = ExpulsionNotice(
        target_user_id=target.id,
        created_by=user.id,
        semester_label=(payload.semester_label or "1 семестр").strip()[:80] or "1 семестр",
        deadline_text=(payload.deadline_text or "").strip()[:120],
        instruction=(
            payload.instruction or "Обратитесь к старосте группы и преподавателям"
        ).strip()[:300],
        debts_json=json.dumps(debts, ensure_ascii=False),
        status="pending",
    )
    db.add(notice)
    await db.commit()
    await db.refresh(notice)
    return serialize_notice(notice)


@router.post("/api/admin/expulsion/{notice_id}/clear")
async def clear_expulsion(
    notice_id: int,
    user: User = Depends(require_roles(["admin", "uch_otdel", "director"])),
    db: AsyncSession = Depends(get_db),
):
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Староста не управляет уведомлениями об отчислении")
    n = (
        await db.execute(select(ExpulsionNotice).where(ExpulsionNotice.id == notice_id))
    ).scalar_one_or_none()
    if not n:
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    target = (await db.execute(select(User).where(User.id == n.target_user_id))).scalar_one_or_none()
    if not target or not can_manage_member(user, target):
        raise HTTPException(status_code=403, detail="Нет прав")
    if n.status != "cleared":
        n.status = "cleared"
        n.cleared_at = datetime.utcnow()
        n.cleared_by = user.id
        await db.commit()
        await db.refresh(n)
    return serialize_notice(n)
