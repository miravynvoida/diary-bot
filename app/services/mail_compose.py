"""Создание письма из API и ботов (общая логика)."""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import OWNER_IDS
from app.core.features import feature_enabled
from app.core.groups import (
    default_group_for,
    group_exists,
    is_global_admin,
    stream_id_of,
    user_stream_id,
)
from app.core.roles import ROLE_TECH_SUPPORT, roles_of
from app.models.models import Ticket, TicketReply, User, UserRole
from app.services import mail_subjects as mail_subj
from app.services import schedule_utils as su
from app.services.notify import notify_user
from app.services.tg_files import parse_files

logger = logging.getLogger(__name__)


async def _next_ticket_number(db: AsyncSession) -> int:
    """Номер письма: YYRRRR — год (2 цифры) + порядковый 0001…9999 в этом году (пример: 260001)."""
    yy = su.now().year % 100
    base = yy * 10_000  # 260000
    mx = (
        await db.execute(
            select(func.max(Ticket.number)).where(
                Ticket.number > base,
                Ticket.number < base + 10_000,
            )
        )
    ).scalar()
    return (mx or base) + 1

CHANNELS = {"tech", "starosta", "admin", "teacher", "group", "student"}
GROUP_CATEGORIES = {"grades", "schedule", "other"}
_STAFF_TO_STUDENT = {"admin", "uch_otdel", "director", "founder", "teacher", "curator"}


def _short(fio: str) -> str:
    return " ".join((fio or "").split()[:2])


def _dump_ids(ids: list[int]) -> str:
    return json.dumps(sorted(set(int(x) for x in ids)))


async def create_mail(
    db: AsyncSession,
    *,
    user: User,
    channel: str,
    message: str,
    subject: str = "",
    subject_id: str | None = None,
    category: str = "other",
    teacher_ids: list[int] | None = None,
    files: list[dict] | None = None,
    target_group: str | None = None,
) -> dict[str, Any]:
    """Создать письмо. Raises ValueError/PermissionError."""
    from app.core.role_defs import codes_with_mail_inbox

    raw_ch = channel if channel in CHANNELS else "starosta"
    ch = "starosta" if raw_ch == "group" else raw_ch
    own_group = user.group_name if group_exists(user.group_name) else None
    group = own_group or default_group_for(user)
    picked = (target_group or "").strip()
    if picked:
        if not group_exists(picked):
            raise ValueError("Укажите группу старосты")
        staff = (user.role or "") in {
            "teacher", "curator", "admin", "uch_otdel", "director", "founder",
            "starosta", "zam_starosta",
        } or is_global_admin(user)
        if own_group and own_group != picked and not staff:
            raise PermissionError("Можно писать только старосте своей группы")
        if staff:
            sid = user_stream_id(user)
            if sid is not None and stream_id_of(picked) != sid and not is_global_admin(user):
                raise PermissionError("Группа из другого потока")
        group = picked
    elif ch == "starosta" and not own_group:
        raise ValueError("Выберите группу старосты")
    if ch == "starosta" and not group_exists(group or ""):
        raise ValueError("Выберите группу старосты")
    if not group:
        raise ValueError("Не удалось определить вашу группу")
    if not await feature_enabled(db, "tickets", group):
        raise PermissionError("Почта выключена для вашей группы")

    body = (message or "").strip()
    if not body:
        raise ValueError("Пустое сообщение")

    subject_text, preset_cat = mail_subj.resolve_subject(ch, subject_id, subject or None)
    cat = category if category in GROUP_CATEGORIES else "other"
    if ch == "tech":
        cat = "technical"
    elif ch == "starosta":
        cat = preset_cat if preset_cat in GROUP_CATEGORIES else (cat if cat in GROUP_CATEGORIES else "other")

    files_json = json.dumps(files or [], ensure_ascii=False) if files else "[]"
    if files:
        parse_files(files_json)

    recipient_ids: list[int] = []
    raw_ids = [int(x) for x in (teacher_ids or []) if x]

    if ch == "teacher":
        if not raw_ids:
            raise ValueError("Выберите хотя бы одного преподавателя")
        sid = user_stream_id(user)
        candidates = (await db.execute(select(User).where(User.id.in_(raw_ids)))).scalars().all()
        teachers = []
        for t in candidates:
            troles = await roles_of(db, t)
            if (t.role or "") != "teacher" and "teacher" not in troles:
                continue
            if sid is not None and stream_id_of(t.group_name) != sid and not is_global_admin(user):
                raise PermissionError("Преподаватель из другого потока")
            teachers.append(t)
        if not teachers:
            raise ValueError("Некорректный список преподавателей")
        recipient_ids = [t.id for t in teachers]
    elif ch == "student":
        sender_roles = await roles_of(db, user)
        sender_roles.add(user.role or "")
        if not (sender_roles & _STAFF_TO_STUDENT) and not is_global_admin(user):
            raise PermissionError("Писать студентам могут администрация и преподаватели")
        if not raw_ids:
            raise ValueError("Выберите хотя бы одного студента")
        sid = user_stream_id(user)
        candidates = (await db.execute(select(User).where(User.id.in_(raw_ids)))).scalars().all()
        students = []
        for s in candidates:
            sroles = await roles_of(db, s)
            sroles.add(s.role or "")
            if not (sroles & {"student", "vip", "starosta", "zam_starosta"}):
                continue
            if sid is not None and stream_id_of(s.group_name) != sid and not is_global_admin(user):
                raise PermissionError("Студент из другого потока")
            students.append(s)
        if not students:
            raise ValueError("Некорректный список студентов")
        recipient_ids = [s.id for s in students]
    elif ch == "admin":
        if len(set(raw_ids)) != 1:
            raise ValueError("Выберите одного сотрудника администрации")
        target = (await db.execute(select(User).where(User.id == raw_ids[0]))).scalar_one_or_none()
        if not target:
            raise ValueError("Некорректный адресат")
        admin_codes = await codes_with_mail_inbox(db, "admin")
        admin_codes |= {"uch_otdel", "admin"}
        troles = await roles_of(db, target)
        if (target.role or "") not in admin_codes and not (troles & admin_codes):
            raise ValueError("Адресат не из администрации")
        recipient_ids = [target.id]

    t = None
    for _ in range(5):
        next_number = await _next_ticket_number(db)
        t = Ticket(
            number=next_number,
            student_id=user.id,
            group_name=group,
            channel=ch,
            category=cat,
            teacher_ids=_dump_ids(recipient_ids) if recipient_ids else None,
            subject=subject_text.strip()[:150],
            files=files_json,
            status="open",
        )
        t.replies.append(
            TicketReply(
                author_id=user.id,
                author_name=_short(user.full_name),
                author_role=user.role or "student",
                text=body[:4000],
                files=files_json,
            )
        )
        db.add(t)
        try:
            await db.commit()
            break
        except IntegrityError:
            await db.rollback()
            t = None
    if t is None:
        raise RuntimeError("Не удалось отправить письмо")

    notice = f"✉️ Новое письмо №{t.number} от {_short(user.full_name)} ({group})\n\n{t.subject}"
    recipients: list[User] = []
    if ch == "tech":
        notice = f"✉️ Новое письмо в техподдержку №{t.number} ({group})\n\n{t.subject}"
        tech_users: list[User] = []
        if OWNER_IDS:
            tech_users.extend(
                (await db.execute(select(User).where(User.tg_id.in_(OWNER_IDS)))).scalars().all()
            )
        tech_role_ids = list(
            (await db.execute(select(UserRole.user_id).where(UserRole.role == ROLE_TECH_SUPPORT))).scalars().all()
        )
        if tech_role_ids:
            tech_users.extend(
                (await db.execute(select(User).where(User.id.in_(tech_role_ids)))).scalars().all()
            )
        tech_users.extend(
            (await db.execute(select(User).where(User.role == ROLE_TECH_SUPPORT))).scalars().all()
        )
        recipients = tech_users
    elif ch == "starosta":
        staff = (
            await db.execute(
                select(User).where(User.role.in_(("starosta", "zam_starosta")), User.group_name == group)
            )
        ).scalars().all()
        recipients = [s for s in staff if s.id != user.id]
    else:
        recipients = (
            await db.execute(select(User).where(User.id.in_(recipient_ids)))
        ).scalars().all()

    files_for_notify = files_json if files else None
    seen: set[int] = set()
    for r in recipients:
        if r.id in seen or r.id == user.id:
            continue
        seen.add(r.id)
        try:
            await notify_user(
                r,
                notice,
                files_json=files_for_notify,
                buttons=mail_notice_buttons(t.id),
            )
        except Exception as e:  # noqa: BLE001
            logger.info("mail notify failed: %r", e)

    return {"id": t.id, "number": t.number, "channel": ch, "group": group, "subject": t.subject}


def mail_notice_buttons(ticket_id: int) -> list[list]:
    from app.services.notify import NotifyButton

    return [[
        NotifyButton(text="📂 Открыть", callback=f"mail:t:{ticket_id}"),
        NotifyButton(text="↩️ Ответить", callback=f"mail:r:{ticket_id}"),
    ]]


async def reply_mail(
    db: AsyncSession,
    *,
    user: User,
    ticket_id: int,
    text: str,
    files: list[dict] | None = None,
) -> dict[str, Any]:
    """Ответ в существующее письмо. Raises ValueError/PermissionError."""
    from datetime import datetime

    from sqlalchemy.orm import selectinload

    from app.api.tickets import _can_view, _effective_channel, _is_staff, _parse_recipient_ids, _user_has_tech_inbox
    from app.core.identity import is_owner
    from app.core.roles import ROLE_TECH_SUPPORT

    body = (text or "").strip()
    if not body:
        raise ValueError("Пустое сообщение")
    t = (
        await db.execute(
            select(Ticket)
            .where(Ticket.id == ticket_id)
            .options(selectinload(Ticket.replies), selectinload(Ticket.student))
        )
    ).scalar_one_or_none()
    if not t:
        raise ValueError("Письмо не найдено")
    if not await _can_view(db, user, t):
        raise PermissionError("Нет доступа к этому письму")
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
    if t.status == "closed":
        raise ValueError("Письмо закрыто. Создайте новое.")
    if t.student_id != user.id and not can_staff_reply:
        raise PermissionError("Нельзя ответить на это письмо")

    staff_reply = t.student_id != user.id
    author_role = user.role or "student"
    author_name = _short(user.full_name)
    if ch == "tech" and staff_reply:
        author_role = ROLE_TECH_SUPPORT
        if is_owner(user):
            author_name = "Техподдержка"

    files_json = json.dumps(files or [], ensure_ascii=False) if files else "[]"
    if files:
        parse_files(files_json)
    db.add(
        TicketReply(
            ticket_id=t.id,
            author_id=user.id,
            author_name=author_name,
            author_role=author_role,
            text=body[:4000],
            files=files_json,
        )
    )
    t.status = "answered" if staff_reply else "open"
    t.updated_at = datetime.utcnow()
    await db.commit()

    notice_targets: list[User] = []
    if staff_reply and t.student:
        notice_targets.append(t.student)
    elif not staff_reply:
        if ch == "starosta":
            staff = (
                await db.execute(
                    select(User).where(
                        User.role.in_(("starosta", "zam_starosta")),
                        User.group_name == t.group_name,
                    )
                )
            ).scalars().all()
            notice_targets.extend(staff)
        elif t.teacher_ids:
            ids = _parse_recipient_ids(t.teacher_ids)
            if ids:
                notice_targets.extend(
                    (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
                )
    seen: set[int] = {user.id}
    for r in notice_targets:
        if r.id in seen:
            continue
        seen.add(r.id)
        try:
            await notify_user(
                r,
                f"💬 Ответ на письмо №{t.number or t.id} «{t.subject}»:\n\n{body[:1500]}",
                files_json=files_json if files else None,
                buttons=mail_notice_buttons(t.id),
            )
        except Exception as e:  # noqa: BLE001
            logger.info("mail reply notify failed: %r", e)
    return {"id": t.id, "number": t.number or t.id, "status": t.status}
