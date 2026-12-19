"""Потоки → копии дисциплин в группах, справочник, куратор и староста."""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.groups import groups_of_stream, is_shared_tag, stream_id_of
from app.core.roles import curator_groups_of, fetch_roles, roles_of, set_curator_groups, set_roles
from app.core.seed_data import new_unique_code, normalize_fio
from app.models.models import (
    AttendanceSanctionLog,
    DisciplineCatalog,
    DisciplineTeacher,
    Group,
    Homework,
    LectureNote,
    Lesson,
    Stream,
    Subject,
    SubjectMaterial,
    SubjectRequirement,
    User,
    UserCuratorGroup,
)


def _norm_name(name: str) -> str:
    return " ".join((name or "").split())


def prefer_group_subjects(subjects: list[Subject], group_name: str) -> list[Subject]:
    """Если у группы есть своя копия дисциплины, шаблон потока с тем же именем скрываем."""
    own = {s.name.strip().casefold() for s in subjects if s.group_name == group_name}
    if not own:
        return subjects
    return [
        s for s in subjects
        if s.group_name == group_name or s.name.strip().casefold() not in own
    ]


async def seed_catalog_from_subjects(db: AsyncSession) -> None:
    existing = {
        (n or "").casefold()
        for n in (await db.execute(select(DisciplineCatalog.name))).scalars().all()
    }
    names = (await db.execute(select(Subject.name, Subject.emoji))).all()
    added = False
    for name, emoji in names:
        clean = _norm_name(name)
        if not clean or clean.casefold() in existing:
            continue
        db.add(DisciplineCatalog(name=clean, emoji=(emoji or "📚")[:10]))
        existing.add(clean.casefold())
        added = True
    if added:
        await db.flush()


async def catalog_rows(db: AsyncSession) -> list[dict]:
    await seed_catalog_from_subjects(db)
    items = (await db.execute(select(DisciplineCatalog).order_by(DisciplineCatalog.name))).scalars().all()
    links = (await db.execute(select(DisciplineTeacher))).scalars().all()
    by_disc: dict[int, list[int]] = {}
    teacher_ids = {row.teacher_user_id for row in links}
    teachers = {}
    if teacher_ids:
        for u in (await db.execute(select(User).where(User.id.in_(teacher_ids)))).scalars().all():
            teachers[u.id] = u.full_name
    for row in links:
        by_disc.setdefault(row.discipline_id, []).append(row.teacher_user_id)
    return [
        {
            "id": d.id,
            "name": d.name,
            "emoji": d.emoji,
            "teacher_ids": by_disc.get(d.id, []),
            "teachers": [
                {"id": tid, "full_name": teachers.get(tid, f"#{tid}")}
                for tid in by_disc.get(d.id, [])
            ],
        }
        for d in items
    ]


async def _find_subject(db: AsyncSession, group_name: str, name: str) -> Subject | None:
    key = _norm_name(name).casefold()
    rows = (await db.execute(select(Subject).where(Subject.group_name == group_name))).scalars().all()
    for s in rows:
        if (s.name or "").strip().casefold() == key:
            return s
    return None


async def _copy_requirement(db: AsyncSession, src_id: int, dst_id: int) -> None:
    req = (await db.execute(
        select(SubjectRequirement).where(SubjectRequirement.subject_id == src_id)
    )).scalar_one_or_none()
    if not req:
        return
    exists = (await db.execute(
        select(SubjectRequirement.id).where(SubjectRequirement.subject_id == dst_id)
    )).first()
    if exists:
        return
    db.add(SubjectRequirement(
        subject_id=dst_id,
        min_grade=req.min_grade,
        min_attendance=req.min_attendance,
        conditions_text=req.conditions_text,
    ))


async def _remap_group_subject(db: AsyncSession, group_name: str, old_id: int, new_id: int) -> None:
    if old_id == new_id:
        return
    await db.execute(
        update(Lesson).where(Lesson.group_name == group_name, Lesson.subject_id == old_id).values(subject_id=new_id)
    )
    await db.execute(
        update(Homework).where(Homework.group_name == group_name, Homework.subject_id == old_id).values(subject_id=new_id)
    )
    await db.execute(
        update(SubjectMaterial).where(
            SubjectMaterial.group_name == group_name, SubjectMaterial.subject_id == old_id
        ).values(subject_id=new_id)
    )
    await db.execute(
        update(LectureNote).where(
            LectureNote.group_name == group_name, LectureNote.subject_id == old_id
        ).values(subject_id=new_id)
    )
    await db.execute(
        update(AttendanceSanctionLog).where(
            AttendanceSanctionLog.group_name == group_name, AttendanceSanctionLog.subject_id == old_id
        ).values(subject_id=new_id)
    )


async def clone_subject_to_group(db: AsyncSession, src: Subject, group_name: str) -> Subject:
    found = await _find_subject(db, group_name, src.name)
    if found:
        await _remap_group_subject(db, group_name, src.id, found.id)
        return found
    clone = Subject(
        name=src.name,
        emoji=src.emoji,
        teacher=src.teacher,
        teacher_user_id=src.teacher_user_id,
        group_name=group_name,
    )
    db.add(clone)
    await db.flush()
    await _copy_requirement(db, src.id, clone.id)
    await _remap_group_subject(db, group_name, src.id, clone.id)
    return clone


async def ensure_group_subject_copies(db: AsyncSession, group_name: str) -> int:
    """Скопировать шаблон потока в группу, если своих копий ещё нет."""
    sid = stream_id_of(group_name)
    if sid is None:
        return 0
    stream = await db.get(Stream, sid)
    if not stream:
        return 0
    templates = (
        await db.execute(select(Subject).where(Subject.group_name == stream.shared_tag).order_by(Subject.id))
    ).scalars().all()
    copied = 0
    for src in templates:
        before = await _find_subject(db, group_name, src.name)
        await clone_subject_to_group(db, src, group_name)
        if before is None:
            copied += 1
    return copied


async def sync_stream_templates_to_groups(
    db: AsyncSession,
    stream: Stream,
    *,
    previous: dict[str, tuple[str, int | None]] | None = None,
) -> int:
    """Новые дисциплины потока копируются во все группы.

    Преподавателя с шаблона ставим только туда, где группа ещё не меняла его сама
    (совпадает с прошлым шаблоном или преподаватель не назначен).
    """
    templates = (
        await db.execute(select(Subject).where(Subject.group_name == stream.shared_tag).order_by(Subject.id))
    ).scalars().all()
    copied = 0
    prev = previous or {}
    for gname in groups_of_stream(stream.id):
        for src in templates:
            own = await _find_subject(db, gname, src.name)
            if own is None:
                await clone_subject_to_group(db, src, gname)
                copied += 1
                continue
            old_teacher, old_tid = prev.get(src.name.strip().casefold(), (src.teacher, src.teacher_user_id))
            same_as_old = (own.teacher_user_id == old_tid) or (not own.teacher_user_id and not own.teacher)
            if same_as_old:
                own.teacher = src.teacher
                own.teacher_user_id = src.teacher_user_id
            await _remap_group_subject(db, gname, src.id, own.id)
    return copied


async def upsert_scope_subjects(
    db: AsyncSession,
    scope: str,
    items: list[dict],
) -> list[Subject]:
    """Записать набор дисциплин в scope (группа или тег потока). Лишние без занятий не трогаем здесь."""
    wanted: list[Subject] = []
    for raw in items:
        name = _norm_name(str(raw.get("name") or ""))
        if not name:
            continue
        teacher_id = raw.get("teacher_user_id")
        teacher_name = ""
        if teacher_id:
            teacher = await db.get(User, int(teacher_id))
            if teacher:
                teacher_name = teacher.full_name
            else:
                teacher_id = None
        row = await _find_subject(db, scope, name)
        if row is None:
            emoji = "📚"
            cat = (await db.execute(select(DisciplineCatalog))).scalars().all()
            for d in cat:
                if d.name.casefold() == name.casefold():
                    emoji = d.emoji
                    name = d.name
                    break
            row = Subject(
                name=name[:100],
                group_name=scope,
                emoji=emoji[:10],
                teacher=teacher_name[:100],
                teacher_user_id=int(teacher_id) if teacher_id else None,
            )
            db.add(row)
            await db.flush()
        else:
            row.teacher_user_id = int(teacher_id) if teacher_id else None
            row.teacher = teacher_name[:100]
        wanted.append(row)
        exists = {
            (n or "").casefold()
            for n in (await db.execute(select(DisciplineCatalog.name))).scalars().all()
        }
        if name.casefold() not in exists:
            db.add(DisciplineCatalog(name=name[:100], emoji=row.emoji or "📚"))
            await db.flush()
    return wanted


async def prune_group_subjects(db: AsyncSession, group_name: str, keep_names: list[str]) -> None:
    keep = {_norm_name(n).casefold() for n in keep_names if _norm_name(n)}
    rows = (await db.execute(select(Subject).where(Subject.group_name == group_name))).scalars().all()
    for s in rows:
        if (s.name or "").strip().casefold() in keep:
            continue
        lessons = (await db.execute(select(Lesson.id).where(Lesson.subject_id == s.id).limit(1))).first()
        hw = (await db.execute(select(Homework.id).where(Homework.subject_id == s.id).limit(1))).first()
        if lessons or hw:
            continue
        reqs = (await db.execute(
            select(SubjectRequirement).where(SubjectRequirement.subject_id == s.id)
        )).scalars().all()
        for req in reqs:
            await db.delete(req)
        await db.delete(s)


async def add_students_to_group(db: AsyncSession, group_name: str, names: list[str]) -> dict:
    from app.core.login_gen import ensure_user_login

    existing = set((await db.execute(
        select(User.fio_norm).where(User.group_name == group_name)
    )).scalars().all())
    taken_codes: set[str] = set()
    taken_logins: set[str] = set()
    created, skipped = [], []
    for raw in names:
        fio = " ".join((raw or "").split())
        if not fio:
            continue
        if len(fio) > 100:
            skipped.append({"name": fio[:40] + "…", "reason": "ФИО длиннее 100 символов"})
            continue
        norm = normalize_fio(fio)
        if norm in existing:
            skipped.append({"name": fio, "reason": "уже есть в группе"})
            continue
        code = await new_unique_code(db, taken_codes)
        u = User(full_name=fio, fio_norm=norm, group_name=group_name, code=code, role="student")
        db.add(u)
        await db.flush()
        login = await ensure_user_login(db, u, taken_logins)
        existing.add(norm)
        created.append({"full_name": fio, "login": login, "code": code, "id": u.id})
    return {"created": created, "skipped": skipped}


async def set_group_starosta(db: AsyncSession, group_name: str, starosta_id: int | None) -> None:
    students = (
        await db.execute(select(User).where(User.group_name == group_name))
    ).scalars().all()
    for u in students:
        roles = await roles_of(db, u)
        if "starosta" in roles or (u.role or "") == "starosta":
            if starosta_id and u.id == starosta_id:
                continue
            roles.discard("starosta")
            if not roles:
                roles.add("student")
            await set_roles(db, u, roles)
    if not starosta_id:
        return
    target = await db.get(User, starosta_id)
    if not target or target.group_name != group_name:
        raise ValueError("Староста должен быть студентом этой группы")
    roles = await roles_of(db, target)
    roles.add("starosta")
    roles.discard("zam_starosta")
    await set_roles(db, target, roles)


async def set_group_curator(db: AsyncSession, group_name: str, curator_id: int | None) -> None:
    current = (
        await db.execute(select(UserCuratorGroup).where(UserCuratorGroup.group_name == group_name))
    ).scalars().all()
    prev_ids = {row.user_id for row in current}
    for row in current:
        if curator_id and row.user_id == curator_id:
            continue
        await db.delete(row)
        left = [g for g in await curator_groups_of(db, row.user_id) if g != group_name]
        await set_curator_groups(db, row.user_id, left)
        user = await db.get(User, row.user_id)
        if user:
            roles = await roles_of(db, user)
            if not left:
                roles.discard("curator")
            await set_roles(db, user, roles)
    if not curator_id:
        return
    teacher = await db.get(User, curator_id)
    if not teacher:
        raise ValueError("Куратор не найден")
    groups = await curator_groups_of(db, teacher.id)
    if group_name not in groups:
        groups.append(group_name)
    await set_curator_groups(db, teacher.id, groups)
    roles = await fetch_roles(db, teacher)
    if teacher.role:
        roles.add(teacher.role)
    roles.add("curator")
    if "teacher" not in roles:
        roles.add("teacher")
    await set_roles(db, teacher, roles)
    _ = prev_ids


async def group_setup_payload(db: AsyncSession, group: Group) -> dict:
    await ensure_group_subject_copies(db, group.name)
    stream = await db.get(Stream, group.stream_id)
    subjects = (
        await db.execute(select(Subject).where(Subject.group_name == group.name).order_by(Subject.name))
    ).scalars().all()
    students = (
        await db.execute(
            select(User).where(User.group_name == group.name).order_by(User.full_name)
        )
    ).scalars().all()
    starosta = next((s for s in students if (s.role or "") == "starosta"), None)
    if starosta is None:
        for s in students:
            if "starosta" in await roles_of(db, s):
                starosta = s
                break
    curator_row = (
        await db.execute(select(UserCuratorGroup).where(UserCuratorGroup.group_name == group.name))
    ).scalars().first()
    curator = await db.get(User, curator_row.user_id) if curator_row else None
    return {
        "id": group.id,
        "name": group.name,
        "stream_id": group.stream_id,
        "stream_name": stream.name if stream else "",
        "subjects": [
            {
                "id": s.id,
                "name": s.name,
                "emoji": s.emoji,
                "teacher_user_id": s.teacher_user_id,
                "teacher": s.teacher,
            }
            for s in subjects
        ],
        "students": [
            {"id": s.id, "full_name": s.full_name, "role": s.role}
            for s in students
            if (s.role or "") in ("student", "vip", "starosta", "zam_starosta")
        ],
        "starosta_id": starosta.id if starosta else None,
        "curator_id": curator.id if curator else None,
        "curator_name": curator.full_name if curator else "",
    }


async def stream_setup_payload(db: AsyncSession, stream: Stream) -> dict:
    subjects = (
        await db.execute(select(Subject).where(Subject.group_name == stream.shared_tag).order_by(Subject.name))
    ).scalars().all()
    groups = (await db.execute(select(Group).where(Group.stream_id == stream.id).order_by(Group.id))).scalars().all()
    return {
        "id": stream.id,
        "name": stream.name,
        "shared_tag": stream.shared_tag,
        "subjects": [
            {
                "id": s.id,
                "name": s.name,
                "emoji": s.emoji,
                "teacher_user_id": s.teacher_user_id,
                "teacher": s.teacher,
            }
            for s in subjects
        ],
        "groups": [g.name for g in groups],
    }


def is_template_scope(scope: str) -> bool:
    return is_shared_tag(scope)
