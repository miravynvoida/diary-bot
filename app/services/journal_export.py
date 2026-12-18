"""Сборка .xlsx журнала оценок (студент × даты) + средний балл + лист посещаемости."""
from __future__ import annotations

import io
import re
from collections import Counter
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.scholarship import grade_digits


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w\-а-яА-ЯёЁ ]+", "", name or "", flags=re.UNICODE).strip()
    cleaned = re.sub(r"\s+", "_", cleaned) or "subject"
    return cleaned[:60]


def _grade_cell(value: str | None, modifier: str | None = None) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    m = (modifier or "").strip()
    if m in ("+", "-") and not v.endswith(m):
        return f"{v}{m}"
    return v


def _normalize_header_date(raw: str) -> str:
    """К шапке журнала: DD.MM.YY. Короткие «08.09» дополняем текущим учебным годом грубо."""
    s = (raw or "").strip()
    if not s:
        return "?"
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})$", s)
    if m:
        d, mo, y_raw = int(m.group(1)), int(m.group(2)), m.group(3)
        y = int(y_raw) if len(y_raw) == 4 else 2000 + int(y_raw)
        return f"{d:02d}.{mo:02d}.{y % 100:02d}"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{d:02d}.{mo:02d}.{y % 100:02d}"
    m = re.match(r"^(\d{1,2})\.(\d{1,2})$", s)
    if m:
        from datetime import datetime
        d, mo = int(m.group(1)), int(m.group(2))
        now = datetime.now()
        # до июля — ещё прошлый календарный год учебного года (сент→июнь)
        if mo >= 8:
            y = now.year - 1 if now.month < 8 else now.year
        else:
            y = now.year + 1 if now.month >= 8 else now.year
        return f"{d:02d}.{mo:02d}.{y % 100:02d}"
    return s


def _header_for_lesson(lesson: dict[str, Any]) -> str:
    date = _normalize_header_date(lesson.get("date") or lesson.get("date_str") or "")
    ltype = (lesson.get("type") or lesson.get("lesson_type") or "").strip()
    if date and ltype:
        return f"{date} ({ltype})"
    return date or ltype or "?"


def _student_avg(values: list[str]) -> float | None:
    """Среднее по цифрам 2–5 (как в стипендии / GPA). «Н», «Зач» не входят."""
    digits: list[int] = []
    for v in values:
        digits.extend(grade_digits(v))
    if not digits:
        return None
    return sum(digits) / len(digits)


def _style_header_row(ws, col_count: int) -> None:
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for col in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32


def _attendance_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    """Счётчики статусов опроса по одному студенту."""
    c: Counter[str] = Counter()
    for rec in records:
        st = (rec.get("status") or "").strip()
        if st:
            c[st] += 1
    full = c.get("full", 0)
    late = c.get("late", 0)
    partial = c.get("partial", 0)
    none = c.get("none", 0)
    sick = c.get("sick", 0)
    return {
        "full": full,
        "late": late,
        "partial": partial,
        "none": none,
        "sick": sick,
        "absent_total": none + sick,
        "excused": sick,
        "unexcused": none,
        "days": full + late + partial + none + sick,
    }


def build_journal_xlsx(
    *,
    subject_name: str,
    group_name: str,
    lessons: list[dict[str, Any]],
    students: list[dict[str, Any]],
    matrix: dict[str, dict[str, Any]],
    attendance: list[dict[str, Any]] | None = None,
) -> tuple[bytes, str]:
    """
    lessons: [{id, date|date_str, type|lesson_type}]
    students: [{id, name|full_name}]
    matrix: {"{student_id}_{lesson_id}": {value, modifier?}}
    attendance: [{student_id, status, date?}] — ответы опроса группы (все даты)
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    title = (subject_name or "Журнал")[:31] or "Журнал"
    ws.title = title

    headers = ["№", "ФИО обучающегося"] + [_header_for_lesson(l) for l in lessons] + ["Средний", "Н"]
    ws.append(headers)
    _style_header_row(ws, len(headers))
    ws.freeze_panes = "C2"

    avg_col = len(headers) - 1
    n_col = len(headers)
    group_digits: list[int] = []

    for i, student in enumerate(students, start=1):
        sid = int(student["id"])
        name = student.get("name") or student.get("full_name") or ""
        row: list[Any] = [i, name]
        values: list[str] = []
        n_count = 0
        for lesson in lessons:
            lid = int(lesson["id"])
            g = matrix.get(f"{sid}_{lid}") or {}
            cell = _grade_cell(g.get("value"), g.get("modifier"))
            row.append(cell)
            raw = (g.get("value") or "").strip()
            if raw:
                values.append(raw)
                for part in raw.split("/"):
                    if part.strip() == "Н":
                        n_count += 1
        avg = _student_avg(values)
        for d in grade_digits("".join(values)):
            group_digits.append(d)
        row.append(round(avg, 2) if avg is not None else "—")
        row.append(n_count if n_count else "")
        ws.append(row)

    ws.column_dimensions["A"].width = 4
    ws.column_dimensions["B"].width = 28
    for col in range(3, avg_col):
        ws.column_dimensions[get_column_letter(col)].width = 12
    ws.column_dimensions[get_column_letter(avg_col)].width = 10
    ws.column_dimensions[get_column_letter(n_col)].width = 5

    for row in ws.iter_rows(min_row=2, min_col=3, max_col=len(headers), max_row=ws.max_row):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # --- Сводка ---
    meta = wb.create_sheet("Сводка", 1)
    meta.append(["Группа", group_name])
    meta.append(["Предмет", subject_name])
    meta.append(["Студентов", len(students)])
    meta.append(["Занятий", len(lessons)])
    group_avg = (sum(group_digits) / len(group_digits)) if group_digits else None
    meta.append(["Средний балл группы", round(group_avg, 2) if group_avg is not None else "—"])
    meta.append([])
    meta.append(["Как считается средний", "Только оценки 2–5; «Н», «Зач» и пустые клетки не входят. В «5/4» учитываются обе."])
    meta.column_dimensions["A"].width = 22
    meta.column_dimensions["B"].width = 72

    # --- Посещаемость (отдельный лист) ---
    att_sheet = wb.create_sheet("Посещаемость", 2)
    att_headers = [
        "№",
        "ФИО",
        "Дней отмечено",
        "Был на всех",
        "Опоздал",
        "Частично",
        "Прогул (не будет)",
        "Уважительно (болезнь)",
        "Всего отсутствий",
        "Из них уважит.",
        "Из них неуважит.",
    ]
    att_sheet.append(att_headers)
    _style_header_row(att_sheet, len(att_headers))
    att_sheet.freeze_panes = "C2"

    by_student: dict[int, list[dict[str, Any]]] = {int(s["id"]): [] for s in students}
    for rec in attendance or []:
        try:
            sid = int(rec.get("student_id"))
        except (TypeError, ValueError):
            continue
        if sid in by_student:
            by_student[sid].append(rec)

    totals = Counter()
    for i, student in enumerate(students, start=1):
        sid = int(student["id"])
        name = student.get("name") or student.get("full_name") or ""
        counts = _attendance_counts(by_student.get(sid, []))
        for k, v in counts.items():
            totals[k] += v
        att_sheet.append([
            i,
            name,
            counts["days"] or "",
            counts["full"] or "",
            counts["late"] or "",
            counts["partial"] or "",
            counts["none"] or "",
            counts["sick"] or "",
            counts["absent_total"] or "",
            counts["excused"] or "",
            counts["unexcused"] or "",
        ])

    # Итоговая строка
    if students:
        att_sheet.append([
            "",
            "ИТОГО",
            totals["days"] or "",
            totals["full"] or "",
            totals["late"] or "",
            totals["partial"] or "",
            totals["none"] or "",
            totals["sick"] or "",
            totals["absent_total"] or "",
            totals["excused"] or "",
            totals["unexcused"] or "",
        ])
        for cell in att_sheet[att_sheet.max_row]:
            cell.font = Font(bold=True)

    att_sheet.column_dimensions["A"].width = 4
    att_sheet.column_dimensions["B"].width = 28
    for col in range(3, len(att_headers) + 1):
        att_sheet.column_dimensions[get_column_letter(col)].width = 14
    for row in att_sheet.iter_rows(min_row=2, min_col=3, max_col=len(att_headers), max_row=att_sheet.max_row):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="center")

    note = wb.create_sheet("Пояснения", 3)
    note.append(["Лист «Посещаемость» — ответы утреннего опроса (не оценки «Н» в журнале)."])
    note.append(["Был на всех", "status = full"])
    note.append(["Опоздал", "status = late"])
    note.append(["Частично", "status = partial (часть пар)"])
    note.append(["Прогул (не будет)", "status = none — отсутствие без пометки «заболел»"])
    note.append(["Уважительно (болезнь)", "status = sick"])
    note.append(["Всего отсутствий", "none + sick"])
    note.append(["Колонка «Н» на листе оценок", "Число клеток «Н» по этому предмету в журнале"])
    note.column_dimensions["A"].width = 28
    note.column_dimensions["B"].width = 56

    buf = io.BytesIO()
    wb.save(buf)
    payload = buf.getvalue()
    fname = f"journal_{_safe_filename(group_name)}_{_safe_filename(subject_name)}.xlsx"
    return payload, fname
