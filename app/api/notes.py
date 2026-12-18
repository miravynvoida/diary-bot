"""Конспекты лекций/практик (MVP)."""
import json
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, verify_group_access, resolve_scope, require_subject_in_scope
from app.core.groups import scope_names, scope_names_for_user
from app.core.group_settings import get_group_setting
from app.models.models import User, LectureNote, Subject, StoredFile
from app.services.file_store import save_upload, delete_file

router = APIRouter(prefix="/api/notes", tags=["Notes"])


class NoteCreate(BaseModel):
    subject_id: int
    kind: str = "lecture"  # lecture | practice
    title: str
    date_iso: str | None = None
    pair: int | None = None
    body: str = ""
    group_name: str = "all"
    files: list[dict] = []


class NoteUpdate(BaseModel):
    kind: str | None = None
    title: str | None = None
    date_iso: str | None = None
    pair: int | None = None
    body: str | None = None
    files: list[dict] | None = None


def _parse_files(raw: str | None) -> list:
    try:
        return json.loads(raw) if raw else []
    except Exception:
        return []


def _serialize(n: LectureNote, subject: Subject | None = None) -> dict:
    return {
        "id": n.id,
        "subject_id": n.subject_id,
        "subject_name": subject.name if subject else None,
        "subject_emoji": subject.emoji if subject else None,
        "group_name": n.group_name,
        "kind": n.kind,
        "title": n.title,
        "date_iso": n.date_iso,
        "pair": n.pair,
        "body": n.body or "",
        "files": _parse_files(n.files),
        "created_by": n.created_by,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


async def _notes_hidden(db: AsyncSession) -> bool:
    return await get_group_setting(db, "hide_notes") == "true"


@router.get("")
async def list_notes(
    group: str | None = Query(default=None),
    subject_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if await _notes_hidden(db) and user.role not in ("admin", "starosta", "teacher"):
        return []
    stmt = select(LectureNote, Subject).join(Subject, LectureNote.subject_id == Subject.id)
    if subject_id:
        stmt = stmt.where(LectureNote.subject_id == subject_id)
    if group:
        stmt = stmt.where(LectureNote.group_name.in_(scope_names(resolve_scope(user, group))))
    else:
        allowed = scope_names_for_user(user)
        if allowed is not None:
            stmt = stmt.where(LectureNote.group_name.in_(allowed))
    stmt = stmt.order_by(LectureNote.id.desc())
    rows = (await db.execute(stmt)).all()
    return [_serialize(n, s) for n, s in rows]


@router.post("")
async def create_note(
    payload: NoteCreate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    kind = payload.kind if payload.kind in ("lecture", "practice") else "lecture"
    target = resolve_scope(user, payload.group_name, write=True)
    await require_subject_in_scope(db, payload.subject_id, target)
    title = payload.title.strip()
    if len(title) < 2:
        raise HTTPException(status_code=422, detail="Укажите название")
    note = LectureNote(
        subject_id=payload.subject_id,
        group_name=target,
        kind=kind,
        title=title[:200],
        date_iso=payload.date_iso,
        pair=payload.pair,
        body=(payload.body or "")[:8000],
        files=json.dumps(payload.files or [], ensure_ascii=False),
        created_by=user.id,
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)
    subj = (await db.execute(select(Subject).where(Subject.id == note.subject_id))).scalar_one_or_none()
    return _serialize(note, subj)


@router.put("/{note_id}")
async def update_note(
    note_id: int,
    payload: NoteUpdate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    note = (await db.execute(select(LectureNote).where(LectureNote.id == note_id))).scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Конспект не найден")
    if not verify_group_access(user, note.group_name):
        raise HTTPException(status_code=403, detail="Чужой поток/группа")
    if payload.kind is not None:
        note.kind = payload.kind if payload.kind in ("lecture", "practice") else note.kind
    if payload.title is not None:
        note.title = payload.title.strip()[:200]
    if payload.date_iso is not None:
        note.date_iso = payload.date_iso or None
    if payload.pair is not None:
        note.pair = payload.pair
    if payload.body is not None:
        note.body = payload.body[:8000]
    if payload.files is not None:
        note.files = json.dumps(payload.files, ensure_ascii=False)
    await db.commit()
    subj = (await db.execute(select(Subject).where(Subject.id == note.subject_id))).scalar_one_or_none()
    return _serialize(note, subj)


@router.delete("/{note_id}")
async def delete_note(
    note_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    note = (await db.execute(select(LectureNote).where(LectureNote.id == note_id))).scalar_one_or_none()
    if not note:
        return {"status": "deleted"}
    if not verify_group_access(user, note.group_name):
        raise HTTPException(status_code=403, detail="Чужой поток/группа")
    for f in _parse_files(note.files):
        sid = f.get("storage_id") or f.get("storage_file_id")
        if sid:
            stored = (await db.execute(select(StoredFile).where(StoredFile.id == int(sid)))).scalar_one_or_none()
            if stored:
                delete_file(stored)
                await db.delete(stored)
    await db.delete(note)
    await db.commit()
    return {"status": "deleted"}


@router.post("/upload-file")
async def upload_note_file(
    group_name: str = Form("all"),
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Загрузить вложение конспекта → вернуть дескриптор для поля files."""
    target = resolve_scope(user, group_name, write=True)
    if not file.filename:
        raise HTTPException(status_code=400, detail="Нет файла")
    stored = await save_upload(db, file, uploaded_by=user.id, group_name=target)
    await db.commit()
    mime = stored.mime or ""
    ftype = "photo" if mime.startswith("image/") else "document"
    return {
        "type": ftype,
        "name": stored.original_name,
        "storage_id": stored.id,
        "url": f"/api/files/{stored.id}",
        "size": stored.size,
    }
