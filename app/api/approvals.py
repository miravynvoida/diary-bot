"""Заявки на изменение студентов: очередь для уч. отдела / директора / founder."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.groups import is_global_admin
from app.core.security import require_roles
from app.models.models import StudentChangeRequest, User
from app.services import student_requests as sr

router = APIRouter(prefix="/api/admin/student-requests", tags=["Student change requests"])


class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


def _row_out(r: StudentChangeRequest) -> dict:
    return {
        "id": r.id,
        "action": r.action,
        "status": r.status,
        "group_name": r.group_name,
        "target_user_id": r.target_user_id,
        "payload": sr.loads_payload(r.payload_json),
        "requester_id": r.requester_id,
        "requester_name": r.requester_name,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        "decided_by": r.decided_by,
        "decision_note": r.decision_note or "",
    }


@router.get("")
async def list_requests(
    status: str = Query(default="pending"),
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(StudentChangeRequest).order_by(StudentChangeRequest.id.desc()).limit(200)
    if status and status != "all":
        stmt = stmt.where(StudentChangeRequest.status == status)
    if group:
        stmt = stmt.where(StudentChangeRequest.group_name == group)
    elif not is_global_admin(user):
        stmt = stmt.where(StudentChangeRequest.group_name == user.group_name)
    rows = (await db.execute(stmt)).scalars().all()
    # староста видит свои заявки; уч. отдел — все (в scope)
    if not is_global_admin(user):
        rows = [r for r in rows if r.requester_id == user.id or r.group_name == user.group_name]
    return {"requests": [_row_out(r) for r in rows]}


@router.post("/{request_id}/decide")
async def decide(
    request_id: int,
    payload: DecideIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    if not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Подтверждать заявки может только уч. отдел / директор / создатель")
    req = await db.get(StudentChangeRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    try:
        result = await sr.decide_request(
            db, req, approver=user, approve=payload.approve, note=payload.note or ""
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await db.commit()
    return result
