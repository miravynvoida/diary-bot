import re
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.security import (
    require_roles, verify_group_access, resolve_scope, require_subject_in_scope, is_group_starosta,
)
from app.core.groups import scope_names, group_exists, is_global_admin
from app.core.config import ADMIN_IDS
from app.core.seed_data import normalize_fio
from app.models.models import User, Lesson, Grade, GradeAuditLog, Subject
from app.services.schedule_utils import now as su_now
from app.services.lesson_types import (
    canonicalize_journal_date,
    find_journal_lesson,
    normalize_journal_lesson_type,
)
router = APIRouter(prefix="/api", tags=["Journal"])

_MAX_JSON_GRADES = 3000

def lesson_date_sort_key(lesson: Lesson):
    m = re.search(r"(\d{1,2})\.(\d{1,2})", lesson.date_str)
    if not m:
        return (99, 99, lesson.id)
    return ((int(m.group(2)) - 9) % 12, int(m.group(1)), lesson.id)

class BulkGradeItem(BaseModel):
    student_id: int
    lesson_id: int
    value: str
    modifier: str | None = None  # "" | "+" | "-"
    comment: str | None = None

class BulkGradeRequest(BaseModel):
    group_name: str | None = None
    grades: list[BulkGradeItem]

class UrgentGradeUpdate(BaseModel):
    student_id: int
    lesson_id: int
    new_value: str
    comment: str
    modifier: str | None = None  # "" | "+" | "-"


def _norm_modifier(raw: str | None) -> str:
    m = (raw or "").strip()
    return m if m in ("+", "-") else ""


# --- CRUD уроков (раньше фронт звал несуществующие POST/PUT/DELETE /api/lessons) ----

class LessonIn(BaseModel):
    subject_id: int
    date_str: str
    lesson_type: str = "Практика"
    topic: str = ""
    group_name: str | None = None
    pair_no: int = 1
    start_time: str = "08:30"
    end_time: str = "10:00"
    room: str = ""


def _deny_starosta_journal_write(user: User) -> None:
    if is_group_starosta(user):
        raise HTTPException(
            status_code=403,
            detail="Староста видит журнал без оценок и не может менять занятия",
        )


@router.post("/lessons")
async def create_lesson(
    payload: LessonIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    _deny_starosta_journal_write(user)
    target_group = resolve_scope(user, payload.group_name, write=True)
    await require_subject_in_scope(db, payload.subject_id, target_group)
    if not await _teacher_owns_subject(db, user, payload.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    lesson_type = normalize_journal_lesson_type(payload.lesson_type)
    # Защита от двойного клика: та же дата + тип + предмет + группа → вернуть существующую
    existing = await find_journal_lesson(
        db,
        subject_id=payload.subject_id,
        date_str=payload.date_str,
        lesson_type=lesson_type,
        group_names=[target_group],
        pair_no=payload.pair_no,
    )
    if existing:
        return {"status": "exists", "id": existing.id}

    lesson = Lesson(
        subject_id=payload.subject_id,
        group_name=target_group,
        date_str=payload.date_str,
        pair_no=payload.pair_no,
        lesson_type=lesson_type,
        topic=payload.topic,
        start_time=payload.start_time,
        end_time=payload.end_time,
        room=payload.room,
    )
    db.add(lesson)
    await db.commit()
    return {"status": "created", "id": lesson.id}


@router.put("/lessons/{lesson_id}")
async def update_lesson(
    lesson_id: int,
    payload: LessonIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    _deny_starosta_journal_write(user)
    lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson_id))).scalar_one_or_none()
    if not lesson:
        raise HTTPException(status_code=404, detail="Урок не найден")
    if not verify_group_access(user, lesson.group_name):
        raise HTTPException(status_code=403, detail="Нет прав")
    if not await _teacher_owns_subject(db, user, lesson.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")
    if payload.subject_id != lesson.subject_id and not await _teacher_owns_subject(db, user, payload.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    new_group = lesson.group_name
    if payload.group_name and payload.group_name != lesson.group_name:
        if user.role == "teacher":
            raise HTTPException(status_code=403, detail="Преподаватель не меняет группу занятия")
        new_group = resolve_scope(user, payload.group_name, write=True)
    await require_subject_in_scope(db, payload.subject_id, new_group)

    lesson.subject_id = payload.subject_id
    lesson.date_str = payload.date_str
    lesson.lesson_type = normalize_journal_lesson_type(payload.lesson_type)
    lesson.topic = payload.topic
    # Остальные поля меняем только если клиент их явно прислал (иначе затёрли бы дефолтами)
    sent = payload.model_fields_set
    if "pair_no" in sent:
        lesson.pair_no = payload.pair_no
    if "start_time" in sent:
        lesson.start_time = payload.start_time
    if "end_time" in sent:
        lesson.end_time = payload.end_time
    if "room" in sent:
        lesson.room = payload.room
    lesson.group_name = new_group
    await db.commit()
    return {"status": "updated", "id": lesson.id}


class LessonTopicItem(BaseModel):
    lesson_id: int | None = None
    subject_id: int
    group_name: str
    date_str: str
    pair_no: int = 1
    lesson_type: str = "Практика"
    topic: str = ""
    start_time: str = "08:30"
    end_time: str = "10:00"
    room: str = ""


class LessonTopicsBulk(BaseModel):
    items: list[LessonTopicItem]


@router.post("/lessons/topics/bulk")
async def plan_lesson_topics(
    payload: LessonTopicsBulk,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Планирование тем на несколько ближайших занятий (создаёт урок, если его ещё нет)."""
    _deny_starosta_journal_write(user)
    updated: list[int] = []
    for item in payload.items[:40]:
        topic = (item.topic or "").strip()[:200]
        if not topic:
            continue
        if not await _teacher_owns_subject(db, user, item.subject_id):
            continue
        target_group = resolve_scope(user, item.group_name, write=True)
        await require_subject_in_scope(db, item.subject_id, target_group)

        lesson = None
        if item.lesson_id:
            lesson = (await db.execute(select(Lesson).where(Lesson.id == item.lesson_id))).scalar_one_or_none()
        if lesson is None:
            lesson = (
                await db.execute(
                    select(Lesson).where(
                        Lesson.subject_id == item.subject_id,
                        Lesson.group_name == target_group,
                        Lesson.date_str == item.date_str,
                        Lesson.pair_no == item.pair_no,
                    )
                )
            ).scalar_one_or_none()
        if lesson:
            lesson.topic = topic
            if item.lesson_type:
                lesson.lesson_type = normalize_journal_lesson_type(item.lesson_type)
            updated.append(lesson.id)
        else:
            lesson = Lesson(
                subject_id=item.subject_id,
                group_name=target_group,
                date_str=item.date_str,
                pair_no=item.pair_no,
                lesson_type=normalize_journal_lesson_type(item.lesson_type),
                topic=topic,
                start_time=item.start_time,
                end_time=item.end_time,
                room=item.room,
            )
            db.add(lesson)
            await db.flush()
            updated.append(lesson.id)
    await db.commit()
    return {"status": "ok", "ids": updated}


@router.delete("/lessons/{lesson_id}")
async def delete_lesson(
    lesson_id: int,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    _deny_starosta_journal_write(user)
    lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson_id))).scalar_one_or_none()
    if not lesson:
        raise HTTPException(status_code=404, detail="Урок не найден")
    if not verify_group_access(user, lesson.group_name):
        raise HTTPException(status_code=403, detail="Нет прав")
    if not await _teacher_owns_subject(db, user, lesson.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    await db.delete(lesson)  # Grade cascade удалит оценки
    await db.commit()
    return {"status": "deleted", "id": lesson_id}


@router.post("/lessons/{lesson_id}/clear-grades")
async def clear_lesson_grades(
    lesson_id: int,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Снять все оценки колонки, саму пару в журнале оставить."""
    _deny_starosta_journal_write(user)
    lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson_id))).scalar_one_or_none()
    if not lesson:
        raise HTTPException(status_code=404, detail="Урок не найден")
    if not verify_group_access(user, lesson.group_name):
        raise HTTPException(status_code=403, detail="Нет прав")
    if not await _teacher_owns_subject(db, user, lesson.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    grades = (await db.execute(select(Grade).where(Grade.lesson_id == lesson_id))).scalars().all()
    subject = (await db.execute(select(Subject).where(Subject.id == lesson.subject_id))).scalar_one_or_none()
    subj_name = subject.name if subject else "Предмет"
    now_msk = su_now().strftime("%d.%m.%Y %H:%M")
    cleared = 0
    student_ids = [g.student_id for g in grades]
    students = {}
    if student_ids:
        for s in (await db.execute(select(User).where(User.id.in_(student_ids)))).scalars().all():
            students[s.id] = s
    for grade in grades:
        student = students.get(grade.student_id)
        db.add(GradeAuditLog(
            group_name=lesson.group_name,
            student_name=student.full_name if student else str(grade.student_id),
            subject_name=subj_name,
            lesson_date=lesson.date_str,
            old_value=grade.value,
            new_value="Удалено",
            changed_by_name=user.full_name,
            comment="Очищен столбик оценок",
            created_at_msk=now_msk,
        ))
        await db.delete(grade)
        cleared += 1
    await db.commit()
    return {"status": "ok", "id": lesson_id, "cleared": cleared}


async def _ensure_journal_columns(db: AsyncSession, subject: Subject, target_group: str) -> int:
    """Создать недостающие колонки журнала по расписанию группы."""
    from app.services.schedule_utils import journal_subject_dates

    dates = await journal_subject_dates(db, target_group, subject.name)
    scope = scope_names(target_group)
    created = 0
    dirty = False
    existing = (await db.execute(
        select(Lesson).where(
            Lesson.subject_id == subject.id,
            Lesson.group_name.in_(scope),
        )
    )).scalars().all()
    for lesson in existing:
        canon = canonicalize_journal_date(lesson.date_str)
        if canon and canon != lesson.date_str:
            clash = await find_journal_lesson(
                db, subject_id=subject.id, date_str=canon,
                lesson_type=lesson.lesson_type, group_names=scope,
            )
            if clash is None or clash.id == lesson.id:
                lesson.date_str = canon
                dirty = True
    for item in dates:
        date_str = item["date_str"]
        lt = normalize_journal_lesson_type(item.get("lesson_type"))
        exists = await find_journal_lesson(
            db, subject_id=subject.id, date_str=date_str, lesson_type=lt, group_names=scope,
        )
        if exists:
            continue
        db.add(Lesson(
            subject_id=subject.id,
            group_name=target_group,
            date_str=date_str,
            lesson_type=lt,
            topic=f"{lt} {date_str}",
        ))
        created += 1
        dirty = True
    if dirty:
        await db.commit()
    return created


@router.get("/journal/{subject_id}")
async def get_journal(
    subject_id: int,
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)
    await require_subject_in_scope(db, subject_id, target_group)
    if not await _can_view_journal(db, user, target_group, subject_id):
        raise HTTPException(
            status_code=403,
            detail="В этой группе доступен только журнал по вашим дисциплинам",
        )

    subject = await require_subject_in_scope(db, subject_id, target_group)
    if group_exists(target_group):
        await _ensure_journal_columns(db, subject, target_group)

    # Уроки выбранной группы (или общие для её потока)
    lessons = (await db.execute(
        select(Lesson)
        .where(
            Lesson.subject_id == subject_id,
            Lesson.group_name.in_(scope_names(target_group))
        )
    )).scalars().all()
    lessons.sort(key=lesson_date_sort_key)

    # Ведомость группы: студенты, VIP, старосты и админы потока (создатель тоже в журнале).
    # Преподаватель живёт на теге потока — в ведомость не попадает.
    students = (await db.execute(
        select(User)
        .where(
            User.group_name == target_group,
            User.role.in_(("student", "vip", "starosta", "zam_starosta", "admin", "uch_otdel")),
        )
        .order_by(User.full_name)
    )).scalars().all()

    lesson_ids = [l.id for l in lessons]
    matrix = {}
    # Староста видит сетку занятий, но не оценки
    hide_grades = is_group_starosta(user)
    if lesson_ids and students and not hide_grades:
        s_ids = [s.id for s in students]
        grades = (await db.execute(
            select(Grade)
            .where(Grade.lesson_id.in_(lesson_ids), Grade.student_id.in_(s_ids))
        )).scalars().all()
        matrix = {
            f"{g.student_id}_{g.lesson_id}": {
                "id": g.id,
                "value": g.value,
                "comment": g.comment,
                "modifier": getattr(g, "modifier", "") or "",
            }
            for g in grades
        }

    return {
        "group_name": target_group,
        "lessons": [{"id": l.id, "date": canonicalize_journal_date(l.date_str) or l.date_str, "type": normalize_journal_lesson_type(l.lesson_type), "topic": l.topic} for l in lessons],
        "students": [{"id": s.id, "name": s.full_name, "is_vip": s.is_vip} for s in students],
        "matrix": matrix,
        "grades_hidden": hide_grades,
    }

def _can_grade(actor: User, student: User) -> bool:
    """Оценку можно ставить строке журнала: студент / VIP / староста / админ группы.

    Преподаватель на общем теге потока — не в ведомости.
    Староста/зам группы оценки не ставят и не видят."""
    if is_group_starosta(actor):
        return False
    if student.role not in ("student", "vip", "starosta", "admin"):
        return False
    return verify_group_access(actor, student.group_name)


async def _teacher_owns_subject(db: AsyncSession, user: User, subject_id: int) -> bool:
    """Староста/админ — любые в scope. Преподаватель и куратор — только свои (teacher_user_id)."""
    from app.core.roles import has_any_role

    if await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta"]
    ):
        return True
    subj = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    return bool(subj and subj.teacher_user_id == user.id)


async def _can_view_journal(db: AsyncSession, user: User, target_group: str, subject_id: int) -> bool:
    """Чтение журнала:
    • админ / уч. отдел / директор / создатель / староста / зам — все дисциплины в scope;
    • куратор — все дисциплины ТОЛЬКО своей курируемой группы;
    • в остальных группах (и для обычного преподавателя) — только дисциплины, где teacher_user_id == user.id.
    """
    from app.core.groups import curator_group_names, is_curator_user
    from app.core.roles import has_any_role

    if await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta"]
    ):
        return True
    if is_curator_user(user) and target_group in curator_group_names(user):
        return True
    subj = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    return bool(subj and subj.teacher_user_id == user.id)


@router.post("/grades/bulk")
async def save_grades_bulk(
    payload: BulkGradeRequest,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_journal_write(user)
    now_msk = su_now().strftime("%d.%m.%y %H:%M:%S")

    for item in payload.grades:
        student = (await db.execute(select(User).where(User.id == item.student_id))).scalar_one_or_none()
        if not student:
            continue

        if not _can_grade(user, student):
            continue # чужая группа, преподаватель или не студент

        lesson = (await db.execute(select(Lesson).where(Lesson.id == item.lesson_id))).scalar_one_or_none()
        if not lesson:
            continue
        if lesson.group_name not in scope_names(student.group_name):
            continue # занятие другой группы/потока — оценку не ставим
        if not await _teacher_owns_subject(db, user, lesson.subject_id):
            continue

        subject = (await db.execute(select(Subject).where(Subject.id == lesson.subject_id))).scalar_one_or_none()
        subj_name = subject.name if subject else "Предмет"
        mod = _norm_modifier(item.modifier) if item.modifier is not None else None
        cmt = item.comment.strip()[:500] if item.comment is not None else None

        grade = (await db.execute(
            select(Grade).where(Grade.student_id == item.student_id, Grade.lesson_id == item.lesson_id)
        )).scalar_one_or_none()

        old_val = grade.value if grade else ""
        new_val = item.value.strip()

        if not new_val:
            if grade:
                await db.delete(grade)
                db.add(GradeAuditLog(
                    group_name=student.group_name,
                    student_name=student.full_name,
                    subject_name=subj_name,
                    lesson_date=lesson.date_str,
                    old_value=old_val,
                    new_value="Удалено",
                    changed_by_name=user.full_name,
                    comment="Очищено в ведомости",
                    created_at_msk=now_msk
                ))
        else:
            if grade:
                if grade.value != new_val or (mod is not None and (getattr(grade, "modifier", "") or "") != mod):
                    db.add(GradeAuditLog(
                        group_name=student.group_name,
                        student_name=student.full_name,
                        subject_name=subj_name,
                        lesson_date=lesson.date_str,
                        old_value=old_val,
                        new_value=new_val + (mod or ""),
                        changed_by_name=user.full_name,
                        comment="Пакетное обновление",
                        created_at_msk=now_msk
                    ))
                    grade.value = new_val
                    grade.is_notified = False
                if mod is not None:
                    grade.modifier = mod
                if cmt is not None:
                    grade.comment = cmt
            else:
                session_grade = Grade(
                    student_id=item.student_id, lesson_id=item.lesson_id, value=new_val,
                    is_notified=False, modifier=mod or "", comment=cmt or "",
                )
                db.add(session_grade)
                db.add(GradeAuditLog(
                    group_name=student.group_name,
                    student_name=student.full_name,
                    subject_name=subj_name,
                    lesson_date=lesson.date_str,
                    old_value="Пусто",
                    new_value=new_val + (mod or ""),
                    changed_by_name=user.full_name,
                    comment="Выставлена впервые",
                    created_at_msk=now_msk
                ))

    await db.commit()
    from app.services.grade_notify import flush_pending_grade_notifications

    student_ids = [item.student_id for item in payload.grades]
    await flush_pending_grade_notifications(student_ids=student_ids)
    return {"status": "bulk_saved"}

@router.post("/grade/urgent")
async def urgent_update_grade(
    data: UrgentGradeUpdate,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_journal_write(user)
    student = (await db.execute(select(User).where(User.id == data.student_id))).scalar_one_or_none()
    if not student:
        raise HTTPException(status_code=404, detail="Студент не найден")

    if not _can_grade(user, student):
        raise HTTPException(status_code=403, detail="Запрещено изменять оценки этого пользователя")

    lesson = (await db.execute(select(Lesson).where(Lesson.id == data.lesson_id))).scalar_one_or_none()
    if not lesson or lesson.group_name not in scope_names(student.group_name):
        raise HTTPException(status_code=404, detail="Занятие не найдено")
    if not await _teacher_owns_subject(db, user, lesson.subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    subject = (await db.execute(select(Subject).where(Subject.id == lesson.subject_id))).scalar_one_or_none()
    subj_name = subject.name if subject else "Предмет"
    mod = _norm_modifier(data.modifier)

    grade = (await db.execute(
        select(Grade).where(Grade.student_id == data.student_id, Grade.lesson_id == data.lesson_id)
    )).scalar_one_or_none()

    now_msk = su_now().strftime("%d.%m.%y %H:%M:%S")
    old_val = grade.value if grade else "Пусто"

    if grade:
        grade.value = data.new_value
        grade.comment = data.comment
        grade.modifier = mod
        grade.is_notified = False
    else:
        grade = Grade(
            student_id=data.student_id,
            lesson_id=data.lesson_id,
            value=data.new_value,
            comment=data.comment,
            modifier=mod,
            is_notified=False
        )
        db.add(grade)

    db.add(GradeAuditLog(
        group_name=student.group_name,
        student_name=student.full_name,
        subject_name=subj_name,
        lesson_date=lesson.date_str,
        old_value=old_val,
        new_value=data.new_value,
        changed_by_name=user.full_name,
        comment=f"Экстренно: {data.comment}",
        created_at_msk=now_msk
    ))
    await db.commit()
    from app.services.grade_notify import flush_pending_grade_notifications

    await flush_pending_grade_notifications(student_ids=[data.student_id])
    return {"status": "ok", "new_value": data.new_value}


# --- Импорт оценок из JSON (админка) -------------------------------------------

class GradesJsonImport(BaseModel):
    """Гибкий импорт. group/subject можно задать здесь или внутри JSON; active_group с фронта — запасной."""
    group: str | None = None
    group_name: str | None = None
    subject_id: int | None = None
    subject: str | None = None  # имя дисциплины
    lesson_type: str = "Практика"
    dry_run: bool = False
    # Один из вариантов содержимого (остальные поля тоже принимаются «плоско»):
    grades: list[dict] | None = None
    students_grades: list[dict] | None = None
    matrix: dict | None = None
    data: dict | list | None = None  # целиком вложенный документ
    # Строки с печатного листа / CSV: «12@08.09=5» или «id;date;value» / «fio;date;value»
    text: str | None = None


_CELL_CODE_RE = re.compile(
    r"^\s*(\d+)\s*[@.]\s*(\d{1,2})[./\-](\d{1,2})\s*[=:]\s*(.+?)\s*$"
)
_LINE_SEP_RE = re.compile(r"[;\t,|]+")


def _expand_text_grade_lines(text: str) -> list[tuple[int | None, str | None, str, str]]:
    """Разбор печатного листа / CSV-строк → (student_id, fio, date, value)."""
    rows: list[tuple[int | None, str | None, str, str]] = []
    # CSV с шапкой student_id,full_name,08.09,15.09,...
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return rows
    header_parts = _LINE_SEP_RE.split(lines[0])
    date_cols: list[tuple[int, str]] = []
    if len(header_parts) >= 3 and header_parts[0].lower().replace(" ", "") in (
        "student_id", "id", "sid",
    ):
        for i, h in enumerate(header_parts[2:], start=2):
            h = h.strip()
            if re.match(r"^\d{1,2}[./\-]\d{1,2}", h):
                date_cols.append((i, h))
        if date_cols:
            for ln in lines[1:]:
                parts = _LINE_SEP_RE.split(ln)
                if len(parts) < 3:
                    continue
                sid = parts[0].strip()
                fio = parts[1].strip() if len(parts) > 1 else None
                sid_i = int(sid) if sid.isdigit() else None
                for idx, draw in date_cols:
                    if idx >= len(parts):
                        continue
                    val = parts[idx].strip()
                    if val:
                        rows.append((sid_i, fio or None, draw, val))
            return rows

    for ln in lines:
        m = _CELL_CODE_RE.match(ln)
        if m:
            day, month, val = m.group(2), m.group(3), m.group(4).strip()
            rows.append((int(m.group(1)), None, f"{day}.{month}", val))
            continue
        parts = [p.strip() for p in _LINE_SEP_RE.split(ln) if p.strip()]
        if len(parts) == 1:
            # «12 08.09 5» через пробелы
            sp = ln.split()
            if len(sp) >= 3 and sp[0].isdigit():
                parts = [sp[0], sp[1], " ".join(sp[2:])]
            elif len(sp) >= 3:
                parts = [" ".join(sp[:-2]), sp[-2], sp[-1]]
        if len(parts) >= 3:
            a, draw, val = parts[0], parts[1], parts[2]
            if a.isdigit():
                rows.append((int(a), None, draw, val))
            else:
                rows.append((None, a, draw, val))
    return rows


def _pick(d: dict, *keys: str):
    for k in keys:
        if k in d and d[k] is not None and d[k] != "":
            return d[k]
    return None


def _expand_json_grade_rows(doc: dict | list) -> list[tuple[int | None, str | None, str, str]]:
    """→ список (student_id|None, fio|None, date_raw, value_raw)."""
    rows: list[tuple[int | None, str | None, str, str]] = []

    def add(sid, fio, date_raw, val_raw):
        if date_raw is None or val_raw is None:
            return
        sid_i = int(sid) if sid is not None and str(sid).strip().isdigit() else None
        fio_s = str(fio).strip() if fio else None
        rows.append((sid_i, fio_s, str(date_raw), str(val_raw)))

    def from_item(it: dict):
        sid = _pick(it, "student_id", "id")
        fio = _pick(it, "student", "student_name", "name", "fio", "full_name")
        # плоская запись
        date_one = _pick(it, "date", "date_str", "lesson_date")
        val_one = _pick(it, "value", "grade", "mark")
        if date_one is not None and val_one is not None:
            add(sid, fio, date_one, val_one)
        # словарь оценок по датам
        gmap = it.get("grades")
        if isinstance(gmap, dict):
            for d, v in gmap.items():
                add(sid, fio, d, v)

    if isinstance(doc, list):
        for it in doc:
            if isinstance(it, dict):
                from_item(it)
        return rows

    if not isinstance(doc, dict):
        return rows

    # OCR-стиль
    sg = doc.get("students_grades")
    if isinstance(sg, list):
        for it in sg:
            if isinstance(it, dict):
                from_item(it)

    gl = doc.get("grades")
    if isinstance(gl, list):
        for it in gl:
            if isinstance(it, dict):
                from_item(it)

    mx = doc.get("matrix")
    if isinstance(mx, dict):
        for fio, gmap in mx.items():
            if isinstance(gmap, dict):
                for d, v in gmap.items():
                    add(None, fio, d, v)
            elif gmap is not None:
                # {"ФИО": "5"} без даты — пропускаем (дата обязательна)
                pass

    return rows


def _resolve_student(
    sid: int | None,
    fio: str | None,
    by_id: dict[int, User],
    by_norm: dict[str, User],
    by_surname: dict[str, list[User]],
) -> User | None:
    if sid is not None and sid in by_id:
        return by_id[sid]
    if not fio:
        return None
    norm = normalize_fio(fio)
    if norm in by_norm:
        return by_norm[norm]
    # фамилия
    sur = norm.split()[0] if norm.split() else norm
    cands = by_surname.get(sur, [])
    if len(cands) == 1:
        return cands[0]
    # частичное вхождение ФИО
    hits = [u for n, u in by_norm.items() if sur and sur in n]
    if len(hits) == 1:
        return hits[0]
    return None


async def _apply_json_grades(
    db: AsyncSession,
    user: User,
    target_group: str,
    subject: Subject,
    lesson_type: str,
    rows: list[tuple[int | None, str | None, str, str]],
    *,
    dry_run: bool,
) -> dict:
    students = (await db.execute(
        select(User).where(
            User.group_name == target_group,
            User.role.in_(("student", "vip", "starosta", "zam_starosta", "admin", "uch_otdel")),
        )
    )).scalars().all()
    by_id = {s.id: s for s in students}
    by_norm = {normalize_fio(s.full_name): s for s in students if s.full_name}
    by_surname: dict[str, list[User]] = {}
    for s in students:
        sur = normalize_fio(s.full_name).split()[0] if s.full_name else ""
        if sur:
            by_surname.setdefault(sur, []).append(s)

    errors: list[str] = []
    warnings: list[str] = []
    items: list[tuple[User, str, str]] = []
    unmatched = 0

    from app.api.ocr_diff import normalize_date, normalize_grade

    for sid, fio, date_raw, val_raw in rows:
        st = _resolve_student(sid, fio, by_id, by_norm, by_surname)
        if not st:
            unmatched += 1
            label = fio or (f"id={sid}" if sid is not None else "?")
            warnings.append(f"Не найден студент: {label}")
            continue
        nd = normalize_date(date_raw)
        val = normalize_grade(val_raw)
        if not nd:
            errors.append(f"{st.full_name}: неверная дата «{date_raw}»")
        elif val is None:
            errors.append(f"{st.full_name} · {date_raw}: недопустимая оценка «{val_raw}»")
        elif val:
            items.append((st, nd, val))

    if errors:
        raise HTTPException(
            status_code=422,
            detail="Исправьте JSON: " + "; ".join(errors[:6])
            + (f" … и ещё {len(errors) - 6}" if len(errors) > 6 else ""),
        )
    if len(items) > _MAX_JSON_GRADES:
        raise HTTPException(status_code=413, detail="Слишком много оценок за один раз")

    preview = [
        {"student_id": st.id, "student_name": st.full_name, "date_str": nd, "value": val}
        for st, nd, val in items
    ]
    if dry_run:
        return {
            "status": "preview",
            "count": len(items),
            "unmatched": unmatched,
            "warnings": warnings[:40],
            "diffs": preview,
            "subject_id": subject.id,
            "subject_name": subject.name,
            "group_name": target_group,
        }

    now_msk = su_now().strftime("%d.%m.%y %H:%M:%S")
    scope = scope_names(target_group)
    lt = normalize_journal_lesson_type(lesson_type)
    lesson_map: dict[str, int] = {}
    for date_str in sorted({nd for _, nd, _ in items}):
        lesson = await find_journal_lesson(
            db,
            subject_id=subject.id,
            date_str=date_str,
            lesson_type=lt,
            group_names=scope,
        )
        if not lesson:
            lesson = Lesson(
                subject_id=subject.id, group_name=target_group, date_str=date_str,
                lesson_type=lt, topic=f"{lt} {date_str}",
            )
            db.add(lesson)
            await db.flush()
        lesson_map[date_str] = lesson.id

    saved = unchanged = 0
    for st, nd, val in items:
        lesson_id = lesson_map[nd]
        grade = (await db.execute(select(Grade).where(
            Grade.student_id == st.id, Grade.lesson_id == lesson_id
        ))).scalar_one_or_none()
        old_val = grade.value if grade else "—"
        if grade and grade.value == val:
            unchanged += 1
            continue
        if grade:
            grade.value = val
            grade.is_notified = False
        else:
            db.add(Grade(student_id=st.id, lesson_id=lesson_id, value=val, is_notified=False))
        db.add(GradeAuditLog(
            group_name=target_group,
            student_name=st.full_name,
            subject_name=subject.name,
            lesson_date=nd,
            old_value=old_val,
            new_value=val,
            changed_by_name=f"{user.full_name} (JSON)",
            comment="Импорт из JSON",
            created_at_msk=now_msk,
        ))
        saved += 1

    await db.commit()
    from app.services.grade_notify import flush_pending_grade_notifications

    await flush_pending_grade_notifications()
    return {
        "status": "ok",
        "saved_count": saved,
        "unchanged_count": unchanged,
        "unmatched": unmatched,
        "warnings": warnings[:40],
    }


@router.post("/grades/json")
async def import_grades_json(
    payload: GradesJsonImport,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Выставление оценок из JSON / текста печатного листа. dry_run=true — предпросмотр.

    Формы:
    - JSON grades / students_grades / matrix / data
    - text: строки «12@08.09=5» или CSV с шапкой student_id,full_name,08.09,…
    """
    _deny_starosta_journal_write(user)
    doc: dict | list
    if payload.data is not None:
        doc = payload.data
    else:
        doc = {
            k: v for k, v in {
                "grades": payload.grades,
                "students_grades": payload.students_grades,
                "matrix": payload.matrix,
            }.items() if v is not None
        }

    if isinstance(doc, dict) and doc:
        group_raw = payload.group or payload.group_name or _pick(doc, "group", "group_name")
        subject_id = payload.subject_id if payload.subject_id is not None else _pick(doc, "subject_id")
        subject_name = payload.subject or _pick(doc, "subject", "subject_name")
        lesson_type = payload.lesson_type or str(_pick(doc, "lesson_type") or "Практика")
        if subject_id is not None:
            try:
                subject_id = int(subject_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="subject_id должен быть числом")
    else:
        group_raw = payload.group or payload.group_name
        subject_id = payload.subject_id
        subject_name = payload.subject
        lesson_type = payload.lesson_type or "Практика"

    if not group_raw:
        raise HTTPException(status_code=400, detail="Укажите группу (group / group_name)")
    target_group = resolve_scope(user, str(group_raw), write=True)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")

    if subject_id is not None:
        subject = await require_subject_in_scope(db, int(subject_id), target_group)
    elif subject_name:
        scope = scope_names(target_group)
        subject = (await db.execute(
            select(Subject).where(Subject.name == str(subject_name).strip(), Subject.group_name.in_(scope))
        )).scalars().first()
        if not subject:
            raise HTTPException(status_code=404, detail=f"Предмет «{subject_name}» не найден в группе/потоке")
    else:
        raise HTTPException(status_code=400, detail="Укажите subject_id или subject (название)")

    rows = _expand_json_grade_rows(doc if doc else {})
    if payload.text:
        rows = rows + _expand_text_grade_lines(payload.text)
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="Нет оценок. JSON: {\"grades\":[…]} или текст: 12@08.09=5 / CSV student_id;fio;08.09;…",
        )

    return await _apply_json_grades(
        db, user, target_group, subject, lesson_type, rows, dry_run=payload.dry_run,
    )


class SyncScheduleIn(BaseModel):
    group: str | None = None
    days_back: int = 180


@router.post("/journal/{subject_id}/sync-from-schedule")
async def sync_journal_columns_from_schedule(
    subject_id: int,
    payload: SyncScheduleIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Создать колонки журнала (Lesson) по парам из расписания. Существующие не трогает."""
    from app.services.schedule_utils import journal_subject_dates

    target_group = resolve_scope(user, payload.group, write=True)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")
    subject = await require_subject_in_scope(db, subject_id, target_group)
    if not await _teacher_owns_subject(db, user, subject_id):
        raise HTTPException(status_code=403, detail="Не ваш предмет")

    scanned = await journal_subject_dates(db, target_group, subject.name)
    created = await _ensure_journal_columns(db, subject, target_group)
    return {
        "status": "ok",
        "created": created,
        "skipped": max(0, len(scanned) - created),
        "scanned": len(scanned),
        "group_name": target_group,
        "subject_id": subject.id,
    }


async def _build_journal_xlsx_payload(
    db: AsyncSession,
    user: User,
    subject_id: int,
    group: str | None,
) -> tuple[bytes, str, str, object, list, list]:
    """Общая сборка журнала: (payload, filename, target_group, subject, students, lessons)."""
    from app.services.journal_export import build_journal_xlsx

    target_group = resolve_scope(user, group)
    subject = await require_subject_in_scope(db, subject_id, target_group)
    if not await _can_view_journal(db, user, target_group, subject_id):
        raise HTTPException(
            status_code=403,
            detail="В этой группе доступен только журнал по вашим дисциплинам",
        )
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")

    lessons = (await db.execute(
        select(Lesson).where(
            Lesson.subject_id == subject_id,
            Lesson.group_name.in_(scope_names(target_group)),
        )
    )).scalars().all()
    lessons = sorted(lessons, key=lesson_date_sort_key)
    if not lessons:
        raise HTTPException(status_code=400, detail="Нет колонок занятий по этому предмету")

    students = (await db.execute(
        select(User)
        .where(
            User.group_name == target_group,
            User.role.in_(("student", "vip", "starosta", "zam_starosta", "admin", "uch_otdel")),
        )
        .order_by(User.full_name)
    )).scalars().all()
    if not students:
        raise HTTPException(status_code=400, detail="В группе нет студентов")

    lesson_ids = [l.id for l in lessons]
    s_ids = [s.id for s in students]
    grades = (await db.execute(
        select(Grade).where(Grade.lesson_id.in_(lesson_ids), Grade.student_id.in_(s_ids))
    )).scalars().all()
    matrix = {
        f"{g.student_id}_{g.lesson_id}": {
            "value": g.value,
            "modifier": getattr(g, "modifier", "") or "",
        }
        for g in grades
    }

    from app.models.models import Attendance
    att_rows = (await db.execute(
        select(Attendance).where(
            Attendance.group_name.in_(scope_names(target_group)),
            Attendance.student_id.in_(s_ids),
        )
    )).scalars().all()
    attendance = [
        {"student_id": a.student_id, "status": a.status, "date": a.date}
        for a in att_rows
    ]

    payload, filename = build_journal_xlsx(
        subject_name=subject.name,
        group_name=target_group,
        lessons=[
            {"id": l.id, "date": l.date_str, "type": normalize_journal_lesson_type(l.lesson_type)}
            for l in lessons
        ],
        students=[{"id": s.id, "name": s.full_name} for s in students],
        matrix=matrix,
        attendance=attendance,
    )
    return payload, filename, target_group, subject, students, lessons


@router.post("/journal/{subject_id}/export-xlsx")
async def export_journal_xlsx_to_bot(
    subject_id: int,
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Собрать .xlsx журнала по предмету (ФИО × даты) и отправить запросившему в Telegram."""
    from aiogram.types import BufferedInputFile
    from app.bot.loader import bot

    _deny_starosta_journal_write(user)
    if not user.tg_id:
        raise HTTPException(status_code=400, detail="Аккаунт не привязан к Telegram — откройте бота и /start")

    payload, filename, target_group, subject, students, lessons = await _build_journal_xlsx_payload(
        db, user, subject_id, group
    )

    caption = (
        f"🧾 Журнал · {target_group} · {subject.name}\n"
        f"Студентов: {len(students)}, занятий: {len(lessons)}\n"
        f"Листы: оценки (+ средний), посещаемость опроса"
    )
    try:
        await bot.send_document(
            chat_id=user.tg_id,
            document=BufferedInputFile(payload, filename=filename),
            caption=caption,
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Не удалось отправить файл в Telegram (нажмите /start в боте и повторите)",
        )

    return {
        "status": "sent",
        "filename": filename,
        "students": len(students),
        "lessons": len(lessons),
        "group_name": target_group,
        "subject_id": subject_id,
    }


@router.post("/journal/{subject_id}/export-xlsx/download")
async def export_journal_xlsx_download(
    subject_id: int,
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    """Скачать .xlsx журнала в браузер (без Telegram)."""
    from fastapi.responses import Response

    _deny_starosta_journal_write(user)
    payload, filename, target_group, subject, students, lessons = await _build_journal_xlsx_payload(
        db, user, subject_id, group
    )
    return Response(
        content=payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )