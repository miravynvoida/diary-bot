import re
from datetime import datetime
from fastapi import APIRouter, Depends, Query, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.group_settings import get_group_setting
from app.core.security import get_current_user, get_authenticated_user, verify_group_access, resolve_scope
from app.core.groups import (
    visible_groups, default_group_for, all_streams, stream_id_of, get_stream, scope_names, visible_stream_ids,
    is_global_admin, group_exists, is_shared_tag,
)
from app.core.maintenance import MAINT_TARGET_KEYS, parse_maint_targets  # noqa: F401  (реэкспорт для совместимости)
from app.core.config import MSK, ADMIN_IDS, BETA_TEST
from app.core.beta import is_tester as is_beta_tester
from app.core.identity import build_client_info, is_owner
from app.core.features import features_for, vip_access
from app.services.usage import record_visit
from app.services.lesson_types import normalize_journal_lesson_type
from app.models.models import User, Subject, Lesson, Grade, SystemSetting, SubjectRequirement, Prank
from app.api.expulsion import active_for_user, serialize_notice

router = APIRouter(tags=["Student"])

def lesson_date_sort_key(lesson: Lesson):
    m = re.search(r"(\d{1,2})\.(\d{1,2})", lesson.date_str)
    if not m:
        return (99, 99, lesson.id)
    day = int(m.group(1))
    month = int(m.group(2))
    academic_month = (month - 9) % 12
    return (academic_month, day, lesson.id)

async def get_sys_setting(session: AsyncSession, key: str, default: str = "false") -> str:
    from app.core.settings_cache import setting_value

    raw = await setting_value(session, key)
    return raw if raw is not None else default


def _beta_payload(request: Request, effective: User) -> dict:
    """tester/enabled — по НАСТОЯЩЕМУ пользователю (оверлей не пропадает при «войти как»);
    as_user — кого сейчас смотрим, если это не мы."""
    real = getattr(request.state, "real_user", None) or effective
    payload = {"enabled": BETA_TEST, "tester": is_beta_tester(real)}
    if real.id != effective.id:
        payload["as_user"] = {
            "id": effective.id,
            "name": effective.full_name,
            "role": effective.role,
            "group": effective.group_name,
        }
    return payload

@router.get("/api/me")
async def get_me(
    request: Request,
    group: str | None = Query(default=None),
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    # /api/me доступен и во время техработ — фронт берёт из него флаги и рисует экран техработ
    from app.core.maintenance import maint_until_passed

    from app.core.settings_cache import settings_map

    kv = await settings_map(db)
    m_active = (kv.get("maintenance") or "false") == "true"
    m_mode = kv.get("maint_mode") or "planned"
    m_until = kv.get("maint_until") or ""
    m_message = kv.get("maint_message") or ""
    m_targets_raw_value = kv.get("maint_targets")
    if m_active and maint_until_passed(m_until):
        m_active = False
    # Аттестация и видимость разделов — единые на все группы; settings_group нужен для features
    settings_group = resolve_scope(user, group) if group else default_group_for(user)
    att_mode = await get_group_setting(db, "attestation_mode", None, "none")
    hide_schedule = await get_group_setting(db, "hide_schedule") == "true"
    hide_news = await get_group_setting(db, "hide_news") == "true"
    hide_scholarship = await get_group_setting(db, "hide_scholarship") == "true"
    hide_platforms = await get_group_setting(db, "hide_platforms") == "true"
    hide_notes = await get_group_setting(db, "hide_notes") == "true"

    from app.core.groups import is_global_admin
    from app.core.roles import curator_groups_of, roles_of

    user_roles = getattr(user, "_roles_cache", None) or await roles_of(db, user)
    is_admin = is_global_admin(user)
    allowed_groups = visible_groups(user)
    allowed_streams = [
        {"id": st.id, "name": st.name, "shared_tag": st.shared_tag,
         "groups": [g for g in st.groups if g in allowed_groups]}
        for st in all_streams() if st.id in visible_stream_ids(user)
    ]
    own_stream = get_stream(stream_id_of(user.group_name))

    staff_perms = None
    if is_admin or (user.role or "") in ("starosta", "zam_starosta", "admin", "uch_otdel", "director", "founder"):
        from app.core.staff_perms import load_perms, role_bucket, PERM_KEYS, STAROSTA_HARD_DENY
        bucket = role_bucket(user)
        all_p = await load_perms(db)
        if bucket:
            staff_perms = dict(all_p.get(bucket) or {})
            if bucket == "starosta":
                for k in STAROSTA_HARD_DENY:
                    staff_perms[k] = False
        else:
            staff_perms = {k: True for k in PERM_KEYS}

    pending_prank = (
        await db.execute(
            select(Prank)
            .where(Prank.target_user_id == user.id, Prank.shown_at.is_(None))
            .order_by(Prank.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()

    expulsion_notice = await active_for_user(db, user.id)

    return {
        "id": user.id,
        "full_name": user.full_name,
        "role": user.role,
        "roles": sorted(user_roles),
        "curator_groups": getattr(user, "_curator_groups", None) or await curator_groups_of(db, user.id),
        "group_name": user.group_name,
        "allowed_groups": allowed_groups,
        "streams": allowed_streams,
        "stream_id": own_stream.id if own_stream else None,
        "shared_tag": own_stream.shared_tag if own_stream else None,
        "is_admin": is_admin,
        "is_owner": is_owner(user),
        "staff_perms": staff_perms,
        "beta": _beta_payload(request, user),
        "is_starosta": (user.role or "") in ("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta") or is_admin,
        "is_vip": await vip_access(db, user),
        "features": await features_for(db, settings_group),
        "tg_id": user.tg_id,
        "code": user.code,
        "login": getattr(user, "login", None) or "",
        "has_password": bool(getattr(user, "password_hash", None)),
        # Пароль нужен только веб-сессии «за себя»; бета / Telegram / MAX / «войти как» — нет
        "needs_password": (
            getattr(request.state, "platform", None) == "web"
            and (getattr(request.state, "real_user", None) or user).id == user.id
            and not bool(getattr(user, "password_hash", None))
        ),
        "visits_count": user.visits_count or 0,
        "is_teacher": (user.role or "") in ("teacher", "curator"),
        "is_blocked": bool(user.is_blocked),
        "ban_reason": user.ban_reason or "",
        "notification_mode": user.notification_mode,
        "settings": {
            "notify_next_pair": user.notify_next_pair,
            "next_pair_min": user.notify_next_pair_min,
            "notify_tomorrow": user.notify_tomorrow,
            "tomorrow_time": user.notify_tomorrow_time,
            "notify_hw_tomorrow": user.notify_hw_tomorrow,
            "hw_tomorrow_time": user.notify_hw_tomorrow_time,
            "notify_attendance": bool(getattr(user, "notify_attendance", False)),
            "quiet": user.quiet_mode,
            "theme": user.theme
        },
        "maintenance_mode": m_active,
        "maintenance_info": {
            "mode": m_mode,
            "until": m_until,
            "message": m_message,
            "targets": parse_maint_targets(m_targets_raw_value),
        },
        "attestation_mode": att_mode,
        "visibility": {
            "hide_schedule": hide_schedule,
            "hide_news": hide_news,
            "hide_scholarship": hide_scholarship,
            "hide_platforms": hide_platforms,
            "hide_notes": hide_notes,
        },
        "pending_prank": (
            {
                "id": pending_prank.id,
                "kind": pending_prank.kind,
                "duration_sec": pending_prank.duration_sec,
                "caption": pending_prank.caption or "",
            }
            if pending_prank
            else None
        ),
        "expulsion_notice": serialize_notice(expulsion_notice) if expulsion_notice else None,
    }

@router.post("/api/track-visit")
async def track_visit(
    request: Request,
    tg_platform: str | None = Query(default=None, max_length=20),
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    # Раньше принимал любой ?tg_id= без проверки — можно было накручивать чужие визиты.
    user.last_visit_at = datetime.utcnow()
    user.visits_count = (user.visits_count or 0) + 1
    await db.commit()
    # Статистика создателей: через что вошли (платформа определена при аутентификации) и с какого устройства
    platform = getattr(request.state, "platform", "telegram")
    client = build_client_info(platform, request.headers.get("user-agent"), tg_platform)
    await record_visit(db, user, client, kind="open")
    return {"status": "tracked"}


# --- Настройки уведомлений (Mini App «Кабинет» / тумблеры как в инфоботе) ---------

class NotificationSettingsIn(BaseModel):
    notification_mode: str | None = None       # instant | batch_3h | off
    notify_next_pair: bool | None = None
    next_pair_min: int | None = None           # 5..90
    notify_tomorrow: bool | None = None
    tomorrow_time: str | None = None           # HH:MM
    notify_hw_tomorrow: bool | None = None
    hw_tomorrow_time: str | None = None        # HH:MM
    notify_attendance: bool | None = None      # утренний опрос (opt-in)
    quiet: bool | None = None
    theme: str | None = None                   # dark | light | retro

VALID_MINUTES = {5, 10, 15, 30, 45, 60, 90}


def _parse_hm(value: str) -> str | None:
    """HH:MM или HH:MM:SS (type=time в браузере иногда отдаёт секунды)."""
    v = (value or "").strip().replace(".", ":")
    parts = v.split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts[:2]):
        return None
    h, m = int(parts[0]), int(parts[1])
    if 0 <= h <= 23 and 0 <= m <= 59:
        return f"{h:02d}:{m:02d}"
    return None


@router.post("/api/settings/notifications")
@router.post("/api/settings")
async def update_notification_settings(
    payload: NotificationSettingsIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fresh = await db.get(User, user.id)
    if not fresh:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    if payload.notification_mode is not None:
        if payload.notification_mode not in ("instant", "batch_3h", "off"):
            raise HTTPException(status_code=422, detail="notification_mode: instant|batch_3h|off")
        fresh.notification_mode = payload.notification_mode
    if payload.notify_next_pair is not None:
        fresh.notify_next_pair = bool(payload.notify_next_pair)
    if payload.next_pair_min is not None:
        if payload.next_pair_min not in VALID_MINUTES:
            raise HTTPException(status_code=422, detail=f"next_pair_min ∈ {sorted(VALID_MINUTES)}")
        fresh.notify_next_pair_min = payload.next_pair_min
        fresh.notify_next_pair = True
    if payload.notify_tomorrow is not None:
        fresh.notify_tomorrow = bool(payload.notify_tomorrow)
    if payload.tomorrow_time is not None:
        t = _parse_hm(payload.tomorrow_time)
        if not t:
            raise HTTPException(status_code=422, detail="tomorrow_time: HH:MM")
        fresh.notify_tomorrow_time = t
        fresh.notify_tomorrow = True
    if payload.notify_hw_tomorrow is not None:
        fresh.notify_hw_tomorrow = bool(payload.notify_hw_tomorrow)
    if payload.hw_tomorrow_time is not None:
        t = _parse_hm(payload.hw_tomorrow_time)
        if not t:
            raise HTTPException(status_code=422, detail="hw_tomorrow_time: HH:MM")
        fresh.notify_hw_tomorrow_time = t
        fresh.notify_hw_tomorrow = True
    if payload.notify_attendance is not None:
        fresh.notify_attendance = bool(payload.notify_attendance)
    if payload.quiet is not None:
        fresh.quiet_mode = bool(payload.quiet)
    if payload.theme is not None:
        if payload.theme not in ("dark", "light", "retro"):
            raise HTTPException(status_code=422, detail="theme: dark|light|retro")
        fresh.theme = payload.theme

    await db.commit()
    if payload.notification_mode in ("instant", "off"):
        from app.services.grade_notify import flush_pending_grade_notifications

        await flush_pending_grade_notifications(student_ids=[fresh.id])
    return {
        "status": "ok",
        "settings": {
            "notification_mode": fresh.notification_mode,
            "notify_next_pair": fresh.notify_next_pair,
            "next_pair_min": fresh.notify_next_pair_min,
            "notify_tomorrow": fresh.notify_tomorrow,
            "tomorrow_time": fresh.notify_tomorrow_time,
            "notify_hw_tomorrow": fresh.notify_hw_tomorrow,
            "hw_tomorrow_time": fresh.notify_hw_tomorrow_time,
            "notify_attendance": bool(getattr(fresh, "notify_attendance", False)),
            "quiet": fresh.quiet_mode,
            "theme": fresh.theme,
        },
    }

@router.get("/api/groups")
async def list_groups(user: User = Depends(get_authenticated_user)):
    """Группы и потоки, доступные вызывающему (чужие потоки не раскрываются)."""
    allowed = visible_groups(user)
    ids = visible_stream_ids(user)
    return {
        "groups": allowed,
        "streams": [
            {"id": st.id, "name": st.name, "shared_tag": st.shared_tag,
             "groups": [g for g in st.groups if g in allowed]}
            for st in all_streams() if st.id in ids
        ],
    }

@router.get("/api/subjects")
async def get_subjects(
    group: str | None = Query(default=None),
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db)
):
    from app.core.groups import curator_group_names, is_curator_user
    from app.core.roles import has_any_role

    stmt = select(Subject).order_by(Subject.id)
    resolved_group: str | None = None
    if group:
        resolved_group = resolve_scope(user, group)
        stmt = stmt.where(Subject.group_name.in_(scope_names(resolved_group)))
    elif not is_global_admin(user):
        # Без группы — всё, что видно пользователю: его группы и общий контент его потоков
        names: set[str] = set()
        for g in visible_groups(user):
            names.update(scope_names(g))
        stmt = stmt.where(Subject.group_name.in_(sorted(names)))
    subjects = (await db.execute(stmt)).scalars().all()
    if resolved_group and not is_shared_tag(resolved_group):
        from app.services.structure import prefer_group_subjects

        subjects = prefer_group_subjects(list(subjects), resolved_group)

    # Для преподавателя / куратора (не админ, не староста/зам, не студент):
    # в курируемой группе — все предметы, в остальных группах — только назначенные ему (teacher_user_id).
    is_privileged = is_global_admin(user) or await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta", "student", "vip"]
    )
    if not is_privileged:
        curated = set(curator_group_names(user)) if is_curator_user(user) else set()
        if resolved_group:
            if resolved_group not in curated:
                subjects = [s for s in subjects if s.teacher_user_id == user.id]
        else:
            curated_scopes: set[str] = set()
            for cg in curated:
                curated_scopes.update(scope_names(cg))
            subjects = [
                s for s in subjects
                if s.teacher_user_id == user.id or s.group_name in curated_scopes
            ]
    from app.services.requirements import resolve_requirement

    view_group = resolved_group if resolved_group and group_exists(resolved_group) else (
        user.group_name if group_exists(user.group_name) else None
    )
    result = []
    for s in subjects:
        req = await resolve_requirement(db, s.id, view_group or (s.group_name if group_exists(s.group_name) else None))
        result.append({
            "id": s.id,
            "name": s.name,
            "teacher": s.teacher,
            "teacher_user_id": s.teacher_user_id,
            "emoji": s.emoji,
            "group_name": s.group_name,
            "min_grade": req["min_grade"],
            "min_attendance": req["min_attendance"],
            "conditions_text": req["conditions_text"],
            "automat_enabled": req["automat_enabled"],
        })
    return result

@router.get("/api/student/overview")
async def get_student_overview(
    user_id: int = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_student = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not target_student:
        raise HTTPException(status_code=404, detail="Студент не найден")

    # Изоляция: студент видит только свой дневник (не одногруппников!).
    # Староста — студентов, VIP и старост своей конкретной группы, но не преподавателя
    # (тот живёт на общем теге потока, и verify_group_access его бы открыл).
    # Преподаватель — своего потока, админ — всех.
    if current_user.id != user_id:
        if current_user.role == "starosta" and not is_global_admin(current_user):
            allowed = (
                target_student.group_name == current_user.group_name
                and group_exists(target_student.group_name)
                and target_student.role in ("student", "vip", "starosta")
            )
        else:
            is_staff_viewer = current_user.role in ("admin", "teacher") or is_global_admin(current_user)
            allowed = is_staff_viewer and verify_group_access(current_user, target_student.group_name)
        if not allowed:
            raise HTTPException(status_code=403, detail="Доступ к дневнику этого студента запрещён")

    student_group = target_student.group_name

    # Предметы: берем предметы, привязанные к группе студента или общие ('all')
    subjects = (await db.execute(
        select(Subject)
        .where(Subject.group_name.in_(scope_names(student_group)))
        .order_by(Subject.id)
    )).scalars().all()

    overview = []
    overall_sum, overall_count = 0, 0
    total_n, total_u, total_o = 0, 0, 0

    for subj in subjects:
        # Уроки должны быть строго изолированы по группе студента (или 'all')
        lessons_res = await db.execute(
            select(Lesson)
            .where(
                Lesson.subject_id == subj.id,
                Lesson.group_name.in_(scope_names(student_group))
            )
        )
        lessons = lessons_res.scalars().all()
        lessons.sort(key=lesson_date_sort_key)
        lesson_ids = [l.id for l in lessons]

        grades_map = {}
        if lesson_ids:
            grades = (await db.execute(
                select(Grade).where(Grade.student_id == user_id, Grade.lesson_id.in_(lesson_ids))
            )).scalars().all()
            grades_map = {g.lesson_id: g for g in grades}

        subj_sum, subj_count = 0, 0
        subj_n_count = 0
        subj_lessons = []

        for l in lessons:
            g = grades_map.get(l.id)
            val = g.value if g else ""
            comment = g.comment if g else ""

            if val:
                for part in val.split("/"):
                    if part in ["5", "4", "3", "2"]:
                        v_int = int(part)
                        subj_sum += v_int
                        subj_count += 1
                        overall_sum += v_int
                        overall_count += 1
                    elif part == "Н":
                        total_n += 1
                        subj_n_count += 1
                    elif part == "У":
                        total_u += 1
                    elif part == "О":
                        total_o += 1

            subj_lessons.append({
                "lesson_id": l.id,
                "date": l.date_str,
                "type": normalize_journal_lesson_type(l.lesson_type),
                "topic": l.topic,
                "value": val,
                "comment": comment
            })

        avg = round(subj_sum / subj_count, 2) if subj_count > 0 else None
        total_lessons_count = len(subj_lessons)
        attend_count = total_lessons_count - subj_n_count
        attendance_pct = round((attend_count / total_lessons_count) * 100) if total_lessons_count > 0 else 100

        # Расчет промежуточной аттестации (контрольная неделя)
        if subj_count == 0:
            attestation_status = "no_data"
        elif (attendance_pct < 50) or (avg is not None and avg < 3.5):
            attestation_status = "danger"
        else:
            attestation_status = "ok"

        overview.append({
            "subject_id": subj.id,
            "subject_name": subj.name,
            "emoji": subj.emoji,
            "teacher": subj.teacher,
            "avg_grade": avg,
            "attendance_pct": attendance_pct,
            "attestation_status": attestation_status,
            "lessons": subj_lessons
        })

    overall_avg = round(overall_sum / overall_count, 2) if overall_count > 0 else None

    return {
        "student": {
            "id": target_student.id,
            "full_name": target_student.full_name,
            "group_name": target_student.group_name,
            "is_vip": target_student.is_vip,
            "role": target_student.role
        },
        "stats": {
            "overall_avg": overall_avg,
            "total_n": total_n,
            "total_u": total_u,
            "total_o": total_o
        },
        "subjects": overview
    }

@router.get("/api/group-stats")
async def get_group_stats(
    group_name: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(current_user, group_name)

    # Студенты выбранной группы
    students = (await db.execute(select(User).where(User.group_name == target_group))).scalars().all()
    s_ids = [s.id for s in students]

    counts = {"5": 0, "4": 0, "3": 0, "2": 0}
    total_val, total_count = 0, 0

    if s_ids:
        grades = (await db.execute(select(Grade).where(Grade.student_id.in_(s_ids)))).scalars().all()
        for g in grades:
            for part in g.value.split("/"):
                if part in counts:
                    counts[part] += 1
                    total_val += int(part)
                    total_count += 1

    group_avg = round(total_val / total_count, 2) if total_count > 0 else 0
    return {
        "group_name": target_group,
        "total_students": len(students),
        "counts": counts,
        "group_avg": group_avg
    }