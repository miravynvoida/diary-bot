import json
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, verify_group_access, resolve_scope
from app.core.config import MSK
from app.core.features import feature_enabled
from app.core.groups import is_shared_tag
from app.models.models import User, Attendance, ScheduleItem
from app.services.schedule_utils import get_day_lessons, pair_times, now as su_now
from app.services.attendance_utils import (
    STATUSES, POPULAR_REASONS, AttendanceError, save_attendance, loads_pairs, covers_day,
)

router = APIRouter(prefix="/api/attendance", tags=["Attendance"])

class AttendanceSubmit(BaseModel):
    status: str  # "full" | "late" | "partial" | "none" (| "sick" — старый ответ)
    pairs: list[int] = []         # пары для late (на какие опоздаю) и partial (какие пропущу)
    missing_pairs: list[int] = [] # старое имя поля для partial — принимается для совместимости
    reason: str | None = None     # необязательная причина (для none): «Заболел», «К врачу», «Мероприятие» или своя
    until_date: str | None = None # YYYY-MM-DD включительно (только none/sick); необязательно
    group: str | None = None      # для staff с group_name=тег потока — в какой группе отмечаться

VALID_STATUSES = set(STATUSES)


def _poll_group(user: User, group: str | None) -> str:
    """Группа для личного опроса: своя учебная, либо ?group= у staff с group_name=тег потока/`all`."""
    if group or is_shared_tag(user.group_name):
        return resolve_scope(user, group)
    return user.group_name


async def _require_enabled(db: AsyncSession, user: User, group: str) -> None:
    if not await feature_enabled(db, "attendance", group):
        raise HTTPException(status_code=403, detail="Опрос посещаемости выключен для вашей группы")

@router.get("/today")
async def get_my_attendance_today(
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    poll_group = _poll_group(user, group)
    await _require_enabled(db, user, poll_group)
    today_iso = su_now().strftime("%Y-%m-%d")
    weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    today_code = weekday_ru[su_now().weekday()]

    # Единый источник «какие пары сегодня» (schedule_utils): учитывает неделю и точечные date_iso
    pairs = await get_day_lessons(db, today_iso, poll_group)

    lessons = []
    for p in pairs:
        st, en = pair_times(p.pair_number, p.start_time, p.end_time)
        lessons.append({
            "pair_no": p.pair_number,
            "subject": p.subject_name,
            "start": st,
            "end": en,
            "room": p.room,
            "status": p.status,
        })

    # Прогресс опроса по группе (только счётчики, без имён)
    group_total = (await db.execute(
        select(func.count(User.id)).where(User.group_name == poll_group)
    )).scalar_one()
    group_answered = (await db.execute(
        select(func.count(Attendance.id)).where(
            Attendance.group_name == poll_group, Attendance.date == today_iso
        )
    )).scalar_one()

    # Точный день или период отсутствия, покрывающий сегодня
    rows = (await db.execute(
        select(Attendance).where(Attendance.student_id == user.id)
    )).scalars().all()
    rec = next((r for r in rows if covers_day(r, today_iso)), None)
    if not rec:
        return {
            "submitted": False,
            "date": today_iso,
            "weekday": today_code,
            "lessons": lessons,
            "group_total": group_total,
            "group_answered": group_answered,
            "reasons": POPULAR_REASONS,
        }

    return {
        "submitted": True,
        "date": today_iso,
        "weekday": today_code,
        "status": rec.status,
        "missing_pairs": loads_pairs(rec.missing_pairs),
        "late_pairs": loads_pairs(rec.late_pairs),
        "reason": rec.reason,
        "until_date": getattr(rec, "until_date", None),
        "reasons": POPULAR_REASONS,
        "responded_at": rec.responded_at,
        "lessons": lessons,
        "group_total": group_total,
        "group_answered": group_answered,
    }

@router.post("/submit")
async def submit_attendance(
    payload: AttendanceSubmit,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    poll_group = _poll_group(user, payload.group)
    await _require_enabled(db, user, poll_group)
    today_iso = su_now().strftime("%Y-%m-%d")

    if payload.status not in VALID_STATUSES:
        raise HTTPException(status_code=422, detail="status: full|late|partial|none")

    todays = [p.pair_number for p in await get_day_lessons(db, today_iso, poll_group)]
    pairs = payload.pairs or payload.missing_pairs
    try:
        rec = await save_attendance(
            db, user, today_iso, payload.status, pairs, payload.reason,
            valid_pairs=todays or None, group_name=poll_group,
            until_date=payload.until_date,
        )
    except AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {
        "status": "ok", "attendance_status": rec.status,
        "missing_pairs": loads_pairs(rec.missing_pairs), "late_pairs": loads_pairs(rec.late_pairs),
        "reason": rec.reason, "until_date": getattr(rec, "until_date", None),
    }


@router.delete("/today")
async def reset_my_attendance(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Сбросить сегодняшний ответ, чтобы ответить заново."""
    today_iso = su_now().strftime("%Y-%m-%d")
    rec = (await db.execute(
        select(Attendance).where(Attendance.student_id == user.id, Attendance.date == today_iso)
    )).scalar_one_or_none()
    if rec:
        await db.delete(rec)
        await db.commit()
    return {"status": "reset"}

@router.get("/summary")
async def get_attendance_summary(
    group: str | None = Query(default=None),
    date_str: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)

    target_date = date_str or su_now().strftime("%Y-%m-%d")

    # Студенты только этой группы
    students = (await db.execute(
        select(User).where(User.group_name == target_group).order_by(User.full_name)
    )).scalars().all()

    # Периоды отсутствия: любая запись группы, покрывающая target_date
    all_recs = (await db.execute(
        select(Attendance).where(Attendance.group_name == target_group)
    )).scalars().all()
    att_map: dict[int, Attendance] = {}
    for a in all_recs:
        if covers_day(a, target_date):
            # точный день приоритетнее «хвоста» периода
            prev = att_map.get(a.student_id)
            if prev is None or a.date == target_date or (prev.date != target_date and a.date > prev.date):
                att_map[a.student_id] = a

    full_students, late_students, partial_students, sick_students, absent_students, not_responded = [], [], [], [], [], []

    for s in students:
        rec = att_map.get(s.id)
        if not rec:
            not_responded.append({"id": s.id, "name": s.full_name})
            continue
        row = {"id": s.id, "name": s.full_name, "time": rec.responded_at, "reason": rec.reason}
        if rec.status == "full":
            full_students.append(row)
        elif rec.status == "late":
            late_students.append({**row, "late": loads_pairs(rec.late_pairs)})
        elif rec.status == "partial":
            partial_students.append({**row, "missing": loads_pairs(rec.missing_pairs)})
        elif rec.status == "sick":
            sick_students.append(row)
        elif rec.status == "none":
            absent_students.append(row)

    return {
        "date": target_date,
        "group_name": target_group,
        "total": len(students),
        "present_count": len(full_students) + len(late_students) + len(partial_students),
        "late_count": len(late_students),
        "absent_count": len(absent_students),
        "sick_count": len(sick_students),
        "not_responded_count": len(not_responded),
        "full": full_students,
        "late": late_students,
        "partial": partial_students,
        "sick": sick_students,
        "absent": absent_students,
        "not_responded": not_responded
    }
