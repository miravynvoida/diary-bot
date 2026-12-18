"""Импорт оценок из Excel: матчит студентов ТОЛЬКО внутри указанной группы."""
import io

import openpyxl
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.groups import scope_names
from app.models.models import User, Lesson, Grade, Subject


def parse_crazy_grade(raw_val) -> str:
    """'22..55' -> '5/4'; латинские H/Y/O -> Н/У/О; числа -> строки."""
    if raw_val is None:
        return ""
    if isinstance(raw_val, (int, float)):
        val_int = int(raw_val)
        if 22 <= val_int <= 55:
            s = str(val_int)
            if all(d in "2345" for d in s) and len(s) == 2:
                return f"{s[0]}/{s[1]}"
        return str(val_int)
    return str(raw_val).strip().upper().replace("H", "Н").replace("Y", "У").replace("O", "О")


async def run_excel_import(content: bytes, subject_id: int, group_name: str) -> dict:
    """Пакетный импорт: даты из заголовков -> Lessons, студенты только из group_name."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content))
    except Exception as e:
        return {"ok": False, "message": f"Не удалось прочитать файл: {e}", "lessons": 0, "grades": 0, "unknown": 0}

    async with AsyncSessionLocal() as session:
        subject = await session.get(Subject, subject_id)
        if not subject:
            return {"ok": False, "message": "Предмет не найден", "lessons": 0, "grades": 0, "unknown": 0}
        if subject.group_name not in scope_names(group_name):
            return {"ok": False, "message": "Предмет относится к другой группе/потоку", "lessons": 0, "grades": 0, "unknown": 0}

        ws = wb.active
        lesson_cols: dict[int, int] = {}
        lessons_created = 0

        for col in range(2, ws.max_column + 1):
            raw = ws.cell(row=1, column=col).value
            if raw is None:
                continue
            date_str = str(raw).split()[0].strip()
            if not date_str:
                continue
            res = await session.execute(
                select(Lesson).where(
                    Lesson.subject_id == subject_id,
                    Lesson.group_name.in_(scope_names(group_name)),
                    Lesson.date_str == date_str,
                )
            )
            lesson = res.scalar_one_or_none()
            if not lesson:
                lesson = Lesson(
                    subject_id=subject_id, group_name=group_name, date_str=date_str,
                    lesson_type="Практика", topic=str(raw),
                )
                session.add(lesson)
                await session.flush()
                lessons_created += 1
            lesson_cols[col] = lesson.id

        # Студенты только целевой группы (починка: раньше матч был по всем группам)
        students = (await session.execute(
            select(User).where(User.group_name == group_name)
        )).scalars().all()
        surname_map = {}
        for s in students:
            surname = s.full_name.strip().split()[0].lower()
            surname_map.setdefault(surname, s.id)

        grades_imported = unknown = 0
        for row in range(2, ws.max_row + 1):
            name_cell = ws.cell(row=row, column=1).value
            if not name_cell:
                continue
            surname = str(name_cell).strip().lower().split()[0]
            student_id = surname_map.get(surname)
            if not student_id:
                unknown += 1
                continue

            for col, lesson_id in lesson_cols.items():
                grade_val = parse_crazy_grade(ws.cell(row=row, column=col).value)
                if not grade_val:
                    continue
                res_g = await session.execute(
                    select(Grade).where(Grade.student_id == student_id, Grade.lesson_id == lesson_id)
                )
                grade = res_g.scalar_one_or_none()
                if not grade:
                    session.add(Grade(student_id=student_id, lesson_id=lesson_id, value=grade_val, is_notified=True))
                else:
                    grade.value = grade_val
                    grade.is_notified = True
                grades_imported += 1

        await session.commit()

    return {
        "ok": True,
        "message": f"Импорт завершён ({subject.name}, группа {group_name})",
        "lessons": lessons_created,
        "grades": grades_imported,
        "unknown": unknown,
    }
