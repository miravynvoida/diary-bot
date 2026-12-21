"""Почта в ботах: ящик, история переписки, выбор группы старосты."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.groups import (
    all_group_names,
    group_exists,
    groups_of_stream,
    is_global_admin,
    stream_id_of,
    user_stream_id,
)
from app.models.models import Ticket, User
from app.services import schedule_utils as su

INBOX_PAGE = 8


def starosta_groups_for(user: User) -> list[str]:
    """Группы, старосте которых пользователь может написать."""
    if group_exists(user.group_name):
        return [user.group_name]
    if is_global_admin(user):
        return [g for g in all_group_names() if group_exists(g)]
    sid = user_stream_id(user) or stream_id_of(user.group_name)
    return [g for g in groups_of_stream(sid) if group_exists(g)]


def needs_starosta_group_pick(user: User) -> bool:
    return not group_exists(user.group_name)


def _stream_scopes(user: User) -> list[str] | None:
    if is_global_admin(user):
        return None
    from app.core.groups import get_stream
    sid = user_stream_id(user)
    st = get_stream(sid) if sid is not None else None
    if not st:
        return [user.group_name] if user.group_name else []
    return [st.shared_tag] + groups_of_stream(st.id)


async def list_mail_teachers(db: AsyncSession, user: User, *, limit: int = 30) -> list[User]:
    stmt = select(User).where(User.role == "teacher").order_by(User.full_name)
    scopes = _stream_scopes(user)
    if scopes is not None:
        stmt = stmt.where(User.group_name.in_(scopes or ["__none__"]))
    rows = (await db.execute(stmt)).scalars().all()
    return list(rows)[:limit]


async def list_mail_admins(db: AsyncSession, user: User, *, limit: int = 20) -> list[User]:
    _ = user
    rows = (
        await db.execute(
            select(User).where(User.role.in_(("admin", "uch_otdel", "director"))).order_by(User.full_name)
        )
    ).scalars().all()
    return list(rows)[:limit]


async def list_inbox(db: AsyncSession, user: User, *, offset: int = 0, limit: int = INBOX_PAGE) -> tuple[list[Ticket], int]:
    from app.api.tickets import _can_view

    rows = (
        await db.execute(
            select(Ticket)
            .options(selectinload(Ticket.student), selectinload(Ticket.replies))
            .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
        )
    ).scalars().all()
    visible: list[Ticket] = []
    for t in rows:
        if await _can_view(db, user, t):
            visible.append(t)
    total = len(visible)
    return visible[offset:offset + limit], total


async def load_ticket(db: AsyncSession, user: User, ticket_id: int) -> Ticket | None:
    from app.api.tickets import _can_view

    t = (
        await db.execute(
            select(Ticket)
            .where(Ticket.id == ticket_id)
            .options(selectinload(Ticket.student), selectinload(Ticket.replies))
        )
    ).scalar_one_or_none()
    if not t or not await _can_view(db, user, t):
        return None
    return t


def _fmt_dt(value) -> str:
    if not value:
        return ""
    try:
        from datetime import timezone
        from app.core.config import MSK
        dt = value.replace(tzinfo=timezone.utc).astimezone(MSK) if value.tzinfo is None else value.astimezone(MSK)
        return dt.strftime("%d.%m.%y %H:%M")
    except Exception:
        return ""


def thread_html(t: Ticket, *, limit: int = 3500) -> str:
    status = {"open": "открыто", "answered": "есть ответ", "closed": "закрыто"}.get(t.status or "", t.status or "")
    lines = [
        f"✉️ <b>Письмо №{t.number or t.id}</b> · {su.esc(t.group_name or '')}",
        f"Тема: {su.esc(t.subject or '—')}",
        f"Статус: {su.esc(status)}",
        "",
    ]
    replies = list(t.replies or [])
    chunks: list[str] = []
    for r in replies:
        who = su.esc(r.author_name or "—")
        role = su.esc(r.author_role or "")
        when = _fmt_dt(r.created_at)
        head = f"<b>{who}</b>" + (f" · {role}" if role else "") + (f" · {when}" if when else "")
        chunks.append(head + "\n" + su.esc(r.text or ""))
    body = "\n\n".join(chunks) if chunks else "Сообщений пока нет."
    text = "\n".join(lines) + body
    if len(text) <= limit:
        return text
    # Оставляем шапку и хвост переписки
    keep = []
    size = len("\n".join(lines)) + 40
    for chunk in reversed(chunks):
        if size + len(chunk) + 2 > limit:
            break
        keep.append(chunk)
        size += len(chunk) + 2
    keep.reverse()
    omitted = len(chunks) - len(keep)
    prefix = f"…ещё {omitted} сообщ. выше\n\n" if omitted else ""
    return "\n".join(lines) + prefix + "\n\n".join(keep)


def inbox_line(t: Ticket) -> str:
    status = {"open": "откр.", "answered": "отв.", "closed": "закр."}.get(t.status or "", t.status or "")
    subj = (t.subject or "без темы")[:28]
    return f"№{t.number or t.id} · {subj} · {status}"
