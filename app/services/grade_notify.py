"""Доставка уведомлений об оценках: сразу (instant) или ожидание сводки 3ч."""
from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import Grade, Lesson, Subject, User
from app.services import schedule_utils as su
from app.services.notify import notify_user


def _grade_label(grade: Grade) -> str:
    return f"{grade.value or ''}{getattr(grade, 'modifier', '') or ''}"


def _instant_text(items: list[tuple[Grade, Subject, str]]) -> str:
    lines = [
        f"• <b>{su.esc(subj.name)}</b> ({su.esc(ltype)}): <b>{su.esc(_grade_label(g))}</b>"
        for g, subj, ltype in items
    ]
    title = "Новая отметка" if len(items) == 1 else "Новые отметки"
    return f"🔔 <b>{title}:</b>\n\n" + "\n".join(lines) + "\n\n📱 Подробности — в дневнике."


async def _maintenance_active() -> bool:
    from app.services.scheduler import is_maintenance_active

    return await is_maintenance_active()


async def flush_pending_grade_notifications(
    *,
    student_ids: Sequence[int] | None = None,
) -> int:
    """Отправить оценки тем, у кого режим instant. off — пометить без отправки.

    batch_3h не трогаем: их забирает сводка раз в 3 часа.
    Возвращает число студентов, которым ушло сообщение.
    """
    if await _maintenance_active():
        return 0

    sent = 0
    async with AsyncSessionLocal() as session:
        query = (
            select(Grade, User, Lesson, Subject)
            .join(User, Grade.student_id == User.id)
            .join(Lesson, Grade.lesson_id == Lesson.id)
            .join(Subject, Lesson.subject_id == Subject.id)
            .where(
                Grade.is_notified == False,  # noqa: E712
                User.notification_mode.in_(("instant", "off")),
            )
        )
        if student_ids:
            query = query.where(User.id.in_(list(student_ids)))
        records = (await session.execute(query)).all()
        if not records:
            return 0

        by_user: dict[int, tuple[User, list]] = {}
        silent: list[Grade] = []
        for grade, user, lesson, subject in records:
            if user.notification_mode == "off":
                silent.append(grade)
                continue
            if user.is_muted or user.is_blocked:
                continue
            _, items = by_user.setdefault(user.id, (user, []))
            items.append((grade, subject, lesson.lesson_type))

        for grade in silent:
            grade.is_notified = True

        for _uid, (user, items) in by_user.items():
            try:
                delivered = await notify_user(user, _instant_text(items))
            except Exception:
                delivered = []
            if delivered:
                sent += 1
                for g, _, _ in items:
                    g.is_notified = True

        await session.commit()
    return sent
