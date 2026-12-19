"""Уровни стипендии: бот считает по среднему баллу каждой дисциплины.

  0 — без стипендии (есть дисциплина со средним ниже 3.5, либо ещё нет оценок)
  1 — средние только «хорошо» (округление до 4), без троек и двоек
  2 — средние «хорошо» и «отлично» (4 и 5)
  3 — средние только «отлично» (5)

В средний балл дисциплины идут числовые оценки журнала; «Н», «Зач», «·» и т. п. не оценки.
В клетке «5/4» учитываются обе. Среднее 4.5 и выше считается «5», от 3.5 — «4».
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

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


def average_to_mark(avg: float) -> int:
    if avg >= 4.5:
        return 5
    if avg >= 3.5:
        return 4
    if avg >= 2.5:
        return 3
    return 2


def subject_averages(entries: list[tuple[str, str, str]]) -> list[tuple[str, float, int]]:
    """По каждой дисциплине: (название, средний балл, оценка 2–5)."""
    buckets: dict[str, list[int]] = defaultdict(list)
    for value, subject, _date_str in entries:
        digits = grade_digits(value)
        if digits:
            buckets[subject or "—"].extend(digits)
    out: list[tuple[str, float, int]] = []
    for subject, digits in buckets.items():
        avg = round(sum(digits) / len(digits), 2)
        out.append((subject, avg, average_to_mark(avg)))
    out.sort(key=lambda row: row[0].casefold())
    return out


def evaluate(entries: list[tuple[str, str, str]]) -> dict:
    """entries — (значение оценки, дисциплина, дата занятия). Уровень считается по средним дисциплин."""
    rows = subject_averages(entries)
    counts: Counter[int] = Counter()
    low: list[dict] = []
    fours: list[dict] = []
    for subject, avg, mark in rows:
        counts[mark] += 1
        item = {"subject": subject, "date": "", "value": f"{avg:.2f}"}
        if mark <= 3:
            low.append(item)
        elif mark == 4:
            fours.append(item)
    total = sum(counts.values())
    has_low = counts[2] + counts[3] > 0

    if total == 0:
        level, hint = 0, "Пока нет оценок — уровень появится после первых отметок."
    elif has_low:
        level = 0
        hint = (
            f"Есть дисциплины со средним ниже 3.5 ({counts[2] + counts[3]} шт.) — "
            "их нужно подтянуть, чтобы получить стипендию."
        )
    elif counts[4] == 0:
        level, hint = 3, "Максимальный уровень — по всем дисциплинам средний «5»."
    elif counts[5] == 0:
        level, hint = 1, "Чтобы подняться на 2 уровень, нужны дисциплины со средним «5» вместе с «4»."
    else:
        level = 2
        hint = f"Чтобы получить 3 уровень, подними средний до «5» по дисциплинам с «4» ({counts[4]} шт.)."

    return {
        "level": level,
        "label": LEVEL_LABELS[level],
        "total": total,
        "counts": {"5": counts[5], "4": counts[4], "3": counts[3], "2": counts[2]},
        "blockers": low[:6],
        "fours": fours[:6],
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
