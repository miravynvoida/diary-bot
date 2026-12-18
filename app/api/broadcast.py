"""Рассылка студентам группы (админ / староста / преподаватель) + шаблоны."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.models.models import User
from app.services import broadcast as bc
from app.services.file_store import attachment_dict, save_upload

router = APIRouter(prefix="/api/broadcast", tags=["Broadcast"])


class BroadcastIn(BaseModel):
    group: str = Field(min_length=1, max_length=40)
    text: str = Field(default="", max_length=4000)
    files: list[dict] = Field(default_factory=list)


class TemplateIn(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=4000)
    kind: str = Field(default="broadcast")
    id: str | None = None


@router.get("/templates")
async def list_templates(
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    items = await bc.load_templates(db)
    return {"templates": items}


@router.post("/templates")
async def save_template(
    payload: TemplateIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    row = await bc.upsert_template(
        db,
        title=payload.title,
        body=payload.body,
        kind=payload.kind or "broadcast",
        template_id=payload.id,
    )
    await db.commit()
    return {"template": row}


@router.delete("/templates/{template_id}")
async def remove_template(
    template_id: str,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    ok = await bc.delete_template(db, template_id)
    await db.commit()
    if not ok:
        raise HTTPException(status_code=404, detail="Шаблон не найден")
    return {"status": "deleted"}


@router.post("")
async def post_broadcast(
    payload: BroadcastIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await bc.send_group_broadcast(
            db,
            actor=user,
            group=payload.group,
            text=payload.text,
            files=payload.files or None,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"status": "ok", **result}


@router.post("/upload")
async def upload_broadcast_file(
    group: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Загрузить вложение для рассылки → attachment_dict."""
    if not await bc.can_broadcast_to(db, user, group):
        raise HTTPException(status_code=403, detail="Нет доступа к группе")
    stored = await save_upload(
        db,
        file,
        uploaded_by=user.id,
        group_name=group,
    )
    await db.commit()
    await db.refresh(stored)
    ftype = "photo" if (stored.mime or "").startswith("image/") else "document"
    return {"file": attachment_dict(stored, ftype=ftype)}
