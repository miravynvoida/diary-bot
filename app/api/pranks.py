"""Приколы создателя (OWNER_IDS): загрузить фото/видео → выбрать цель → один показ при входе в Mini App."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.identity import is_owner
from app.core.security import get_authenticated_user, require_owner
from app.models.models import Prank, StoredFile, User
from app.services.file_store import content_available, delete_file, open_for_response, save_upload

router = APIRouter(prefix="/api/prank", tags=["Pranks"])

_ALLOWED_IMAGE = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_ALLOWED_VIDEO = {"video/mp4", "video/webm", "video/quicktime"}
_MAX_DURATION = 15
_MIN_DURATION = 3


def _kind_from_mime(mime: str, filename: str = "") -> str:
    m = (mime or "").lower().split(";")[0].strip()
    if m in _ALLOWED_IMAGE or m.startswith("image/"):
        return "image"
    if m in _ALLOWED_VIDEO or m.startswith("video/"):
        return "video"
    ext = (filename or "").rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    if ext in ("jpg", "jpeg", "png", "webp", "gif"):
        return "image"
    if ext in ("mp4", "webm", "mov", "m4v"):
        return "video"
    raise HTTPException(status_code=400, detail="Нужно фото (jpg/png/webp/gif) или видео (mp4/webm)")


def _clamp_duration(raw: int | None) -> int:
    try:
        n = int(raw) if raw is not None else 5
    except (TypeError, ValueError):
        n = 5
    return max(_MIN_DURATION, min(_MAX_DURATION, n))


def _serialize(p: Prank, target: User | None = None, file_row: StoredFile | None = None) -> dict:
    return {
        "id": p.id,
        "target_user_id": p.target_user_id,
        "target_name": target.full_name if target else None,
        "target_group": target.group_name if target else None,
        "kind": p.kind,
        "duration_sec": p.duration_sec,
        "caption": p.caption or "",
        "created_at": p.created_at.isoformat() + "Z" if p.created_at else None,
        "shown_at": p.shown_at.isoformat() + "Z" if p.shown_at else None,
        "pending": p.shown_at is None,
        "file_name": file_row.original_name if file_row else None,
        "mime": file_row.mime if file_row else None,
    }


async def _pending_for(db: AsyncSession, user_id: int) -> Prank | None:
    return (
        await db.execute(
            select(Prank)
            .where(Prank.target_user_id == user_id, Prank.shown_at.is_(None))
            .order_by(Prank.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()


@router.get("/pending")
async def pending_prank(
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    """Активный прикол для текущего пользователя (без техработ — чтобы показать даже при maintenance bypass)."""
    p = await _pending_for(db, user.id)
    if not p:
        return {"prank": None}
    return {
        "prank": {
            "id": p.id,
            "kind": p.kind,
            "duration_sec": p.duration_sec,
            "caption": p.caption or "",
        }
    }


@router.post("/{prank_id}/ack")
async def ack_prank(
    prank_id: int,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    p = (await db.execute(select(Prank).where(Prank.id == prank_id))).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Прикол не найден")
    if p.target_user_id != user.id and not is_owner(user):
        raise HTTPException(status_code=403, detail="Не ваш прикол")
    if p.shown_at is None:
        p.shown_at = datetime.utcnow()
        await db.commit()
    return {"ok": True}


@router.get("/{prank_id}/media")
async def prank_media(
    prank_id: int,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    p = (await db.execute(select(Prank).where(Prank.id == prank_id))).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Прикол не найден")
    if p.target_user_id != user.id and not is_owner(user):
        raise HTTPException(status_code=403, detail="Нет доступа")
    row = (await db.execute(select(StoredFile).where(StoredFile.id == p.storage_file_id))).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Файл не найден")
    if not content_available(row):
        raise HTTPException(status_code=404, detail="Файл отсутствует в хранилище")
    media = row.mime or "application/octet-stream"
    filename = row.original_name or "prank"
    try:
        kind, path, iterator = await open_for_response(row)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Файл отсутствует в хранилище")
    if kind == "local" and path is not None:
        return FileResponse(path, media_type=media, filename=filename)
    from fastapi.responses import StreamingResponse
    assert iterator is not None
    return StreamingResponse(
        iterator,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/owner/list")
async def list_pranks(
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
    pending_only: bool = False,
    limit: int = 50,
):
    q = select(Prank).order_by(Prank.created_at.desc()).limit(min(100, max(1, limit)))
    if pending_only:
        q = q.where(Prank.shown_at.is_(None))
    rows = (await db.execute(q)).scalars().all()
    if not rows:
        return {"items": []}
    uids = {p.target_user_id for p in rows} | {p.created_by for p in rows}
    fids = {p.storage_file_id for p in rows}
    users = {
        u.id: u
        for u in (
            await db.execute(select(User).where(User.id.in_(uids)))
        ).scalars().all()
    }
    files = {
        f.id: f
        for f in (
            await db.execute(select(StoredFile).where(StoredFile.id.in_(fids)))
        ).scalars().all()
    }
    return {"items": [_serialize(p, users.get(p.target_user_id), files.get(p.storage_file_id)) for p in rows]}


@router.get("/owner/targets")
async def search_targets(
    q: str = "",
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
    limit: int = 40,
):
    """Поиск людей для прикола (ФИО / группа)."""
    query = select(User).order_by(User.full_name).limit(min(80, max(1, limit)))
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        query = query.where(or_(User.full_name.ilike(like), User.group_name.ilike(like)))
    rows = (await db.execute(query)).scalars().all()
    return {
        "items": [
            {
                "id": u.id,
                "full_name": u.full_name,
                "group_name": u.group_name,
                "role": u.role,
                "has_tg": bool(u.tg_id),
            }
            for u in rows
        ]
    }


@router.post("/owner/create")
async def create_prank(
    target_user_id: int = Form(...),
    duration_sec: int = Form(5),
    caption: str = Form(""),
    file: UploadFile = File(...),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    target = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")

    kind = _kind_from_mime(file.content_type or "", file.filename or "")
    duration = _clamp_duration(duration_sec)
    cap = (caption or "").strip()[:200]

    stored = await save_upload(
        db,
        file,
        uploaded_by=owner.id,
        group_name=(target.group_name or "all")[:20] or "all",
    )
    try:
        kind = _kind_from_mime(stored.mime, stored.original_name or "")
    except HTTPException:
        delete_file(stored)
        await db.delete(stored)
        await db.commit()
        raise

    prank = Prank(
        target_user_id=target.id,
        storage_file_id=stored.id,
        kind=kind,
        duration_sec=duration,
        caption=cap,
        created_by=owner.id,
    )
    db.add(prank)
    await db.commit()
    await db.refresh(prank)
    return _serialize(prank, target, stored)


@router.delete("/owner/{prank_id}")
async def delete_prank(
    prank_id: int,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    p = (await db.execute(select(Prank).where(Prank.id == prank_id))).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Прикол не найден")
    row = (await db.execute(select(StoredFile).where(StoredFile.id == p.storage_file_id))).scalar_one_or_none()
    await db.delete(p)
    if row:
        delete_file(row)
        await db.delete(row)
    await db.commit()
    return {"ok": True}
