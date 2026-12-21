"""Аналитика надёжности опроса посещаемости и ручные санкции («Н») от создателей.

Инварианты:
- Автоматически оценки не ставятся — только apply_sanction по клику OWNER.
- Дни опроса = дни, когда у группы есть пары в расписании (как в jobs.att_ask).
- История ответов — таблица attendance (+ until_date); пропуски считаются сравнением.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PAIR_SLOTS
from app.core.groups import all_group_names, group_exists
from app.models.models import (
    Attendance,
    AttendanceSanctionLog,
    Grade,
    GradeAuditLog,
    Lesson,
    Subject,
    SystemSetting,
    User,
)
from app.services.attendance_utils import covers_day
from app.services import schedule_utils as su

SETTING_ENABLED = "att_sanction_enabled"
SETTING_HINT_MISSES = "att_sanction_hint_misses"
DEFAULT_HINT_MISSES = 3
SANCTION_TOPIC = "[САНКЦИЯ] Пропуск опроса"


def _parse_iso(s: str) -> date:
    return date.fromisoformat(s[:10])


def _iso_range(days: int, end: date | None = None) -> list[str]:
    end = end or su.now().date()
    start = end - timedelta(days=max(0, days - 1))
    out: list[str] = []
    cur = start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def lesson_matches_iso(date_str: str, day_iso: str) -> bool:
    raw = (date_str or "").strip()
    if not raw:
        return False
    if raw == day_iso:
        return True
    # DD.MM.YYYY
    if len(raw) == 10 and raw[2] == "." and raw[5] == ".":
        try:
            d = datetime.strptime(raw, "%d.%m.%Y").date()
            return d.isoformat() == day_iso
        except ValueError:
            return False
    # DD.MM — год из day_iso
    if len(raw) == 5 and raw[2] == ".":
        try:
            dd, mm = int(raw[:2]), int(raw[3:5])
            y = int(day_iso[:4])
            return date(y, mm, dd).isoformat() == day_iso
        except ValueError:
            return False
    return False


async def get_sanction_settings(db: AsyncSession) -> dict:
    rows = (
        await db.execute(
            select(SystemSetting).where(
                SystemSetting.key.in_((SETTING_ENABLED, SETTING_HINT_MISSES))
            )
        )
    ).scalars().all()
    by = {r.key: r.value for r in rows}
    hint = DEFAULT_HINT_MISSES
    try:
        hint = max(1, min(60, int(by.get(SETTING_HINT_MISSES) or DEFAULT_HINT_MISSES)))
    except ValueError:
        pass
    return {
        "enabled": (by.get(SETTING_ENABLED) or "0") == "1",
        "hint_misses": hint,
    }


async def set_sanction_settings(
    db: AsyncSession, *, enabled: bool | None = None, hint_misses: int | None = None
) -> dict:
    async def _put(key: str, value: str):
        row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
        if row:
            row.value = value
        else:
            db.add(SystemSetting(key=key, value=value))

    if enabled is not None:
        await _put(SETTING_ENABLED, "1" if enabled else "0")
    if hint_misses is not None:
        await _put(SETTING_HINT_MISSES, str(max(1, min(60, int(hint_misses)))))
    await db.commit()
    return await get_sanction_settings(db)


async def reliability_report(
    db: AsyncSession,
    *,
    group: str | None = None,
    days: int = 14,
) -> dict:
    """Кто отмечался / не отмечался в дни с парами за период."""
    days = max(1, min(90, days))
    day_list = _iso_range(days)
    groups = [group] if group and group_exists(group) else list(all_group_names())
    settings = await get_sanction_settings(db)
    hint = settings["hint_misses"]

    # студенты (не teacher/admin) по группам
    students = (
        await db.execute(
            select(User).where(
                User.group_name.in_(groups),
                User.role.in_(("student", "vip", "starosta")),
                User.is_blocked == False,  # noqa: E712
            ).order_by(User.group_name, User.full_name)
        )
    ).scalars().all()

    att_rows = (
        await db.execute(
            select(Attendance).where(
                Attendance.group_name.in_(groups),
                Attendance.date >= day_list[0],
            )
        )
    ).scalars().all()
    # также периоды, начавшиеся раньше, но покрывающие период
    older = (
        await db.execute(
            select(Attendance).where(
                Attendance.group_name.in_(groups),
                Attendance.date < day_list[0],
                Attendance.until_date.is_not(None),
                Attendance.until_date >= day_list[0],
            )
        )
    ).scalars().all()
    all_att = list(att_rows) + list(older)
    by_student: dict[int, list[Attendance]] = {}
    for a in all_att:
        by_student.setdefault(a.student_id, []).append(a)

    # дни опроса по группам
    poll_days: dict[str, list[str]] = {}
    for g in groups:
        pd: list[str] = []
        for d in day_list:
            lessons = await su.get_day_lessons(db, d, g)
            if lessons:
                pd.append(d)
        poll_days[g] = pd

    items = []
    for st in students:
        pd = poll_days.get(st.group_name) or []
        recs = by_student.get(st.id) or []
        submitted: list[dict] = []
        missed: list[str] = []
        for d in pd:
            hit = next((r for r in recs if covers_day(r, d)), None)
            if hit:
                submitted.append({
                    "date": d,
                    "status": hit.status,
                    "responded_at": hit.responded_at,
                    "reason": hit.reason,
                    "until_date": getattr(hit, "until_date", None),
                })
            else:
                missed.append(d)
        miss_n = len(missed)
        poll_n = len(pd)
        rate = round(100 * (poll_n - miss_n) / poll_n, 1) if poll_n else None
        items.append({
            "student_id": st.id,
            "full_name": st.full_name,
            "group_name": st.group_name,
            "role": st.role,
            "tg_linked": bool(st.tg_id),
            "notify_attendance": bool(getattr(st, "notify_attendance", False)),
            "poll_days": poll_n,
            "submitted_days": len(submitted),
            "missed_days": miss_n,
            "response_rate_pct": rate,
            "flagged": miss_n >= hint and poll_n > 0,
            "missed": missed,
            "submitted": submitted,
        })

    items.sort(key=lambda x: (-x["missed_days"], x["full_name"]))
    return {
        "period": {"days": days, "from": day_list[0], "to": day_list[-1]},
        "groups": groups,
        "settings": settings,
        "poll_days_by_group": poll_days,
        "students": items,
        "summary": {
            "students": len(items),
            "flagged": sum(1 for i in items if i["flagged"]),
            "never_responded": sum(1 for i in items if i["poll_days"] > 0 and i["submitted_days"] == 0),
            "perfect": sum(1 for i in items if i["poll_days"] > 0 and i["missed_days"] == 0),
        },
    }


async def _lessons_for_day(
    db: AsyncSession, *, subject_id: int, group_name: str, day_iso: str
) -> list[Lesson]:
    rows = (
        await db.execute(
            select(Lesson).where(
                Lesson.subject_id == subject_id,
                Lesson.group_name == group_name,
            )
        )
    ).scalars().all()
    return [l for l in rows if lesson_matches_iso(l.date_str, day_iso)]


async def apply_sanction(
    db: AsyncSession,
    *,
    owner: User,
    student_id: int,
    subject_id: int,
    dates: list[str],
    comment: str | None = None,
) -> dict:
    """Выставить «Н» студенту по выбранным датам (создаёт урок, если журнала на день нет)."""
    settings = await get_sanction_settings(db)
    if not settings["enabled"]:
        raise ValueError("Санкции выключены создателем (включите в настройках)")

    student = (await db.execute(select(User).where(User.id == student_id))).scalar_one_or_none()
    if not student or student.role == "teacher":
        raise ValueError("Студент не найден")
    subject = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    if not subject:
        raise ValueError("Предмет не найден")

    clean_dates = sorted({d.strip()[:10] for d in dates if d and len(d.strip()) >= 10})
    if not clean_dates:
        raise ValueError("Укажите хотя бы одну дату")

    now_msk = su.now().strftime("%d.%m.%y %H:%M:%S")
    cmt = (comment or "Санкция за пропуск опроса посещаемости").strip()[:255]
    lesson_ids: list[int] = []
    grades_set = 0

    for day_iso in clean_dates:
        lessons = await _lessons_for_day(db, subject_id=subject_id, group_name=student.group_name, day_iso=day_iso)
        if not lessons:
            # создаём одну пару-санкцию в журнале
            pair_no = 1
            st, en = PAIR_SLOTS.get(pair_no, ("08:30", "10:00"))
            lesson = Lesson(
                subject_id=subject_id,
                group_name=student.group_name,
                date_str=day_iso,
                pair_no=pair_no,
                lesson_type="Практика",
                topic=SANCTION_TOPIC,
                start_time=st,
                end_time=en,
                room="",
            )
            db.add(lesson)
            await db.flush()
            lessons = [lesson]

        for lesson in lessons:
            grade = (
                await db.execute(
                    select(Grade).where(Grade.student_id == student.id, Grade.lesson_id == lesson.id)
                )
            ).scalar_one_or_none()
            old = grade.value if grade else "Пусто"
            if grade:
                if grade.value == "Н":
                    lesson_ids.append(lesson.id)
                    continue
                grade.value = "Н"
                grade.comment = cmt
                grade.is_notified = False
            else:
                db.add(
                    Grade(
                        student_id=student.id,
                        lesson_id=lesson.id,
                        value="Н",
                        comment=cmt,
                        is_notified=False,
                    )
                )
            db.add(
                GradeAuditLog(
                    group_name=student.group_name,
                    student_name=student.full_name,
                    subject_name=subject.name,
                    lesson_date=lesson.date_str,
                    old_value=old,
                    new_value="Н",
                    changed_by_name=owner.full_name,
                    comment=cmt,
                    created_at_msk=now_msk,
                )
            )
            grades_set += 1
            lesson_ids.append(lesson.id)

    log = AttendanceSanctionLog(
        student_id=student.id,
        student_name=student.full_name,
        group_name=student.group_name,
        subject_id=subject.id,
        subject_name=subject.name,
        dates_json=json.dumps(clean_dates, ensure_ascii=False),
        lesson_ids_json=json.dumps(sorted(set(lesson_ids)), ensure_ascii=False),
        grade_value="Н",
        comment=cmt,
        applied_by=owner.id,
        applied_by_name=owner.full_name,
        created_at_msk=now_msk,
    )
    db.add(log)
    await db.commit()
    from app.services.grade_notify import flush_pending_grade_notifications

    await flush_pending_grade_notifications(student_ids=[student.id])
    await db.refresh(log)
    return {
        "status": "ok",
        "log_id": log.id,
        "grades_set": grades_set,
        "lesson_ids": sorted(set(lesson_ids)),
        "dates": clean_dates,
        "student_id": student.id,
        "subject_id": subject.id,
    }


async def sanction_log(db: AsyncSession, *, limit: int = 50, group: str | None = None) -> list[dict]:
    q = select(AttendanceSanctionLog).order_by(AttendanceSanctionLog.id.desc()).limit(min(max(limit, 1), 200))
    if group and group_exists(group):
        q = q.where(AttendanceSanctionLog.group_name == group)
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id": r.id,
            "student_id": r.student_id,
            "student_name": r.student_name,
            "group_name": r.group_name,
            "subject_id": r.subject_id,
            "subject_name": r.subject_name,
            "dates": json.loads(r.dates_json or "[]"),
            "lesson_ids": json.loads(r.lesson_ids_json or "[]"),
            "grade_value": r.grade_value,
            "comment": r.comment,
            "applied_by": r.applied_by,
            "applied_by_name": r.applied_by_name,
            "created_at_msk": r.created_at_msk,
        }
        for r in rows
    ]
