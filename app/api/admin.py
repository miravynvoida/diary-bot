import re
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.security import (
    require_roles, require_owner, verify_group_access, resolve_scope,
    can_manage_member, is_group_starosta,
)
from app.core.identity import is_owner
from app.core.groups import (
    group_exists, shared_tag_for, scope_names, is_shared_tag, is_global_admin, default_group_for,
)
from app.core.group_settings import get_group_setting, set_group_setting
from app.core.config import ADMIN_IDS
from app.core.roles import (
    compute_primary, curator_groups_of, fetch_roles, roles_of, serialize_user_public,
    set_curator_groups, set_primary_role, set_roles, normalize_role, has_any_role,
)
from app.models.models import User, Grade, GradeAuditLog, SystemSetting
from app.core.seed_data import generate_code, normalize_fio, new_unique_code
from app.services import student_requests as sr

router = APIRouter(prefix="/api/admin", tags=["Admin Panel"])

# Только учебные роли. Уч. отдел / директор / creator-staff сюда не попадают.
_STUDENT_LIST_ROLES = ("student", "vip", "starosta", "zam_starosta")
_STUDENT_DISPLAY_ROLES = frozenset(_STUDENT_LIST_ROLES)

class MaintenanceConfig(BaseModel):
    enabled: bool
    mode: str = "planned" # planned / emergency
    until_str: str | None = None # принимает и until_text от старого фронтенда
    until_text: str | None = None
    message: str | None = None # сообщение студентам (новый фронт)
    targets: dict[str, bool] | None = None # какие разделы закрыть: fullSite/grades/schedule/homework/attendance/materials/tickets

class AttestationConfig(BaseModel):
    mode: str # none / prep / active
    group_name: str | None = None # настройка группы; по умолчанию — группа вызывающего

class VipToggle(BaseModel):
    user_id: int
    is_vip: bool

class RoleUpdate(BaseModel):
    user_id: int
    role: str  # student, vip, starosta, zam_starosta, teacher, curator, uch_otdel, director, founder


class CuratorGroupsIn(BaseModel):
    user_id: int
    group_names: list[str] = []


class RolesIn(BaseModel):
    user_id: int
    roles: list[str]

class VisibilityConfig(BaseModel):
    hide_schedule: bool
    hide_news: bool
    hide_scholarship: bool = False
    hide_platforms: bool = False  # блок «Telegram-бот / синхронизация» в Ещё
    hide_notes: bool = False  # конспекты в «Ещё»
    group_name: str | None = None  # игнорируется: видимость единая для всех групп

class BlockToggle(BaseModel):
    user_id: int
    is_blocked: bool
    reason: str | None = None  # причина бана (до 200 символов)

class StudentCreate(BaseModel):
    full_name: str
    group_name: str | None = None  # обязательно для студента; для преподавателя — любая группа его потока
    code: str | None = None
    tg_id: int | None = None
    role: str = "student"
    is_vip: bool = False

class StudentUpdate(BaseModel):
    full_name: str | None = None
    group_name: str | None = None
    code: str | None = None
    tg_id: int | None = None
    role: str | None = None
    is_vip: bool | None = None
    is_blocked: bool | None = None

@router.get("/students")
async def get_students_list(
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    """Студенты группы. Создатель (OWNER_IDS / founder) в этой группе всегда в списке
    как «Студент», даже если primary-роль — уч. отдел / директор."""
    target_group = resolve_scope(user, group)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")

    # Берём всех в группе: primary может быть staff при мультироли
    students = (await db.execute(
        select(User).where(User.group_name == target_group).order_by(User.full_name)
    )).scalars().all()
    viewer_roles = await roles_of(db, user)

    out = []
    for s in students:
        all_roles = await roles_of(db, s)
        academic = {r for r in all_roles if r in _STUDENT_DISPLAY_ROLES}
        if s.is_vip:
            academic.add("vip")
        if (s.role or "") in _STUDENT_DISPLAY_ROLES:
            academic.add(s.role)

        creator = is_owner(s) or "founder" in all_roles
        if creator:
            # В журнале/списке студентов — только учебная подпись, без «Создатель»
            academic = (academic & _STUDENT_DISPLAY_ROLES) or {"student"}
            if s.is_vip:
                academic.add("vip")
        elif not academic:
            # Чистый teacher/uch_otdel/director без учебной роли — не в «Студенты»
            continue

        item = serialize_user_public(viewer_roles, s)
        item["role"] = compute_primary(academic)
        item["roles"] = sorted(academic)
        item["curator_groups"] = await curator_groups_of(db, s.id)
        out.append(item)

    return {"group_name": target_group, "students": out}

@router.get("/teachers")
async def get_teachers_list(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db)
):
    """Преподаватели и кураторы (включая мультироль: primary может быть uch_otdel и т.п.)."""
    from app.core.staff_perms import require_perm
    from app.models.models import Subject, UserCuratorGroup, UserRole
    await require_perm(db, user, "teachers")
    role_ids = list(
        (await db.execute(select(UserRole.user_id).where(UserRole.role.in_(("teacher", "curator"))))
        ).scalars().all()
    )
    teachers = (await db.execute(
        select(User).where(
            or_(
                User.role.in_(("teacher", "curator")),
                User.id.in_(role_ids or [-1]),
            )
        ).order_by(User.full_name)
    )).scalars().all()
    teacher_ids = [t.id for t in teachers]
    links = (await db.execute(
        select(Subject.id, Subject.name, Subject.group_name, Subject.teacher_user_id).where(
            Subject.teacher_user_id.is_not(None)
        )
    )).all()
    by_teacher: dict[int, list] = {}
    for sid, sname, gname, tid in links:
        by_teacher.setdefault(tid, []).append({"id": sid, "name": sname, "group_name": gname})

    roles_by_user: dict[int, set[str]] = {tid: set() for tid in teacher_ids}
    groups_by_user: dict[int, list[str]] = {tid: [] for tid in teacher_ids}
    if teacher_ids:
        role_rows = (
            await db.execute(select(UserRole.user_id, UserRole.role).where(UserRole.user_id.in_(teacher_ids)))
        ).all()
        for uid, role in role_rows:
            roles_by_user.setdefault(uid, set()).add(role)
        cur_rows = (
            await db.execute(
                select(UserCuratorGroup.user_id, UserCuratorGroup.group_name).where(
                    UserCuratorGroup.user_id.in_(teacher_ids)
                )
            )
        ).all()
        for uid, gname in cur_rows:
            groups_by_user.setdefault(uid, []).append(gname)

    viewer_roles = await roles_of(db, user)
    out = []
    for t in teachers:
        roles = set(roles_by_user.get(t.id) or ())
        if t.role:
            roles.add(t.role)
        if t.is_vip:
            roles.add("vip")
        out.append(
            serialize_user_public(
                viewer_roles,
                t,
                extra={
                    "subjects": by_teacher.get(t.id, []),
                    "roles": sorted(roles),
                    "curator_groups": groups_by_user.get(t.id, []),
                },
            )
        )
    return {"teachers": out}


@router.get("/admins")
async def get_admins_list(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Уч. отдел / директор / admin (и мультироль), независимо от group_name.

    OWNER_IDS больше не выкидывает человека из списка: директор/уч. отдел,
    который одновременно создатель, всё равно виден во «Администрация».
    """
    from app.models.models import UserRole

    elevated = ("uch_otdel", "admin", "director")
    role_ids = list(
        (await db.execute(select(UserRole.user_id).where(UserRole.role.in_(elevated)))).scalars().all()
    )
    rows = (await db.execute(
        select(User).where(
            or_(
                User.role.in_(elevated),
                User.id.in_(role_ids or [-1]),
            )
        ).order_by(User.full_name)
    )).scalars().all()
    viewer_roles = await roles_of(db, user)
    out = []
    for u in rows:
        roles = await roles_of(db, u)
        # Нужна хотя бы одна admin-роль (не чистый founder/tech)
        if not (roles & set(elevated)):
            continue
        item = serialize_user_public(viewer_roles, u)
        item["roles"] = sorted(roles)
        item["curator_groups"] = await curator_groups_of(db, u.id)
        out.append(item)
    return {"admins": out}


@router.get("/users")
async def get_all_users_list(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Все пользователи для вкладки «Все» (уч. отдел / директор / создатель)."""
    from app.core.groups import can_access_scope

    rows = (await db.execute(select(User).order_by(User.full_name))).scalars().all()
    viewer_roles = await roles_of(db, user)
    global_ok = is_global_admin(user) or is_owner(user)
    out = []
    for u in rows:
        g = (u.group_name or "").strip()
        if not global_ok:
            # Не-глобальный staff видит только свой поток/группу
            if g and not can_access_scope(user, g):
                continue
        item = serialize_user_public(viewer_roles, u)
        item["roles"] = sorted(await roles_of(db, u))
        item["curator_groups"] = await curator_groups_of(db, u.id)
        out.append(item)
    return {"users": out}


class TeacherSubjectsIn(BaseModel):
    teacher_id: int
    subject_ids: list[int] = []


class TeacherCodesExportIn(BaseModel):
    rows: list[dict]  # [{full_name|fullName, login, code}, ...]
    sheet_title: str | None = None
    filename: str | None = None


@router.post("/teachers/codes-xlsx")
async def export_teacher_codes_xlsx(
    payload: TeacherCodesExportIn,
    user: User = Depends(require_roles(["admin"])),
):
    """Скачать Excel: ФИО | Логин | Код входа. Имя файла — от группы (Р_26-1.xlsx)."""
    from urllib.parse import quote

    from fastapi.responses import Response

    from app.services.codes_xlsx import build_codes_xlsx

    content, fname = build_codes_xlsx(
        payload.rows or [],
        sheet_title=payload.sheet_title,
        filename=payload.filename or payload.sheet_title,
    )
    # ASCII fallback + UTF-8 filename* — иначе кириллица в Content-Disposition ломается
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", fname) or "codes.xlsx"
    if not ascii_name.lower().endswith(".xlsx"):
        ascii_name += ".xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(fname)}'
            ),
        },
    )


@router.post("/teachers/codes-xlsx/send")
async def send_teacher_codes_xlsx(
    payload: TeacherCodesExportIn,
    user: User = Depends(require_roles(["admin"])),
):
    """Отправить Excel с кодами в Telegram админу (в Mini App download часто не работает)."""
    from aiogram.types import BufferedInputFile

    from app.bot.loader import bot
    from app.core.config import BOT_TOKEN
    from app.services.codes_xlsx import build_codes_xlsx

    if not payload.rows:
        raise HTTPException(status_code=400, detail="Нет строк для Excel")
    if not user.tg_id:
        raise HTTPException(
            status_code=400,
            detail="Привяжите Telegram — файл уйдёт в личку с ботом",
        )
    if not BOT_TOKEN or ":" not in BOT_TOKEN or "DEV_PLACEHOLDER" in BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram-бот не настроен на этом сервере")

    content, fname = build_codes_xlsx(
        payload.rows,
        sheet_title=payload.sheet_title,
        filename=payload.filename or payload.sheet_title,
    )
    try:
        await bot.send_document(
            user.tg_id,
            BufferedInputFile(content, filename=fname),
            caption="📎 Excel: ФИО | Логин | Код входа",
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Не удалось отправить файл в Telegram: {e}") from e
    return {"status": "ok", "filename": fname}


@router.put("/teachers/subjects")
async def set_teacher_subjects(
    payload: TeacherSubjectsIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Привязать преподавателя к дисциплинам по конкретным группам.

    Каждый subject_id — предмет конкретной группы. Без авто-размножения по имени:
    уч. отдел / создатель явно выбирает, в каких группах ведёт дисциплину.
    """
    from app.core.staff_perms import require_perm
    from app.core.identity import is_owner as _is_owner
    from app.models.models import Subject
    await require_perm(db, user, "teachers")
    # Только уч. отдел / директор / создатель (не староста)
    if not (is_global_admin(user) or _is_owner(user)):
        raise HTTPException(status_code=403, detail="Назначать предметы преподавателям может только уч. отдел или создатель")
    teacher = (await db.execute(select(User).where(User.id == payload.teacher_id))).scalar_one_or_none()
    if not teacher:
        raise HTTPException(status_code=404, detail="Преподаватель не найден")
    staff_ok = await has_any_role(db, teacher, ["teacher", "curator", "uch_otdel", "director", "admin"])
    if not staff_ok:
        raise HTTPException(status_code=404, detail="Преподаватель не найден")
    if not await has_any_role(db, teacher, ["teacher", "curator"]):
        roles = await fetch_roles(db, teacher)
        if teacher.role:
            roles.add(normalize_role(teacher.role))
        roles.add("teacher")
        await set_roles(db, teacher, roles)
    old = (await db.execute(select(Subject).where(Subject.teacher_user_id == teacher.id))).scalars().all()
    for srow in old:
        srow.teacher_user_id = None
    linked_ids: list[int] = []
    if payload.subject_ids:
        rows = (
            await db.execute(select(Subject).where(Subject.id.in_(payload.subject_ids)))
        ).scalars().all()
        for srow in rows:
            srow.teacher_user_id = teacher.id
            if not srow.teacher:
                srow.teacher = teacher.full_name
            linked_ids.append(srow.id)
    await db.commit()
    return {"status": "ok", "teacher_id": teacher.id, "subject_ids": linked_ids}


class TeacherCatalogIn(BaseModel):
    discipline_ids: list[int] = []


@router.get("/teachers/{teacher_id}/catalog-disciplines")
async def get_teacher_catalog_disciplines(
    teacher_id: int,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.models.models import DisciplineTeacher
    from app.core.staff_perms import require_perm
    await require_perm(db, user, "teachers")
    ids = (await db.execute(
        select(DisciplineTeacher.discipline_id).where(DisciplineTeacher.teacher_user_id == teacher_id)
    )).scalars().all()
    return {"teacher_id": teacher_id, "discipline_ids": list(ids)}


@router.put("/teachers/{teacher_id}/catalog-disciplines")
async def set_teacher_catalog_disciplines(
    teacher_id: int,
    payload: TeacherCatalogIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Какие дисциплины преподаватель может вести. Группы назначаются в «Потоки и группы»."""
    from app.core.staff_perms import require_perm
    from app.models.models import DisciplineCatalog, DisciplineTeacher
    await require_perm(db, user, "teachers")
    if not (is_global_admin(user) or is_owner(user)):
        raise HTTPException(status_code=403, detail="Назначать дисциплины может только уч. отдел или создатель")
    teacher = (await db.execute(select(User).where(User.id == teacher_id))).scalar_one_or_none()
    if not teacher:
        raise HTTPException(status_code=404, detail="Преподаватель не найден")
    staff_ok = await has_any_role(db, teacher, ["teacher", "curator", "uch_otdel", "director", "admin"])
    if not staff_ok:
        raise HTTPException(status_code=404, detail="Преподаватель не найден")
    if not await has_any_role(db, teacher, ["teacher", "curator"]):
        roles = await fetch_roles(db, teacher)
        if teacher.role:
            roles.add(normalize_role(teacher.role))
        roles.add("teacher")
        await set_roles(db, teacher, roles)

    wanted = {int(x) for x in payload.discipline_ids if x}
    if wanted:
        known = set((await db.execute(
            select(DisciplineCatalog.id).where(DisciplineCatalog.id.in_(wanted))
        )).scalars().all())
        wanted &= known
    old = (await db.execute(
        select(DisciplineTeacher).where(DisciplineTeacher.teacher_user_id == teacher.id)
    )).scalars().all()
    have = {row.discipline_id for row in old}
    for row in old:
        if row.discipline_id not in wanted:
            await db.delete(row)
    for did in wanted - have:
        db.add(DisciplineTeacher(discipline_id=did, teacher_user_id=teacher.id))
    await db.commit()
    return {"status": "ok", "teacher_id": teacher.id, "discipline_ids": sorted(wanted)}


class SubjectsTeacherIn(BaseModel):
    """Точечное назначение/снятие преподавателя у набора дисциплин (не трогает остальные его предметы)."""
    subject_ids: list[int] = []
    teacher_id: int | None = None  # None — снять преподавателя у выбранных дисциплин


@router.post("/subjects/set-teacher")
async def set_subjects_teacher(
    payload: SubjectsTeacherIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Назначить (или снять) преподавателя сразу у многих дисциплин × групп. В отличие от
    PUT /teachers/subjects — инкрементально: остальные дисциплины преподавателя не меняются."""
    from app.core.staff_perms import require_perm
    from app.core.identity import is_owner as _is_owner
    from app.models.models import Subject

    await require_perm(db, user, "teachers")
    if not (is_global_admin(user) or _is_owner(user)):
        raise HTTPException(status_code=403, detail="Назначать преподавателей может только уч. отдел или создатель")
    ids = list(dict.fromkeys(int(x) for x in (payload.subject_ids or []) if int(x) > 0))[:1000]
    if not ids:
        raise HTTPException(status_code=400, detail="Выберите хотя бы одну дисциплину")

    teacher: User | None = None
    if payload.teacher_id is not None:
        teacher = (await db.execute(select(User).where(User.id == payload.teacher_id))).scalar_one_or_none()
        if not teacher or not await has_any_role(db, teacher, ["teacher", "curator", "uch_otdel", "director", "admin"]):
            raise HTTPException(status_code=404, detail="Преподаватель не найден")
        if not await has_any_role(db, teacher, ["teacher", "curator"]):
            roles = await fetch_roles(db, teacher)
            if teacher.role:
                roles.add(normalize_role(teacher.role))
            roles.add("teacher")
            await set_roles(db, teacher, roles)

    rows = (await db.execute(select(Subject).where(Subject.id.in_(ids)))).scalars().all()
    for srow in rows:
        if teacher:
            srow.teacher_user_id = teacher.id
            srow.teacher = teacher.full_name
        else:
            srow.teacher_user_id = None
            srow.teacher = ""
    await db.commit()
    return {"status": "ok", "updated": len(rows), "teacher_id": teacher.id if teacher else None}


@router.get("/ranking")
async def get_group_ranking(
    group: str | None = Query(default=None),
    sort_by: str = Query("avg"), # avg, twos, absences
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")

    students = (await db.execute(
        select(User).where(
            User.group_name == target_group,
            User.role.in_(("student", "vip", "starosta", "admin")),
        ).order_by(User.full_name)
    )).scalars().all()

    ranking = []
    for s in students:
        grades = (await db.execute(select(Grade).where(Grade.student_id == s.id))).scalars().all()
        s_sum, s_cnt, s_twos, s_abs = 0, 0, 0, 0
        for g in grades:
            for part in g.value.split("/"):
                if part in ["5", "4", "3", "2"]:
                    v = int(part)
                    s_sum += v
                    s_cnt += 1
                    if v == 2:
                        s_twos += 1
                elif part == "Н":
                    s_abs += 1

        avg = round(s_sum / s_cnt, 2) if s_cnt > 0 else 0
        ranking.append({
            "id": s.id,
            "name": s.full_name,
            "group_name": s.group_name,
            "avg": avg,
            "twos": s_twos,
            "absences": s_abs,
            "is_vip": s.is_vip
        })

    if sort_by == "twos":
        ranking.sort(key=lambda x: x["twos"], reverse=True)
    elif sort_by == "absences":
        ranking.sort(key=lambda x: x["absences"], reverse=True)
    else:
        ranking.sort(key=lambda x: x["avg"], reverse=True)

    return {"group_name": target_group, "ranking": ranking}

@router.post("/set-vip")
async def toggle_vip(
    payload: VipToggle,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    raise HTTPException(status_code=410, detail="Система VIP-студентов удалена")


@router.post("/student/{student_id}/ensure-login")
async def ensure_student_login(
    student_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Выдать сайтовый логин, если ещё пуст (создатель/админ себе или подопечному)."""
    from app.core.login_gen import ensure_user_login

    target = (await db.execute(select(User).where(User.id == student_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    # Себе — всегда (роль уже admin/starosta через Depends); чужому — manage/admin.
    if target.id != user.id and not can_manage_member(user, target) and not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Недостаточно прав")

    login = await ensure_user_login(db, target)
    await db.commit()
    return {"status": "ok", "user_id": target.id, "login": login}


@router.post("/student/{student_id}/reset-password")
async def reset_student_password(
    student_id: int,
    user: User = Depends(require_roles(["admin", "tech_support"])),
    db: AsyncSession = Depends(get_db),
):
    """Сброс сайтового пароля: администрация или техподдержка.

    Пароль очищается (plaintext не выдаём). Пользователь снова задаёт пароль сам
    после входа (логин + личный код / OTP из бота / Mini App). Сессии сайта гасятся.
    """
    from app.core import identity
    from app.core.roles import ROLE_FOUNDER, ROLE_TECH_SUPPORT

    target = (await db.execute(select(User).where(User.id == student_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    actor_roles = await roles_of(db, user)
    is_tech = ROLE_TECH_SUPPORT in actor_roles
    if not (is_global_admin(user) or is_tech or can_manage_member(user, target)):
        raise HTTPException(status_code=403, detail="Недостаточно прав для сброса пароля")

    target_roles = await roles_of(db, target)
    if ROLE_FOUNDER in target_roles and not is_owner(user):
        raise HTTPException(status_code=403, detail="Пароль создателя может сбросить только создатель")

    from app.core.login_gen import ensure_user_login

    had = bool(target.password_hash)
    target.password_hash = None
    # Чтобы снова войти на сайт логином + личным кодом
    if hasattr(target, "code_used_web"):
        target.code_used_web = False
    login = await ensure_user_login(db, target)
    await identity.revoke_user_sessions(db, target.id)
    await db.commit()
    return {
        "status": "ok",
        "user_id": target.id,
        "login": login,
        "had_password": had,
        "needs_password": True,
        "hint": "Пользователь задаст новый пароль после входа (логин+личный код или /auth).",
    }


@router.post("/set-role")
async def set_user_role(
    payload: RoleUpdate,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db)
):
    target_user = (await db.execute(select(User).where(User.id == payload.user_id))).scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    new_role = normalize_role(payload.role)
    # alias admin → uch_otdel
    if payload.role == "admin":
        new_role = "uch_otdel"

    elevated = {"uch_otdel", "director", "founder", "admin", "tech_support"}
    if not is_owner(user):
        if new_role in elevated or payload.role in elevated:
            raise HTTPException(status_code=403, detail="Выдавать эту роль может только создатель проекта")
        if (target_user.role or "") in elevated or is_owner(target_user):
            raise HTTPException(status_code=403, detail="Менять роль админа или создателя может только создатель проекта")
    # Создатель (OWNER_IDS) может поставить себе student/teacher и т.д. —
    # статус создателя живёт в OWNER_IDS, не в users.role.

    await set_primary_role(db, target_user, new_role)
    await db.commit()
    return {"status": "ok", "user_id": target_user.id, "new_role": target_user.role, "roles": sorted(await roles_of(db, target_user))}


@router.put("/user/roles")
async def put_user_roles(
    payload: RolesIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Назначить сразу несколько ролей одному пользователю (мультироль).

    Староста группы — только назначить/снять зам. старосты у студентов своей группы.
    """
    target = await db.get(User, payload.user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    raw = {normalize_role(r) for r in (payload.roles or []) if r}
    raw.discard("admin")  # → uch_otdel уже в normalize
    if not raw:
        raw = {"student"}

    # Староста (не зам): только zam_starosta в своей группе
    if is_group_starosta(user):
        actor_roles = await roles_of(db, user)
        if (user.role or "") != "starosta" and "starosta" not in actor_roles:
            raise HTTPException(status_code=403, detail="Назначать замов может только староста")
        if target.group_name != user.group_name:
            raise HTTPException(status_code=403, detail="Только студенты своей группы")
        if target.id == user.id:
            raise HTTPException(status_code=403, detail="Нельзя менять свои роли")
        current = await roles_of(db, target)
        current.add(target.role or "student")
        academic = (current & {"student", "vip", "zam_starosta", "starosta"}) or {"student"}
        if "starosta" in academic:
            raise HTTPException(status_code=403, detail="Нельзя менять роль другого старосты")
        want_zam = "zam_starosta" in raw
        next_roles = (academic - {"zam_starosta", "starosta"}) | ({"zam_starosta"} if want_zam else set())
        if not next_roles:
            next_roles = {"student"}
        if next_roles - {"student", "vip", "zam_starosta"}:
            raise HTTPException(status_code=403, detail="Староста может только назначать/снимать зама")
        await set_roles(db, target, next_roles)
        await db.commit()
        return {
            "status": "ok",
            "user_id": target.id,
            "role": target.role,
            "roles": sorted(await roles_of(db, target)),
            "is_vip": bool(target.is_vip),
        }

    elevated = {"uch_otdel", "director", "founder", "tech_support"}
    self_edit = target.id == user.id
    if not is_owner(user):
        current = await roles_of(db, target)
        target_elevated = bool(current & elevated) or (target.role or "") in elevated or is_owner(target)
        if target_elevated and not self_edit:
            raise HTTPException(status_code=403, detail="Менять роли админа/создателя может только создатель")
        if self_edit and target_elevated:
            # Уч. отдел/директор себе: elevated сохраняем, можно добавить teacher/curator
            if "director" in current or (target.role or "") == "director":
                raw.add("director")
            if (
                "uch_otdel" in current
                or "admin" in current
                or (target.role or "") in ("uch_otdel", "admin")
            ):
                raw.add("uch_otdel")
            raw.discard("founder")
            raw.discard("tech_support")
            allowed_self = {"uch_otdel", "director", "teacher", "curator", "student", "vip"}
            if raw - allowed_self:
                raise HTTPException(status_code=403, detail="Недостаточно прав для одной из ролей")
        else:
            if raw & elevated:
                raise HTTPException(status_code=403, detail="Выдавать эти роли может только создатель")
            allowed = {"student", "vip", "starosta", "zam_starosta", "teacher", "curator"}
            if raw - allowed:
                raise HTTPException(status_code=403, detail="Недостаточно прав для одной из ролей")
    # OWNER_IDS даёт права создателя через roles_of(); primary users.role может быть student.

    await set_roles(db, target, raw)
    await db.commit()
    return {
        "status": "ok",
        "user_id": target.id,
        "role": target.role,
        "roles": sorted(await roles_of(db, target)),
        "is_vip": bool(target.is_vip),
    }


@router.put("/curator-groups")
async def put_curator_groups(
    payload: CuratorGroupsIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    target = await db.get(User, payload.user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    for g in payload.group_names:
        if g and not group_exists(g):
            raise HTTPException(status_code=400, detail=f"Неизвестная группа: {g}")
    groups = await set_curator_groups(db, target.id, payload.group_names)
    # если назначены группы куратора — добавим роль curator
    roles = await roles_of(db, target)
    if groups:
        roles.add("curator")
    elif "curator" in roles and target.role != "curator":
        roles.discard("curator")
    await set_roles(db, target, roles)
    await db.commit()
    return {"status": "ok", "user_id": target.id, "curator_groups": groups, "roles": sorted(await roles_of(db, target))}

@router.post("/maintenance-config")
async def update_maintenance(
    payload: MaintenanceConfig,
    user: User = Depends(require_owner()),  # техработы закрывают сайт для всех — только создатель
    db: AsyncSession = Depends(get_db)
):
    async def set_kv(k, v):
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == k))
        s = res.scalar_one_or_none()
        if not s:
            db.add(SystemSetting(key=k, value=v))
        else:
            s.value = v

    await set_kv("maintenance", "true" if payload.enabled else "false")
    await set_kv("maint_mode", payload.mode)
    await set_kv("maint_until", payload.until_str or payload.until_text or "")
    if payload.message is not None:
        await set_kv("maint_message", payload.message.strip()[:250])  # SystemSetting.value = VARCHAR(255)
    if payload.targets is not None:
        allowed = ["fullSite", "grades", "schedule", "homework", "attendance", "materials", "tickets"]
        await set_kv("maint_targets", ",".join(k for k in allowed if payload.targets.get(k)))
    await db.commit()
    from app.core.settings_cache import invalidate_settings_cache
    invalidate_settings_cache()

    return {"status": "ok", "maintenance": payload.enabled}

@router.post("/attestation-mode")
async def update_attestation(
    payload: AttestationConfig,
    user: User = Depends(require_owner()),  # контрольная неделя — единая на все группы, только создатель
    db: AsyncSession = Depends(get_db)
):
    if payload.mode not in ("none", "prep", "active"):
        raise HTTPException(status_code=422, detail="mode: none|prep|active")
    # group_name в payload игнорируется: режим единый для всех групп/потоков
    await set_group_setting(db, "attestation_mode", None, payload.mode)
    await db.commit()
    return {"status": "ok", "attestation_mode": payload.mode, "group_name": "all"}

@router.get("/audit-logs")
async def get_audit_logs(
    group: str | None = Query(default=None),
    limit: int = 50,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(GradeAuditLog).order_by(GradeAuditLog.id.desc()).limit(min(max(limit, 1), 500))
    if group or not is_global_admin(user):
        stmt = stmt.where(GradeAuditLog.group_name.in_(scope_names(resolve_scope(user, group))))

    logs = (await db.execute(stmt)).scalars().all()
    return {
        "logs": [
            {
                "id": l.id,
                "group_name": l.group_name,
                "student_name": l.student_name,
                "subject_name": l.subject_name,
                "lesson_date": l.lesson_date,
                "old_value": l.old_value,
                "new_value": l.new_value,
                "changed_by": l.changed_by_name,
                "comment": l.comment,
                "created_at": l.created_at_msk
            }
            for l in logs
        ]
    }

@router.post("/toggle-block")
async def toggle_student_block(
    payload: BlockToggle,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target = (await db.execute(select(User).where(User.id == payload.user_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")
    
    if not can_manage_member(user, target):
        raise HTTPException(status_code=403, detail="Запрещено блокировать этого пользователя")
    
    # Нельзя блокировать супер-админов
    if (target.role or "") in ("admin", "uch_otdel", "director", "founder") or (
        target.tg_id and target.tg_id in ADMIN_IDS
    ):
        raise HTTPException(status_code=400, detail="Нельзя заблокировать администратора")

    target.is_blocked = payload.is_blocked
    if payload.is_blocked:
        target.ban_reason = (payload.reason or "").strip()[:200]
    else:
        target.ban_reason = ""
    await db.commit()
    return {"status": "ok", "user_id": target.id, "is_blocked": target.is_blocked, "ban_reason": target.ban_reason}

@router.post("/student/create")
async def create_student(
    payload: StudentCreate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    role = normalize_role(payload.role)
    if payload.role == "admin":
        role = "uch_otdel"
    group_name = payload.group_name
    if role == "teacher":
        tag = shared_tag_for(group_name) if group_name else None
        if not tag:
            raise HTTPException(status_code=400, detail="Для преподавателя укажите группу его потока")
        group_name = tag
    elif not group_exists(group_name):
        raise HTTPException(status_code=400, detail="Неизвестная группа")
    if not verify_group_access(user, group_name):
        raise HTTPException(status_code=403, detail="Запрещено создавать студентов в чужой группе")

    actor_admin = is_global_admin(user)
    if actor_admin:
        allowed_roles = {
            "student", "vip", "starosta", "zam_starosta", "teacher", "curator", "uch_otdel",
        }
        if is_owner(user):
            allowed_roles |= {"director", "founder"}
    else:
        allowed_roles = {"student", "vip"}
    if role not in allowed_roles and payload.role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Недостаточно прав для выдачи этой роли")
    if not payload.full_name.strip():
        raise HTTPException(status_code=400, detail="Укажите ФИО")

    body = {
        "full_name": payload.full_name.strip(),
        "group_name": group_name,
        "code": payload.code,
        "tg_id": payload.tg_id,
        "role": role,
        "is_vip": payload.is_vip or role == "vip",
    }

    # Староста/зам — заявка на подтверждение (кроме мгновенных кодов — это create целиком → заявка)
    if sr.needs_approval(user):
        req = await sr.create_request(
            db, actor=user, action="create", group_name=group_name or user.group_name, payload=body
        )
        await db.commit()
        return {"status": "pending", "request_id": req.id, "message": "Заявка отправлена на подтверждение"}

    try:
        new_user = await sr.apply_create(db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await db.commit()
    viewer = await roles_of(db, user)
    return {
        "status": "created",
        "student": serialize_user_public(viewer, new_user),
    }

@router.put("/student/{student_id}")
async def update_student(
    student_id: int,
    payload: StudentUpdate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target = (await db.execute(select(User).where(User.id == student_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")

    if not can_manage_member(user, target) and not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Запрещено редактировать этого пользователя")
    elevated = {"admin", "uch_otdel", "director", "founder"}
    if not is_owner(user) and target.id != user.id and ((target.role or "") in elevated or is_owner(target)):
        raise HTTPException(status_code=403, detail="Редактировать админа или создателя может только создатель проекта")
    if not is_owner(user) and payload.role and normalize_role(payload.role) in elevated:
        raise HTTPException(status_code=403, detail="Выдавать эту роль может только создатель проекта")

    body: dict = {}
    if payload.full_name is not None and payload.full_name.strip():
        body["full_name"] = payload.full_name.strip()
    if payload.group_name is not None and payload.group_name != target.group_name:
        # Преподаватель «живёт» на теге потока; учебную группу меняем только не-teacher.
        if (target.role or "") == "teacher":
            raise HTTPException(
                status_code=400,
                detail="У преподавателя группа = поток; учебную группу назначьте через роль студента",
            )
        if not group_exists(payload.group_name):
            raise HTTPException(status_code=400, detail="Неизвестная группа")
        if not verify_group_access(user, payload.group_name):
            raise HTTPException(status_code=403, detail="Нет доступа к целевой группе")
        body["group_name"] = payload.group_name
    if payload.code is not None and payload.code.strip():
        body["code"] = payload.code.strip().upper()
    if payload.tg_id is not None:
        body["tg_id"] = payload.tg_id if payload.tg_id != 0 else None
    if payload.role is not None and is_global_admin(user):
        body["role"] = normalize_role(payload.role) if payload.role != "admin" else "uch_otdel"
    if payload.is_vip is not None:
        body["is_vip"] = payload.is_vip
    if payload.is_blocked is not None and (target.role or "") not in elevated:
        body["is_blocked"] = payload.is_blocked

    # Код входа — сразу, без заявки (даже у старосты)
    code_only = set(body.keys()) <= {"code"} and "code" in body
    if sr.needs_approval(user) and not code_only:
        req = await sr.create_request(
            db,
            actor=user,
            action="update",
            group_name=target.group_name,
            payload=body,
            target_user_id=target.id,
        )
        await db.commit()
        return {"status": "pending", "request_id": req.id, "message": "Заявка отправлена на подтверждение"}

    try:
        await sr.apply_update(db, target, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await db.commit()
    viewer = await roles_of(db, user)
    return {"status": "updated", "student": serialize_user_public(viewer, target)}

@router.delete("/student/{student_id}")
async def delete_student(
    student_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target = (await db.execute(select(User).where(User.id == student_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Студент не найден")
    if (target.role or "") in ("admin", "uch_otdel", "director", "founder") or (
        target.tg_id and target.tg_id in ADMIN_IDS
    ):
        raise HTTPException(status_code=400, detail="Нельзя удалить администратора")
    if (user.role or "") == "zam_starosta":
        raise HTTPException(status_code=403, detail="Зам. старосты не может удалять студентов")

    if sr.needs_approval(user):
        if not can_manage_member(user, target):
            raise HTTPException(status_code=403, detail="Нет доступа")
        req = await sr.create_request(
            db,
            actor=user,
            action="delete",
            group_name=target.group_name,
            payload={"full_name": target.full_name},
            target_user_id=target.id,
        )
        await db.commit()
        return {"status": "pending", "request_id": req.id, "message": "Заявка на удаление отправлена"}

    if not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Удалять может уч. отдел или создатель")
    await sr.apply_delete(db, target)
    await db.commit()
    return {"status": "deleted", "id": student_id}


class BulkDeleteUsersIn(BaseModel):
    user_ids: list[int]


@router.post("/users/delete-bulk")
async def bulk_delete_users(
    payload: BulkDeleteUsersIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Выборочное удаление пользователей по списку id (только уч. отдел / директор / создатель)."""
    from sqlalchemy import update as sa_update
    from app.models.models import Subject

    if not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Массовое удаление только для уч. отдела / создателя")
    raw_ids = list(dict.fromkeys(int(x) for x in (payload.user_ids or []) if int(x) > 0))[:200]
    if not raw_ids:
        raise HTTPException(status_code=400, detail="Не выбраны пользователи для удаления")

    rows = (await db.execute(select(User).where(User.id.in_(raw_ids)))).scalars().all()
    victims: list[User] = []
    skipped = 0
    for u in rows:
        if u.id == user.id:
            skipped += 1
            continue
        if (u.role or "") in _PROTECTED_ROLES:
            skipped += 1
            continue
        if u.tg_id and u.tg_id in ADMIN_IDS:
            skipped += 1
            continue
        if is_owner(u):
            skipped += 1
            continue
        victims.append(u)

    ids = [u.id for u in victims]
    if ids:
        await db.execute(
            sa_update(Subject).where(Subject.teacher_user_id.in_(ids)).values(teacher_user_id=None)
        )
        for u in victims:
            await sr.apply_delete(db, u)
        await db.commit()
    return {"status": "ok", "deleted": len(ids), "skipped": skipped}


class PurgeUsersIn(BaseModel):
    """Массовое удаление. confirm должен быть ровно «УДАЛИТЬ»."""
    target: str  # teachers | students_group | all_non_staff
    group_name: str | None = None
    confirm: str


_PROTECTED_ROLES = frozenset({"admin", "uch_otdel", "director", "founder"})


@router.post("/users/purge")
async def purge_users(
    payload: PurgeUsersIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Опасная зона: снести преподавателей / студентов группы / всех кроме staff."""
    from sqlalchemy import update as sa_update
    from app.models.models import Subject

    if (payload.confirm or "").strip() != "УДАЛИТЬ":
        raise HTTPException(status_code=400, detail="Для подтверждения введите УДАЛИТЬ")
    if not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Массовое удаление только для уч. отдела / создателя")

    target = (payload.target or "").strip()
    q = select(User)
    if target == "teachers":
        q = q.where(User.role.in_(("teacher", "curator")))
    elif target == "students_group":
        group = (payload.group_name or "").strip()
        if not group_exists(group):
            raise HTTPException(status_code=400, detail="Укажите существующую группу")
        if not verify_group_access(user, group):
            raise HTTPException(status_code=403, detail="Нет доступа к группе")
        q = q.where(
            User.group_name == group,
            User.role.in_(("student", "vip", "starosta", "zam_starosta")),
        )
    elif target == "all_non_staff":
        q = q.where(User.role.notin_(tuple(_PROTECTED_ROLES)))
    else:
        raise HTTPException(
            status_code=400,
            detail="target: teachers | students_group | all_non_staff",
        )

    rows = (await db.execute(q)).scalars().all()
    victims: list[User] = []
    for u in rows:
        if u.id == user.id:
            continue
        if (u.role or "") in _PROTECTED_ROLES:
            continue
        if u.tg_id and u.tg_id in ADMIN_IDS:
            continue
        if is_owner(u):
            continue
        victims.append(u)

    ids = [u.id for u in victims]
    if ids:
        await db.execute(
            sa_update(Subject).where(Subject.teacher_user_id.in_(ids)).values(teacher_user_id=None)
        )
        for u in victims:
            await sr.apply_delete(db, u)
        await db.commit()
    return {"status": "ok", "target": target, "deleted": len(ids)}


# --- Видимость разделов (раньше фронт звал несуществующий /api/admin/visibility) ---

@router.get("/visibility")
async def get_visibility(
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    # group оставлен для совместимости; видимость единая на все группы
    return {
        "group_name": "all",
        "hide_schedule": await get_group_setting(db, "hide_schedule") == "true",
        "hide_news": await get_group_setting(db, "hide_news") == "true",
        "hide_scholarship": await get_group_setting(db, "hide_scholarship") == "true",
        "hide_platforms": await get_group_setting(db, "hide_platforms") == "true",
        "hide_notes": await get_group_setting(db, "hide_notes") == "true",
    }


@router.post("/visibility")
async def set_visibility(
    payload: VisibilityConfig,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    if user.role == "starosta":
        raise HTTPException(status_code=403, detail="Режимы работы недоступны старосте")
    from app.core.staff_perms import require_perm
    await require_perm(db, user, "modes_visibility")
    for key, value in [
        ("hide_schedule", payload.hide_schedule),
        ("hide_news", payload.hide_news),
        ("hide_scholarship", payload.hide_scholarship),
        ("hide_platforms", payload.hide_platforms),
        ("hide_notes", payload.hide_notes),
    ]:
        await set_group_setting(db, key, None, "true" if value else "false")
    await db.commit()
    return {"status": "ok", "group_name": "all",
            "hide_schedule": payload.hide_schedule, "hide_news": payload.hide_news,
            "hide_scholarship": payload.hide_scholarship, "hide_platforms": payload.hide_platforms,
            "hide_notes": payload.hide_notes}


# --- Критерии автомата (SubjectRequirement: модель была мёртвой) --------------------

from app.models.models import Subject, SubjectRequirement  # noqa: E402

class RequirementIn(BaseModel):
    subject_id: int
    min_grade: float = 4.0
    min_attendance: int = 50
    conditions_text: str = ""
    automat_enabled: bool = True
    group: str | None = None


@router.get("/subject/requirements")
async def get_requirements(
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(SubjectRequirement, Subject).join(Subject, SubjectRequirement.subject_id == Subject.id)
    if group or not is_global_admin(user):
        stmt = stmt.where(Subject.group_name.in_(scope_names(resolve_scope(user, group))))
    # Преподаватель/куратор — только свои; староста/админ — все в scope
    if await has_any_role(db, user, ["teacher", "curator"]) and not await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta"]
    ) and not is_global_admin(user):
        stmt = stmt.where(Subject.teacher_user_id == user.id)
    rows = (await db.execute(stmt)).all()
    from app.services.requirements import resolve_requirement
    view_group = resolve_scope(user, group) if group or not is_global_admin(user) else None
    packed = []
    for r, s in rows:
        resolved = await resolve_requirement(db, s.id, view_group or s.group_name)
        packed.append({
            "id": r.id,
            "subject_id": r.subject_id,
            "subject_name": s.name,
            "group_name": s.group_name,
            "min_grade": resolved["min_grade"],
            "min_attendance": resolved["min_attendance"],
            "conditions_text": resolved["conditions_text"],
            "automat_enabled": resolved["automat_enabled"],
        })
    return {"requirements": packed}


@router.post("/subject/requirements")
async def upsert_requirement(
    payload: RequirementIn,
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Староста не задаёт критерии автомата")
    subject = await db.get(Subject, payload.subject_id)
    if not subject:
        raise HTTPException(status_code=404, detail="Предмет не найден")
    if not verify_group_access(user, subject.group_name):
        raise HTTPException(status_code=403, detail="Нет прав")
    # Преподаватель/куратор — только свои предметы
    if await has_any_role(db, user, ["teacher", "curator"]) and not await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta"]
    ) and not is_global_admin(user):
        if subject.teacher_user_id != user.id:
            raise HTTPException(status_code=403, detail="Можно задавать критерии только по своим дисциплинам")

    from app.services.requirements import save_requirement as persist_requirement

    target_group = None
    if payload.group:
        target_group = resolve_scope(user, payload.group, write=True)
        if not group_exists(target_group):
            raise HTTPException(status_code=400, detail="Выберите конкретную группу")
    elif subject.group_name and group_exists(subject.group_name):
        target_group = subject.group_name

    await persist_requirement(
        db,
        subject_id=payload.subject_id,
        group_name=target_group,
        min_grade=payload.min_grade,
        min_attendance=payload.min_attendance,
        conditions_text=payload.conditions_text,
        automat_enabled=payload.automat_enabled,
    )
    await db.commit()
    return {"status": "ok"}