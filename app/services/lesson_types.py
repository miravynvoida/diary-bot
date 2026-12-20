"""Единые типы занятий журнала: «пр.» из расписания и «Практика» вручную — одно и то же."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Grade, Lesson

JOURNAL_PRACTICE = "Практика"
JOURNAL_LECTURE = "Лекция"
JOURNAL_LAB = "Лабораторная"

_JOURNAL_ALIASES = {
    "пр": JOURNAL_PRACTICE,
    "пр.": JOURNAL_PRACTICE,
    "практика": JOURNAL_PRACTICE,
    "практ": JOURNAL_PRACTICE,
    "практическое": JOURNAL_PRACTICE,
    "семинар": JOURNAL_PRACTICE,
    "сем": JOURNAL_PRACTICE,
    "сем.": JOURNAL_PRACTICE,
    "practice": JOURNAL_PRACTICE,
    "лек": JOURNAL_LECTURE,
    "лек.": JOURNAL_LECTURE,
    "лекция": JOURNAL_LECTURE,
    "lecture": JOURNAL_LECTURE,
    "лаб": JOURNAL_LAB,
    "лаб.": JOURNAL_LAB,
    "лабораторная": JOURNAL_LAB,
    "лабораторная работа": JOURNAL_LAB,
    "lab": JOURNAL_LAB,
}


def normalize_journal_lesson_type(raw: str | None, default: str = JOURNAL_PRACTICE) -> str:
    """Канон журнала: Практика / Лекция / Лабораторная. Прочие типы (Контрольная, Тетрадь) не трогаем."""
    text = " ".join((raw or "").replace("\xa0", " ").split())
    if not text:
        return default
    key = text.casefold().replace("ё", "е")
    mapped = _JOURNAL_ALIASES.get(key) or _JOURNAL_ALIASES.get(key.rstrip("."))
    if mapped:
        return mapped
    return text


def same_journal_lesson_type(a: str | None, b: str | None) -> bool:
    return normalize_journal_lesson_type(a) == normalize_journal_lesson_type(b)


async def find_journal_lesson(
    db: AsyncSession,
    *,
    subject_id: int,
    date_str: str,
    lesson_type: str | None,
    group_names: list[str] | tuple[str, ...] | set[str],
    pair_no: int | None = None,
) -> Lesson | None:
    """Найти колонку журнала с учётом синонимов типа («пр.» == «Практика»)."""
    want = normalize_journal_lesson_type(lesson_type)
    stmt = select(Lesson).where(
        Lesson.subject_id == subject_id,
        Lesson.date_str == date_str,
        Lesson.group_name.in_(list(group_names)),
    )
    if pair_no is not None:
        stmt = stmt.where(Lesson.pair_no == pair_no)
    rows = (await db.execute(stmt.order_by(Lesson.id))).scalars().all()
    for row in rows:
        if same_journal_lesson_type(row.lesson_type, want):
            return row
    return None


async def canonicalize_journal_lesson_types(db: AsyncSession) -> dict[str, int]:
    """Переименовать старые «пр.»/«лек.»/«лаб.» и склеить дубли колонок одной даты."""
    lessons = (await db.execute(select(Lesson).order_by(Lesson.id))).scalars().all()
    renamed = 0
    for lesson in lessons:
        canon = normalize_journal_lesson_type(lesson.lesson_type)
        old = (lesson.lesson_type or "").strip()
        if old != canon:
            if (lesson.topic or "").strip() == f"{old} {lesson.date_str}":
                lesson.topic = f"{canon} {lesson.date_str}"
            lesson.lesson_type = canon
            renamed += 1

    groups: dict[tuple, list[Lesson]] = {}
    for lesson in lessons:
        key = (
            lesson.subject_id,
            lesson.group_name,
            lesson.date_str,
            normalize_journal_lesson_type(lesson.lesson_type),
            lesson.pair_no,
        )
        groups.setdefault(key, []).append(lesson)

    merged = 0
    for rows in groups.values():
        if len(rows) < 2:
            continue
        keeper = rows[0]
        keeper_grades = {
            g.student_id: g
            for g in (await db.execute(select(Grade).where(Grade.lesson_id == keeper.id))).scalars().all()
        }
        for extra in rows[1:]:
            extra_grades = (await db.execute(select(Grade).where(Grade.lesson_id == extra.id))).scalars().all()
            for grade in extra_grades:
                hit = keeper_grades.get(grade.student_id)
                if hit is None:
                    grade.lesson_id = keeper.id
                    keeper_grades[grade.student_id] = grade
                else:
                    await db.delete(grade)
            await db.delete(extra)
            merged += 1

    if renamed or merged:
        await db.commit()
    return {"renamed": renamed, "merged": merged}
