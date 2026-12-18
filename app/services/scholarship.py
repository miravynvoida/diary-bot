"""Уровни стипендии: бот сам считает по оценкам студента.

  0 — без стипендии (есть «2» или «3», либо ещё нет ни одной оценки)
  1 — оценки только «хорошо» (4), без двоек и троек
  2 — «хорошо» и «отлично» (4 и 5)
  3 — только «отлично» (5)

В расчёт идут все числовые оценки журнала студента; «Н», «Зач», «·» и т. п. не оценки. В клетке «5/4» учитываются обе.
"""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Grade, Lesson, Subject, User

LEVEL_LABELS = {
    0: "Без стипендии",
    1: "1 уровень — «хорошо»",
    2: "2 уровень — «хорошо» и «отлично»",
    3: "3 уровень — только «отлично»",
}
_DIGIT = re.compile(r"[2-5]")


def grade_digits(value: str | None) -> list[int]:
    return [int(x) for x in _DIGIT.findall(value or "")]


def evaluate(entries: list[tuple[str, str, str]]) -> dict:
    """entries — (значение оценки, дисциплина, дата занятия). Возвращает уровень, разбор и подсказку."""
    counts: Counter[int] = Counter()
    low: list[dict] = []
    fours: list[dict] = []
    for value, subject, date_str in entries:
        for d in grade_digits(value):
            counts[d] += 1
            item = {"subject": subject, "date": date_str, "value": str(d)}
            if d <= 3:
                low.append(item)
            elif d == 4:
                fours.append(item)
    total = sum(counts.values())
    has_low = counts[2] + counts[3] > 0

    if total == 0:
        level, hint = 0, "Пока нет оценок — уровень появится после первых отметок."
    elif has_low:
        level = 0
        hint = f"Есть оценки «2»/«3» ({counts[2] + counts[3]} шт.) — их нужно исправить, чтобы получить стипендию."
    elif counts[4] == 0:
        level, hint = 3, "Максимальный уровень — держим только «5»."
    elif counts[5] == 0:
        level, hint = 1, "Чтобы подняться на 2 уровень, нужны «5» вместе с «4» (без «3» и «2»)."
    else:
        level = 2
        hint = f"Чтобы получить 3 уровень, исправь «4» на «5» ({counts[4]} шт.)."

    return {
        "level": level,
        "label": LEVEL_LABELS[level],
        "total": total,
        "counts": {"5": counts[5], "4": counts[4], "3": counts[3], "2": counts[2]},
        "blockers": low[:6],        # что мешает получить стипендию
        "fours": fours[:6],         # что мешает получить 3 уровень
        "hint": hint,
    }


async def grades_by_student(db: AsyncSession, student_ids: list[int]) -> dict[int, list[tuple[str, str, str]]]:
    if not student_ids:
        return {}
    rows = (await db.execute(
        select(Grade.student_id, Grade.value, Subject.name, Lesson.date_str)
        .join(Lesson, Grade.lesson_id == Lesson.id)
        .join(Subject, Lesson.subject_id == Subject.id)
        .where(Grade.student_id.in_(student_ids))
    )).all()
    out: dict[int, list[tuple[str, str, str]]] = {sid: [] for sid in student_ids}
    for sid, value, subject, date_str in rows:
        out[sid].append((value or "", subject, date_str))
    return out


async def scholarship_for_user(db: AsyncSession, user: User) -> dict:
    return evaluate((await grades_by_student(db, [user.id])).get(user.id, []))


async def scholarship_for_group(db: AsyncSession, group: str) -> list[dict]:
    students = (await db.execute(
        select(User).where(User.group_name == group, User.role != "teacher").order_by(User.full_name)
    )).scalars().all()
    grades = await grades_by_student(db, [s.id for s in students])
    return [{"id": s.id, "full_name": s.full_name, **evaluate(grades.get(s.id, []))} for s in students]
