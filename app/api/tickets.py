"""Почта: каналы starosta / admin / teacher / tech (legacy group → starosta)."""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import MSK, OWNER_IDS
from app.core.features import feature_enabled
from app.core.groups import (
    group_exists,
    default_group_for,
    is_global_admin,
    user_stream_id,
    stream_id_of,
    groups_of_stream,
    get_stream,
)
from app.core.identity import is_owner
from app.core.database import get_db
from app.core.roles import ROLE_TECH_SUPPORT, roles_of, has_role_sync
from app.core.security import get_current_user
from app.models.models import User, Ticket, TicketReply, UserRole
from app.services import mail_subjects as mail_subj
from app.services.file_store import attachment_dict, save_upload
from app.services.tg_files import parse_files

router = APIRouter(prefix="/api/tickets", tags=["Mail"])

CHANNELS = {"tech", "starosta", "admin", "teacher", "group", "student"}  # group = legacy
GROUP_CATEGORIES = {"grades", "schedule", "other"}
_LEGACY_CAT_TO_CHANNEL = {
    "technical": "tech",
    "grades": "starosta",
    "schedule": "starosta",
    "other": "starosta",
}
STATUSES = {"open", "answered", "closed"}
STAFF_ROLES = {
    "admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta", "tech_support",
}


class TicketCreate(BaseModel):
    channel: str = "starosta"  # tech | starosta | admin | teacher | group(legacy)
    category: str = "other"
    subject: str = Field(default="", max_length=150)
    subject_id: str | None = None  # пресет из /subject-presets
    message: str = Field(min_length=1, max_length=4000)
    teacher_ids: list[int] = Field(default_factory=list)  # recipients for teacher/admin
    files: list[dict] = Field(default_factory=list)


class TicketReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    files: list[dict] = Field(default_factory=list)


class TicketStatusIn(BaseModel):
    status: str


def _parse_recipient_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [int(x) for x in data if str(x).isdigit() or isinstance(x, int)]
    except Exception:
        pass
    return []


def _dump_recipient_ids(ids: list[int]) -> str:
    return json.dumps(sorted(set(int(x) for x in ids)))


def _effective_channel(t: Ticket) -> str:
    ch = (t.channel or "").strip()
    if ch == "group":
        return "starosta"
    if ch in ("tech", "starosta", "admin", "teacher", "student"):
        return ch
    return _LEGACY_CAT_TO_CHANNEL.get(t.category or "other", "starosta")


def _is_staff(user: User) -> bool:
    return user.role in STAFF_ROLES or is_global_admin(user) or is_owner(user)


def _fmt(dt: datetime | None) -> str:
    if not dt:
        return ""
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc).astimezone(MSK).strftime("%d.%m.%y в %H:%M")


def _files_list(raw: str | None) -> list[dict]:
    return parse_files(raw or "[]")


def _serialize(t: Ticket, *, recipient_names: dict[int, str] | None = None) -> dict:
    tids = _parse_recipient_ids(t.teacher_ids)
    names = recipient_names or {}
    ch = _effective_channel(t)
    return {
        "id": t.id,
        "number": t.number or t.id,
        "student_id": t.student_id,
        "student_name": t.student.full_name if t.student else "—",
        "group_name": t.group_name,
        "channel": ch,
        "category": t.category,
        "teacher_ids": tids,
        "teacher_names": [names.get(i) or f"#{i}" for i in tids] if ch != "tech" else [],
        "subject": t.subject,
        "files": _files_list(getattr(t, "files", None)),
        "status": t.status,
        "created_at": _fmt(t.created_at),
        "updated_at": _fmt(t.updated_at),
        "replies": [
            {
                "id": r.id,
                "author_name": r.author_name,
                "author_role": r.author_role,
                "text": r.text,
                "files": _files_list(getattr(r, "files", None)),
                "created_at": _fmt(r.created_at),
            }
            for r in t.replies
        ],
    }


async def _load(db: AsyncSession, ticket_id: int) -> Ticket:
    t = (
        await db.execute(
            select(Ticket)
            .where(Ticket.id == ticket_id)
            .options(selectinload(Ticket.replies), selectinload(Ticket.student))
        )
    ).scalar_one_or_none()
    if not t:
        raise HTTPException(status_code=404, detail="Письмо не найдено")
    return t


async def _user_has_tech_inbox(db: AsyncSession, user: User) -> bool:
    if is_owner(user):
        return True
    roles = await roles_of(db, user)
    return has_role_sync(roles, ROLE_TECH_SUPPORT) or (user.role or "") == ROLE_TECH_SUPPORT


def _can_view_sync(user: User, t: Ticket, *, tech_ok: bool) -> bool:
    if t.student_id == user.id:
        return True
    ch = _effective_channel(t)
    if ch == "tech":
        return tech_ok
    if ch == "starosta":
        if is_global_admin(user) and not is_owner(user):
            # уч. отдел видит письма старосте своего контура; owner — через tech_ok только tech
            return True
        if is_owner(user):
            return True
        if user.role in ("starosta", "zam_starosta") and user.group_name == t.group_name:
            return True
        return False
    if ch in ("teacher", "admin", "student"):
        return user.id in _parse_recipient_ids(t.teacher_ids)
    return False


async def _can_view(db: AsyncSession, user: User, t: Ticket) -> bool:
    tech_ok = await _user_has_tech_inbox(db, user) if _effective_channel(t) == "tech" else False
    # owner видит starosta/admin только если адресат или автор — иначе нет (кроме tech)
    ch = _effective_channel(t)
    if ch == "tech":
        return t.student_id == user.id or await _user_has_tech_inbox(db, user)
    if t.student_id == user.id:
        return True
    if ch == "starosta":
        if user.role in ("starosta", "zam_starosta") and user.group_name == t.group_name:
            return True
        # uch_otdel / director могут смотреть письма группы в своём потоке
        if (user.role or "") in ("uch_otdel", "director", "admin") or is_global_admin(user):
            if is_owner(user) and (user.role or "") not in ("uch_otdel", "director", "admin"):
                # чистый owner-студент — не видит чужие starosta-письма
                return False
            sid = user_stream_id(user)
            return sid is None or stream_id_of(t.group_name) == sid or is_global_admin(user)
        return False
    if ch in ("teacher", "admin", "student"):
        return user.id in _parse_recipient_ids(t.teacher_ids)
    return False


def _check_access_sync_raise(ok: bool) -> None:
    if not ok:
        raise HTTPException(status_code=403, detail="Нет доступа к этому письму")


def _short(fio: str) -> str:
    return " ".join((fio or "").split()[:2])


async def _notify_user(user: User | None, text: str, *, files_json: str | None = None) -> None:
    if not user:
        return
    try:
        from app.services.notify import notify_user
        await notify_user(user, text, files_json=files_json)
    except Exception:
        pass


@router.get("/subject-presets")
async def subject_presets(
    channel: str = Query(default="starosta"),
    user: User = Depends(get_current_user),
):
    ch = channel if channel in CHANNELS else "starosta"
    if ch == "group":
        ch = "starosta"
    return {"channel": ch, "presets": mail_subj.presets_for(ch)}


@router.post("/upload")
async def upload_ticket_file(
    file: UploadFile = File(...),
    group: str | None = Form(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Вложение к письму / ответу → attachment_dict."""
    g = group if group and group_exists(group) else (
        user.group_name if group_exists(user.group_name) else default_group_for(user) or "all"
    )
    stored = await save_upload(db, file, uploaded_by=user.id, group_name=g)
    await db.commit()
    await db.refresh(stored)
    ftype = "photo" if (stored.mime or "").startswith("image/") else "document"
    return {"file": attachment_dict(stored, ftype=ftype)}


async def _name_map(db: AsyncSession, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {u.id: u.full_name for u in rows}


def _hide_owner(u: User) -> bool:
    return is_owner(u) or (u.role or "") == "founder" or (u.tg_id and u.tg_id in (OWNER_IDS or []))


@router.get("/recipients")
async def list_mail_recipients(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Преподаватели потока + сотрудники администрации (+ студенты для staff)."""
    from app.core.role_defs import codes_with_mail_inbox
    from app.core.roles import roles_of as roles_of_user
    from app.core.groups import all_group_names

    sid = user_stream_id(user)
    st = get_stream(sid) if sid is not None else None
    scopes: list[str] = []
    if st:
        scopes = [st.shared_tag] + groups_of_stream(st.id)

    # Teachers
    t_stmt = select(User).where(User.role == "teacher").order_by(User.full_name)
    if scopes:
        t_stmt = t_stmt.where(User.group_name.in_(scopes))
    teachers = [u for u in (await db.execute(t_stmt)).scalars().all() if not _hide_owner(u)]

    # Also teachers via user_roles
    role_teacher_ids = list(
        (await db.execute(select(UserRole.user_id).where(UserRole.role == "teacher"))).scalars().all()
    )
    if role_teacher_ids:
        extra = (await db.execute(select(User).where(User.id.in_(role_teacher_ids)))).scalars().all()
        seen = {t.id for t in teachers}
        for u in extra:
            if u.id in seen or _hide_owner(u):
                continue
            if scopes and u.group_name not in scopes and not is_global_admin(user):
                continue
            teachers.append(u)
            seen.add(u.id)

    admin_codes = await codes_with_mail_inbox(db, "admin")
    admin_codes |= {"uch_otdel", "admin"}
    admin_ids = list(
        (await db.execute(select(UserRole.user_id).where(UserRole.role.in_(list(admin_codes))))).scalars().all()
    )
    a_stmt = select(User).where(
        or_(User.role.in_(list(admin_codes)), User.id.in_(admin_ids or [-1]))
    ).order_by(User.full_name)
    admin_staff = [u for u in (await db.execute(a_stmt)).scalars().all() if not _hide_owner(u)]

    students_out: list[dict] = []
    sender_roles = await roles_of_user(db, user)
    sender_roles.add(user.role or "")
    can_mail_students = bool(
        sender_roles & {"admin", "uch_otdel", "director", "founder", "teacher", "curator"}
    ) or is_global_admin(user)
    if can_mail_students:
        group_scopes = [g for g in (scopes or []) if g and not str(g).startswith("all")]
        if not group_scopes and is_global_admin(user):
            group_scopes = list(all_group_names())
        s_stmt = select(User).where(
            User.role.in_(("student", "vip", "starosta", "zam_starosta"))
        ).order_by(User.full_name)
        if group_scopes:
            s_stmt = s_stmt.where(User.group_name.in_(group_scopes))
        for s in (await db.execute(s_stmt)).scalars().all():
            if _hide_owner(s):
                continue
            students_out.append({
                "id": s.id,
                "full_name": s.full_name,
                "group_name": s.group_name,
                "role": s.role,
            })

    return {
        "teachers": [
            {"id": t.id, "full_name": t.full_name, "group_name": t.group_name}
            for t in sorted(teachers, key=lambda x: x.full_name or "")
        ],
        "admin_staff": [
            {"id": a.id, "full_name": a.full_name, "group_name": a.group_name, "role": a.role}
            for a in admin_staff
        ],
        "students": students_out,
        "can_mail_students": can_mail_students,
    }


@router.get("")
async def list_tickets(
    group: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Ticket)
        .options(selectinload(Ticket.replies), selectinload(Ticket.student))
        .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
    )
    items = (await db.execute(stmt)).scalars().all()

    visible: list[Ticket] = []
    for t in items:
        if not await _can_view(db, user, t):
            continue
        if group and group_exists(group) and t.group_name != group:
            if (user.role or "") in ("starosta", "zam_starosta") and t.group_name != group:
                continue
            if not is_global_admin(user) and not is_owner(user):
                if t.group_name != group and _effective_channel(t) == "starosta":
                    continue
        eff = _effective_channel(t)
        if channel and channel in CHANNELS:
            want = "starosta" if channel == "group" else channel
            if eff != want:
                continue
        visible.append(t)

    all_tids: set[int] = set()
    for t in visible:
        all_tids.update(_parse_recipient_ids(t.teacher_ids))
    names = await _name_map(db, list(all_tids))
    return {"tickets": [_serialize(t, recipient_names=names) for t in visible]}


@router.post("")
async def create_ticket(
    payload: TicketCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services import mail_compose as mc

    raw_ch = payload.channel if payload.channel in CHANNELS else _LEGACY_CAT_TO_CHANNEL.get(payload.category, "starosta")
    if payload.category == "technical" and payload.channel in ("group", "starosta"):
        raw_ch = "tech"
    try:
        result = await mc.create_mail(
            db,
            user=user,
            channel=raw_ch,
            message=payload.message,
            subject=payload.subject or "",
            subject_id=payload.subject_id,
            category=payload.category,
            teacher_ids=payload.teacher_ids,
            files=payload.files or None,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"status": "created", **result}


@router.post("/{ticket_id}/reply")
async def reply_ticket(
    ticket_id: int,
    payload: TicketReplyIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    t = await _load(db, ticket_id)
    _check_access_sync_raise(await _can_view(db, user, t))
    ch = _effective_channel(t)
    is_recipient = user.id in _parse_recipient_ids(t.teacher_ids)
    tech_ok = await _user_has_tech_inbox(db, user) if ch == "tech" else False
    can_staff_reply = (
        t.student_id != user.id
        and (
            _is_staff(user)
            or is_recipient
            or tech_ok
            or (ch == "starosta" and user.role in ("starosta", "zam_starosta"))
        )
    )
    if t.status == "closed" and t.student_id != user.id and not can_staff_reply:
        raise HTTPException(status_code=400, detail="Письмо закрыто. Создайте новое.")
    if t.status == "closed" and t.student_id == user.id:
        raise HTTPException(status_code=400, detail="Письмо закрыто. Создайте новое.")

    staff_reply = t.student_id != user.id
    # В tech-ответах не светим роль founder — показываем «Техподдержка»
    author_role = user.role or "student"
    author_name = _short(user.full_name)
    if ch == "tech" and staff_reply:
        author_role = ROLE_TECH_SUPPORT
        if is_owner(user):
            author_name = "Техподдержка"

    reply_files = json.dumps(payload.files or [], ensure_ascii=False) if payload.files else "[]"
    if payload.files:
        parse_files(reply_files)
    db.add(
        TicketReply(
            ticket_id=t.id,
            author_id=user.id,
            author_name=author_name,
            author_role=author_role,
            text=payload.text.strip(),
            files=reply_files,
        )
    )
    t.status = "answered" if staff_reply else "open"
    t.updated_at = datetime.utcnow()
    await db.commit()

    if staff_reply and t.student:
        await _notify_user(
            t.student,
            f"💬 Ответ на письмо №{t.number or t.id} «{t.subject}»:\n\n{payload.text.strip()}",
            files_json=reply_files if payload.files else None,
        )
    return {"status": "ok", "ticket_status": t.status}


@router.post("/{ticket_id}/status")
async def set_ticket_status(
    ticket_id: int,
    payload: TicketStatusIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if payload.status not in STATUSES:
        raise HTTPException(status_code=422, detail="status: open|answered|closed")
    t = await _load(db, ticket_id)
    _check_access_sync_raise(await _can_view(db, user, t))
    ch = _effective_channel(t)
    is_recipient = user.id in _parse_recipient_ids(t.teacher_ids)
    tech_ok = await _user_has_tech_inbox(db, user) if ch == "tech" else False
    can_manage = (
        _is_staff(user)
        or is_owner(user)
        or is_recipient
        or tech_ok
        or (t.student_id == user.id and payload.status == "closed")
    )
    if not can_manage:
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    if t.student_id == user.id and payload.status != "closed" and not _is_staff(user) and not tech_ok:
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    t.status = payload.status
    t.updated_at = datetime.utcnow()
    await db.commit()
    return {"status": "ok", "ticket_status": t.status}


def _can_delete_mail(user: User) -> bool:
    """Удалять письма: уч. отдел / директор / создатель / техподдержка."""
    if is_owner(user) or is_global_admin(user):
        return True
    return (user.role or "") in ("admin", "uch_otdel", "director", "founder", "tech_support")


@router.delete("/{ticket_id}")
async def delete_ticket(
    ticket_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not _can_delete_mail(user):
        raise HTTPException(status_code=403, detail="Недостаточно прав для удаления писем")
    t = await _load(db, ticket_id)
    _check_access_sync_raise(await _can_view(db, user, t))
    await db.delete(t)
    await db.commit()
    return {"status": "deleted", "id": ticket_id}


class TicketsPurgeIn(BaseModel):
    confirm: str


@router.post("/purge")
async def purge_tickets(
    payload: TicketsPurgeIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Удалить все письма, которые видны текущему сотруднику. confirm=УДАЛИТЬ."""
    if not _can_delete_mail(user):
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    if (payload.confirm or "").strip() != "УДАЛИТЬ":
        raise HTTPException(status_code=400, detail="Для подтверждения введите УДАЛИТЬ")
    rows = (await db.execute(select(Ticket).options(selectinload(Ticket.replies)))).scalars().all()
    deleted = 0
    for t in rows:
        if await _can_view(db, user, t):
            await db.delete(t)
            deleted += 1
    await db.commit()
    return {"status": "ok", "deleted": deleted}
