"""Управление потоками и группами (только главный админ).

Поток — изолированное пространство из групп; данные одного потока (включая общий контент «для всех групп»)
не видны другому. Имя группы глобально уникально, поэтому коллизий `group_name` между потоками нет.
"""
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_roles
from app.core.groups import (
    DEFAULT_SHARED_TAG, normalize_group_name, normalize_stream_name, load_registry, scope_names,
    stream_id_of, group_exists,
)
from app.core.features import FEATURES, feature_enabled, feature_key, set_feature
from app.core.groups import scope_exists
from app.core.seed_data import new_unique_code, normalize_fio
from app.models.models import (
    SystemSetting, Stream, Group, User, Subject, SubjectRequirement, Lesson, Homework, Attendance, ScheduleItem,
    Announcement, DayNotice, SubjectMaterial, Ticket, GradeAuditLog, DisciplineCatalog, DisciplineTeacher,
)

router = APIRouter(prefix="/api/admin", tags=["Streams & Groups"])

MAX_BULK_STUDENTS = 200


class StreamCreate(BaseModel):
    name: str


class GroupCreate(BaseModel):
    name: str
    stream_id: int
    copy_subjects_from: str | None = None  # группа-образец: скопировать её дисциплины в новую группу


class BulkStudents(BaseModel):
    names: list[str] = Field(default_factory=list, max_length=MAX_BULK_STUDENTS)
    role: str = "student"


async def _purge_scope_settings(db: AsyncSession, scope: str) -> None:
    """Удаляет настройки функций удалённой группы/потока, чтобы новая группа с тем же именем не унаследовала их."""
    suffix = f"@{scope}"
    for row in (await db.execute(select(SystemSetting).where(SystemSetting.key.like("feat\\_%", escape="\\")))).scalars().all():
        if row.key.endswith(suffix):
            await db.delete(row)


@router.get("/streams")
async def list_streams(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    streams = (await db.execute(select(Stream).order_by(Stream.id))).scalars().all()
    groups = (await db.execute(select(Group).order_by(Group.id))).scalars().all()
    counts = dict((await db.execute(
        select(User.group_name, func.count(User.id)).where(User.role != "teacher").group_by(User.group_name)
    )).all())
    subj_counts = dict((await db.execute(
        select(Subject.group_name, func.count(Subject.id)).group_by(Subject.group_name)
    )).all())
    return {
        "streams": [
            {
                "id": s.id,
                "name": s.name,
                "shared_tag": s.shared_tag,
                "is_default": s.shared_tag == DEFAULT_SHARED_TAG,
                "shared_subjects_count": subj_counts.get(s.shared_tag, 0),
                "groups": [
                    {
                        "id": g.id,
                        "name": g.name,
                        "students": counts.get(g.name, 0),
                        "subjects": subj_counts.get(g.name, 0) + subj_counts.get(s.shared_tag, 0),
                        "own_subjects": subj_counts.get(g.name, 0),
                    }
                    for g in groups if g.stream_id == s.id
                ],
            }
            for s in streams
        ]
    }


@router.post("/streams")
async def create_stream(
    payload: StreamCreate,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    try:
        name = normalize_stream_name(payload.name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # сравнение в Python: SQLite lower() не понимает кириллицу
    existing = (await db.execute(select(Stream.name))).scalars().all()
    if any(n.casefold() == name.casefold() for n in existing):
        raise HTTPException(status_code=409, detail="Поток с таким названием уже есть")

    stream = Stream(name=name, shared_tag=f"tmp-{uuid.uuid4().hex[:12]}")
    db.add(stream)
    await db.flush()
    stream.shared_tag = f"all:{stream.id}"  # уникален по построению (id потока)
    await db.commit()
    await load_registry(db)
    return {"status": "created", "stream": {"id": stream.id, "name": stream.name, "shared_tag": stream.shared_tag}}


@router.delete("/streams/{stream_id}")
async def delete_stream(
    stream_id: int,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    stream = await db.get(Stream, stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Поток не найден")
    if stream.shared_tag == DEFAULT_SHARED_TAG:
        raise HTTPException(status_code=400, detail="Поток по умолчанию удалить нельзя")
    has_groups = (await db.execute(select(Group.id).where(Group.stream_id == stream_id))).first()
    if has_groups:
        raise HTTPException(status_code=409, detail="В потоке есть группы — сначала удалите или очистите их")
    # общий контент потока (тег) и преподаватели потока
    for model in (Subject, Lesson, Homework, ScheduleItem, Announcement, DayNotice, SubjectMaterial, GradeAuditLog):
        if (await db.execute(select(model.id).where(model.group_name == stream.shared_tag).limit(1))).first():
            raise HTTPException(status_code=409, detail="В потоке остались данные — очистите их перед удалением")
    if (await db.execute(select(User.id).where(User.group_name == stream.shared_tag).limit(1))).first():
        raise HTTPException(status_code=409, detail="В потоке остались преподаватели — удалите их сначала")
    await db.delete(stream)
    await _purge_scope_settings(db, stream.shared_tag)
    await db.commit()
    await load_registry(db)
    return {"status": "deleted", "id": stream_id}


@router.post("/groups")
async def create_group(
    payload: GroupCreate,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    try:
        name = normalize_group_name(payload.name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    stream = await db.get(Stream, payload.stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Поток не найден")
    existing_groups = (await db.execute(select(Group.name))).scalars().all()
    if any(n.casefold() == name.casefold() for n in existing_groups):
        raise HTTPException(status_code=409, detail="Группа с таким названием уже есть (названия уникальны во всех потоках)")

    source = payload.copy_subjects_from
    if source and not group_exists(source):
        raise HTTPException(status_code=400, detail="Группа-образец не найдена")

    group = Group(name=name, stream_id=stream.id)
    db.add(group)
    await db.flush()
    await load_registry(db)

    copied = 0
    if not source:
        from app.services.structure import ensure_group_subject_copies

        copied = await ensure_group_subject_copies(db, name)
    if source:
        # В том же потоке общие дисциплины уже видны группе — копируем только собственные дисциплины образца;
        # в другой поток переносим всё, что видит образец (включая общие), иначе в новой группе не будет предметов.
        same_stream = stream_id_of(source) == stream.id
        names = [source] if same_stream else scope_names(source)
        subjects = (await db.execute(select(Subject).where(Subject.group_name.in_(names)).order_by(Subject.id))).scalars().all()
        for s in subjects:
            clone = Subject(name=s.name, emoji=s.emoji, teacher=s.teacher, group_name=name)
            db.add(clone)
            await db.flush()
            req = (await db.execute(select(SubjectRequirement).where(SubjectRequirement.subject_id == s.id))).scalar_one_or_none()
            if req:
                db.add(SubjectRequirement(
                    subject_id=clone.id, min_grade=req.min_grade, min_attendance=req.min_attendance,
                    conditions_text=req.conditions_text,
                ))
            copied += 1

    await db.commit()
    await load_registry(db)
    return {"status": "created", "group": {"id": group.id, "name": group.name, "stream_id": stream.id},
            "subjects_copied": copied}


@router.delete("/groups/{group_name}")
async def delete_group(
    group_name: str,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    group = (await db.execute(select(Group).where(Group.name == group_name))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    # Удаляем только пустую группу: иначе пропали бы журнал, ДЗ и посещаемость (или осиротели записи)
    for model in (User, Lesson, Homework, Attendance, ScheduleItem, Announcement, DayNotice,
                  SubjectMaterial, Ticket, GradeAuditLog):
        if (await db.execute(select(model.id).where(model.group_name == group.name).limit(1))).first():
            raise HTTPException(status_code=409, detail="В группе есть данные (студенты, журнал, ДЗ…) — удалять нельзя")
    # собственные дисциплины группы без занятий — убираем вместе с группой
    own_subjects = (await db.execute(select(Subject).where(Subject.group_name == group.name))).scalars().all()
    for s in own_subjects:
        await db.delete(s)
    await db.delete(group)
    await _purge_scope_settings(db, group.name)
    await db.commit()
    await load_registry(db)
    return {"status": "deleted", "name": group_name}


@router.post("/groups/{group_name}/students/bulk")
async def bulk_create_students(
    group_name: str,
    payload: BulkStudents,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Массовое создание студентов группы по списку ФИО; каждому выдаётся уникальный код входа."""
    if not group_exists(group_name):
        raise HTTPException(status_code=404, detail="Группа не найдена")
    if payload.role not in ("student", "vip"):
        raise HTTPException(status_code=400, detail="Массово можно создавать только студентов")

    existing = set((await db.execute(
        select(User.fio_norm).where(User.group_name == group_name)
    )).scalars().all())
    from app.core.login_gen import ensure_user_login

    taken_codes: set[str] = set()
    taken_logins: set[str] = set()
    created, skipped = [], []
    for raw in payload.names:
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
        u = User(full_name=fio, fio_norm=norm, group_name=group_name, code=code,
                 role=payload.role, is_vip=payload.role == "vip")
        db.add(u)
        await db.flush()
        login = await ensure_user_login(db, u, taken_logins)
        existing.add(norm)
        created.append({"full_name": fio, "login": login, "code": code})
    await db.commit()
    return {"status": "ok", "group_name": group_name, "created": created, "skipped": skipped}


@router.post("/students/parse-names")
async def parse_student_names_file(
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["admin"])),
):
    """Достаёт ФИО из .xlsx / .csv: первая колонка или столбец с заголовком ФИО."""
    from io import BytesIO, StringIO
    import csv

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Пустой файл")
    name = (file.filename or "").lower()
    names: list[str] = []
    if name.endswith(".xls"):
        try:
            import xlrd
        except ImportError as e:
            raise HTTPException(status_code=500, detail="xlrd не установлен") from e
        try:
            book = xlrd.open_workbook(file_contents=raw)
            sheet = book.sheet_by_index(0)
            rows = [sheet.row_values(i) for i in range(sheet.nrows)]
        except Exception as e:
            raise HTTPException(status_code=400, detail="Не удалось прочитать Excel") from e
        col = 0
        if rows:
            header = [str(c or "").strip().casefold() for c in rows[0]]
            for i, h in enumerate(header):
                if h in ("фио", "fio", "name", "студент", "full_name"):
                    col = i
                    rows = rows[1:]
                    break
        for row in rows:
            if row and col < len(row) and row[col]:
                names.append(str(row[col]).strip())
    elif name.endswith(".csv") or name.endswith(".txt"):
        text = raw.decode("utf-8-sig", errors="replace")
        sample = text[:400]
        dialect = csv.excel
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        except csv.Error:
            pass
        rows = list(csv.reader(StringIO(text), dialect))
        col = 0
        if rows:
            header = [str(c or "").strip().casefold() for c in rows[0]]
            for i, h in enumerate(header):
                if h in ("фио", "fio", "name", "студент", "full_name"):
                    col = i
                    rows = rows[1:]
                    break
        for row in rows:
            if col < len(row):
                names.append(str(row[col] or "").strip())
    else:
        try:
            from openpyxl import load_workbook
        except ImportError as e:
            raise HTTPException(status_code=500, detail="openpyxl не установлен") from e
        try:
            wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail="Не удалось прочитать Excel") from e
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        col = 0
        if rows:
            header = [str(c or "").strip().casefold() for c in rows[0]]
            for i, h in enumerate(header):
                if h in ("фио", "fio", "name", "студент", "full_name"):
                    col = i
                    rows = rows[1:]
                    break
        for row in rows:
            if row and col < len(row) and row[col]:
                names.append(str(row[col]).strip())
    clean = []
    seen = set()
    for n in names:
        fio = " ".join(n.split())
        if not fio or fio.casefold() in seen:
            continue
        seen.add(fio.casefold())
        clean.append(fio)
        if len(clean) >= 200:
            break
    return {"names": clean, "count": len(clean)}


# --- Дисциплины новой группы/потока -------------------------------------------

class SubjectCreate(BaseModel):
    name: str
    group_name: str            # конкретная группа или общий тег потока
    emoji: str = "📚"
    teacher: str = ""
    teacher_user_id: int | None = None


@router.post("/subjects")
async def create_subject(
    payload: SubjectCreate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    from app.core.security import resolve_scope

    target = resolve_scope(user, payload.group_name, write=True)
    name = " ".join(payload.name.split())
    if not name or len(name) > 100:
        raise HTTPException(status_code=400, detail="Название дисциплины: 1–100 символов")
    same_scope = (await db.execute(select(Subject.name).where(Subject.group_name.in_(scope_names(target))))).scalars().all()
    if any(n.casefold() == name.casefold() for n in same_scope):
        raise HTTPException(status_code=409, detail="Такая дисциплина уже есть у этой группы")
    s = Subject(name=name, group_name=target, emoji=(payload.emoji or "📚")[:10], teacher=payload.teacher.strip()[:100], teacher_user_id=payload.teacher_user_id)
    db.add(s)
    await db.commit()
    return {"status": "created", "subject": {"id": s.id, "name": s.name, "group_name": s.group_name}}


MAX_BULK_SUBJECTS = 100


class BulkSubjects(BaseModel):
    names: list[str] = Field(default_factory=list, max_length=MAX_BULK_SUBJECTS)
    group_name: str  # группа или shared-тег потока
    emoji: str = "📚"


@router.post("/subjects/bulk")
async def bulk_create_subjects(
    payload: BulkSubjects,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Массовое создание дисциплин: по одному названию на строку (как студенты списком)."""
    from app.core.security import resolve_scope

    target = resolve_scope(user, payload.group_name, write=True)
    existing = {
        (n or "").casefold()
        for n in (await db.execute(
            select(Subject.name).where(Subject.group_name.in_(scope_names(target)))
        )).scalars().all()
    }
    emoji = (payload.emoji or "📚")[:10]
    created, skipped = [], []
    seen: set[str] = set()
    for raw in payload.names:
        name = " ".join((raw or "").split())
        if not name:
            continue
        if len(name) > 100:
            skipped.append({"name": name[:40] + "…", "reason": "длиннее 100 символов"})
            continue
        key = name.casefold()
        if key in existing or key in seen:
            skipped.append({"name": name, "reason": "уже есть"})
            continue
        db.add(Subject(name=name, group_name=target, emoji=emoji, teacher=""))
        seen.add(key)
        created.append({"name": name})
    await db.commit()
    return {
        "status": "ok",
        "group_name": target,
        "created": created,
        "skipped": skipped,
    }


class MultiGroupSubjectsIn(BaseModel):
    scopes: list[str] = Field(default_factory=list, max_length=200)
    names: list[str] = Field(default_factory=list, max_length=MAX_BULK_SUBJECTS)
    emoji: str = "📚"


class MultiGroupSubjectsRemoveIn(BaseModel):
    scopes: list[str] = Field(default_factory=list, max_length=200)
    names: list[str] = Field(default_factory=list, max_length=MAX_BULK_SUBJECTS)
    subject_ids: list[int] = Field(default_factory=list, max_length=500)
    force: bool = False


async def _subject_usage(db: AsyncSession, subject_id: int) -> tuple[int, int]:
    lessons_cnt = (await db.execute(
        select(func.count(Lesson.id)).where(Lesson.subject_id == subject_id)
    )).scalar_one()
    hw_cnt = (await db.execute(
        select(func.count(Homework.id)).where(Homework.subject_id == subject_id)
    )).scalar_one()
    return int(lessons_cnt or 0), int(hw_cnt or 0)


async def _delete_subject_row(db: AsyncSession, subj: Subject) -> None:
    for req in (await db.execute(
        select(SubjectRequirement).where(SubjectRequirement.subject_id == subj.id)
    )).scalars().all():
        await db.delete(req)
    for mat in (await db.execute(
        select(SubjectMaterial).where(SubjectMaterial.subject_id == subj.id)
    )).scalars().all():
        await db.delete(mat)
    await db.delete(subj)


@router.post("/subjects/assign-groups")
async def assign_subjects_to_groups(
    payload: MultiGroupSubjectsIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Добавить одну или несколько дисциплин сразу в одну или несколько групп (или потоков)."""
    from app.core.security import resolve_scope

    clean_scopes: list[str] = []
    for raw_sc in payload.scopes:
        sc = resolve_scope(user, raw_sc, write=True)
        if sc not in clean_scopes:
            clean_scopes.append(sc)
    if not clean_scopes:
        raise HTTPException(status_code=400, detail="Выберите хотя бы одну группу или поток")

    clean_names: list[str] = []
    seen_names: set[str] = set()
    for raw in payload.names:
        name = " ".join((raw or "").split())
        if not name or len(name) > 100:
            continue
        k = name.casefold()
        if k not in seen_names:
            seen_names.add(k)
            clean_names.append(name)
    if not clean_names:
        raise HTTPException(status_code=400, detail="Укажите хотя бы одну дисциплину")

    emoji = (payload.emoji or "📚")[:10]
    created = 0
    skipped = 0
    for sc in clean_scopes:
        existing = {
            (n or "").casefold()
            for n in (await db.execute(
                select(Subject.name).where(Subject.group_name.in_(scope_names(sc)))
            )).scalars().all()
        }
        for name in clean_names:
            k = name.casefold()
            if k in existing:
                skipped += 1
                continue
            db.add(Subject(name=name, group_name=sc, emoji=emoji, teacher=""))
            existing.add(k)
            created += 1
    await db.commit()
    return {
        "status": "ok",
        "scopes": len(clean_scopes),
        "created": created,
        "skipped": skipped,
    }


@router.post("/subjects/remove-groups")
async def remove_subjects_from_groups(
    payload: MultiGroupSubjectsRemoveIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Удалить одну или несколько дисциплин из выбранных групп/потоков (или по subject_ids)."""
    from app.core.security import resolve_scope

    targets: list[Subject] = []
    seen_ids: set[int] = set()

    if payload.subject_ids:
        rows = (await db.execute(select(Subject).where(Subject.id.in_(payload.subject_ids)))).scalars().all()
        for s in rows:
            resolve_scope(user, s.group_name, write=True)
            if s.id not in seen_ids:
                seen_ids.add(s.id)
                targets.append(s)

    if payload.scopes and payload.names:
        clean_scopes = list(dict.fromkeys(resolve_scope(user, sc, write=True) for sc in payload.scopes))
        wanted = {" ".join((n or "").split()).casefold() for n in payload.names if (n or "").strip()}
        if clean_scopes and wanted:
            rows = (await db.execute(
                select(Subject).where(Subject.group_name.in_(clean_scopes))
            )).scalars().all()
            for s in rows:
                if (s.name or "").strip().casefold() in wanted and s.id not in seen_ids:
                    seen_ids.add(s.id)
                    targets.append(s)

    if not targets:
        return {"status": "ok", "deleted": 0, "blocked": []}

    deleted = 0
    blocked: list[dict] = []
    for s in targets:
        lessons_cnt, hw_cnt = await _subject_usage(db, s.id)
        if not payload.force and (lessons_cnt > 0 or hw_cnt > 0):
            blocked.append({
                "id": s.id,
                "name": s.name,
                "group_name": s.group_name,
                "lessons": lessons_cnt,
                "homeworks": hw_cnt,
            })
            continue
        await _delete_subject_row(db, s)
        deleted += 1

    await db.commit()
    return {"status": "ok", "deleted": deleted, "blocked": blocked}


@router.delete("/subjects/{subject_id}")
async def delete_subject(
    subject_id: int,
    force: bool = False,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Удалить конкретную дисциплину (по умолчанию защищает предметы с занятиями/ДЗ)."""
    from app.core.security import resolve_scope

    subj = await db.get(Subject, subject_id)
    if not subj:
        raise HTTPException(status_code=404, detail="Дисциплина не найдена")
    resolve_scope(user, subj.group_name, write=True)
    lessons_cnt, hw_cnt = await _subject_usage(db, subj.id)
    if not force and (lessons_cnt > 0 or hw_cnt > 0):
        raise HTTPException(
            status_code=409,
            detail=f"У дисциплины «{subj.name}» ({subj.group_name}) есть занятия ({lessons_cnt}) или ДЗ ({hw_cnt})",
        )
    await _delete_subject_row(db, subj)
    await db.commit()
    return {"status": "deleted", "id": subject_id}


# --- Настройки функций потоков и групп (VIP только нашему потоку и т. п.) --------------------------

class FeatureSet(BaseModel):
    scope: str                 # имя группы или shared-тег потока
    feature: str
    value: bool | None = None  # None — сбросить (наследовать от потока / по умолчанию)


async def _feature_row(db: AsyncSession, scope: str) -> dict:
    values = {}
    for name in FEATURES:
        own = (await db.execute(select(SystemSetting.value).where(SystemSetting.key == feature_key(name, scope)))).scalar_one_or_none()
        values[name] = {"enabled": await feature_enabled(db, name, scope), "own": None if own is None else own == "1"}
    return values


@router.get("/features")
async def list_features(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Что доступно каждому потоку и группе. `own` — явная настройка, `enabled` — итог с учётом наследования."""
    streams = (await db.execute(select(Stream).order_by(Stream.id))).scalars().all()
    groups = (await db.execute(select(Group).order_by(Group.id))).scalars().all()
    out = []
    for st in streams:
        out.append({
            "id": st.id, "name": st.name, "shared_tag": st.shared_tag,
            "values": await _feature_row(db, st.shared_tag),
            "groups": [
                {"name": g.name, "values": await _feature_row(db, g.name)} for g in groups if g.stream_id == st.id
            ],
        })
    return {
        "features": [
            {"name": n, "key": n, "label": f["label"], "hint": f["hint"], "code": f.get("code", f"ALLOW_{n.upper()}")}
            for n, f in FEATURES.items()
            if n != "vip"
        ],
        "streams": out,
    }


@router.put("/features")
async def put_feature(
    payload: FeatureSet,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    if payload.feature not in FEATURES:
        raise HTTPException(status_code=400, detail="Неизвестная функция")
    if payload.feature == "vip":
        raise HTTPException(status_code=410, detail="Система VIP-студентов удалена")
    if not scope_exists(payload.scope):
        raise HTTPException(status_code=400, detail="Неизвестная группа или поток")
    await set_feature(db, payload.feature, payload.scope, payload.value)
    await db.commit()
    return {"status": "ok", "values": await _feature_row(db, payload.scope)}


# --- Справочник дисциплин, карточка группы и шаблон потока -------------------------

class CatalogIn(BaseModel):
    name: str
    emoji: str = "📚"


class CatalogTeachersIn(BaseModel):
    teacher_ids: list[int] = Field(default_factory=list, max_length=200)


class SubjectAssignIn(BaseModel):
    name: str
    teacher_user_id: int | None = None


class StreamSetupIn(BaseModel):
    subjects: list[SubjectAssignIn] = Field(default_factory=list, max_length=100)


class GroupSetupIn(BaseModel):
    name: str
    stream_id: int
    students_text: str = ""
    subjects: list[SubjectAssignIn] = Field(default_factory=list, max_length=100)
    curator_id: int | None = None
    starosta_id: int | None = None
    starosta_name: str | None = None


class GroupSetupUpdateIn(BaseModel):
    students_text: str = ""
    subjects: list[SubjectAssignIn] = Field(default_factory=list, max_length=100)
    curator_id: int | None = None
    starosta_id: int | None = None
    stream_id: int | None = None


def _student_names(text: str) -> list[str]:
    return [n.strip() for n in (text or "").replace(";", "\n").splitlines() if n.strip()]


@router.get("/disciplines")
async def list_disciplines(
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import catalog_rows

    rows, seeded = await catalog_rows(db)
    if seeded:
        await db.commit()
    return {"disciplines": rows}


@router.post("/disciplines")
async def create_discipline(
    payload: CatalogIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    name = " ".join((payload.name or "").split())
    if not name or len(name) > 100:
        raise HTTPException(status_code=400, detail="Название дисциплины: 1–100 символов")
    existing = (await db.execute(select(DisciplineCatalog.name))).scalars().all()
    if any((n or "").casefold() == name.casefold() for n in existing):
        raise HTTPException(status_code=409, detail="Такая дисциплина уже есть в справочнике")
    row = DisciplineCatalog(name=name, emoji=(payload.emoji or "📚")[:10])
    db.add(row)
    await db.commit()
    return {"status": "created", "discipline": {"id": row.id, "name": row.name, "emoji": row.emoji, "teacher_ids": []}}


@router.put("/disciplines/{discipline_id}")
async def update_discipline(
    discipline_id: int,
    payload: CatalogIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(DisciplineCatalog, discipline_id)
    if not row:
        raise HTTPException(status_code=404, detail="Дисциплина не найдена")
    name = " ".join((payload.name or "").split())
    if not name or len(name) > 100:
        raise HTTPException(status_code=400, detail="Название дисциплины: 1–100 символов")
    others = (await db.execute(select(DisciplineCatalog).where(DisciplineCatalog.id != discipline_id))).scalars().all()
    if any((d.name or "").casefold() == name.casefold() for d in others):
        raise HTTPException(status_code=409, detail="Такая дисциплина уже есть в справочнике")
    old = row.name
    row.name = name
    row.emoji = (payload.emoji or row.emoji or "📚")[:10]
    # имя в уже созданных копиях не переименовываем автоматически — группы живут отдельно
    await db.commit()
    return {"status": "ok", "discipline": {"id": row.id, "name": row.name, "emoji": row.emoji}, "previous_name": old}


@router.delete("/disciplines/{discipline_id}")
async def delete_discipline(
    discipline_id: int,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(DisciplineCatalog, discipline_id)
    if not row:
        raise HTTPException(status_code=404, detail="Дисциплина не найдена")
    for link in (await db.execute(
        select(DisciplineTeacher).where(DisciplineTeacher.discipline_id == discipline_id)
    )).scalars().all():
        await db.delete(link)
    await db.delete(row)
    await db.commit()
    return {"status": "deleted", "id": discipline_id}


@router.put("/disciplines/{discipline_id}/teachers")
async def set_discipline_teachers(
    discipline_id: int,
    payload: CatalogTeachersIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(DisciplineCatalog, discipline_id)
    if not row:
        raise HTTPException(status_code=404, detail="Дисциплина не найдена")
    old = (await db.execute(
        select(DisciplineTeacher).where(DisciplineTeacher.discipline_id == discipline_id)
    )).scalars().all()
    for link in old:
        await db.delete(link)
    await db.flush()
    seen: set[int] = set()
    kept: list[int] = []
    for tid in payload.teacher_ids:
        if tid in seen:
            continue
        teacher = await db.get(User, tid)
        if not teacher:
            continue
        seen.add(tid)
        db.add(DisciplineTeacher(discipline_id=discipline_id, teacher_user_id=tid))
        kept.append(tid)
    await db.commit()
    return {"status": "ok", "teacher_ids": kept}


@router.get("/streams/{stream_id}/setup")
async def get_stream_setup(
    stream_id: int,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import stream_setup_payload

    stream = await db.get(Stream, stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Поток не найден")
    return await stream_setup_payload(db, stream)


@router.put("/streams/{stream_id}/setup")
async def put_stream_setup(
    stream_id: int,
    payload: StreamSetupIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import stream_setup_payload, sync_stream_templates_to_groups, upsert_scope_subjects

    stream = await db.get(Stream, stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Поток не найден")
    previous_rows = (
        await db.execute(select(Subject).where(Subject.group_name == stream.shared_tag))
    ).scalars().all()
    previous = {s.name.strip().casefold(): (s.teacher, s.teacher_user_id) for s in previous_rows}
    await upsert_scope_subjects(db, stream.shared_tag, [s.model_dump() for s in payload.subjects])
    copied = await sync_stream_templates_to_groups(db, stream, previous=previous)
    await db.commit()
    data = await stream_setup_payload(db, stream)
    data["copied"] = copied
    return data


@router.get("/groups/{group_name}/setup")
async def get_group_setup(
    group_name: str,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import group_setup_payload

    group = (await db.execute(select(Group).where(Group.name == group_name))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    copied = 0
    from app.services.structure import ensure_group_subject_copies

    copied = await ensure_group_subject_copies(db, group.name)
    data = await group_setup_payload(db, group)
    if copied:
        await db.commit()
    return data


@router.post("/groups/setup")
async def create_group_setup(
    payload: GroupSetupIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import (
        add_students_to_group,
        ensure_group_subject_copies,
        group_setup_payload,
        set_group_curator,
        set_group_starosta,
        upsert_scope_subjects,
        prune_group_subjects,
    )

    try:
        name = normalize_group_name(payload.name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    stream = await db.get(Stream, payload.stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail="Поток не найден")
    existing_groups = (await db.execute(select(Group.name))).scalars().all()
    if any(n.casefold() == name.casefold() for n in existing_groups):
        raise HTTPException(status_code=409, detail="Группа с таким названием уже есть")

    group = Group(name=name, stream_id=stream.id)
    db.add(group)
    await db.flush()
    await load_registry(db)
    await ensure_group_subject_copies(db, name)
    kept_subjects: list[str] = []
    if payload.subjects:
        dumped = [s.model_dump() for s in payload.subjects]
        await upsert_scope_subjects(db, name, dumped)
        kept_subjects = await prune_group_subjects(db, name, [s.name for s in payload.subjects])
    students = await add_students_to_group(db, name, _student_names(payload.students_text))
    try:
        await set_group_curator(db, name, payload.curator_id)
        starosta_id = payload.starosta_id
        if not starosta_id and payload.starosta_name:
            want = " ".join(payload.starosta_name.split()).casefold()
            rows = (await db.execute(select(User).where(User.group_name == name))).scalars().all()
            hit = next((u for u in rows if (u.full_name or "").strip().casefold() == want), None)
            starosta_id = hit.id if hit else None
        await set_group_starosta(db, name, starosta_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    data = await group_setup_payload(db, group)
    data["created_students"] = students
    data["kept_subjects"] = kept_subjects
    return data


@router.put("/groups/{group_name}/setup")
async def update_group_setup(
    group_name: str,
    payload: GroupSetupUpdateIn,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    from app.services.structure import (
        add_students_to_group,
        ensure_group_subject_copies,
        group_setup_payload,
        set_group_curator,
        set_group_starosta,
        upsert_scope_subjects,
        prune_group_subjects,
    )

    group = (await db.execute(select(Group).where(Group.name == group_name))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    if payload.stream_id and payload.stream_id != group.stream_id:
        stream = await db.get(Stream, payload.stream_id)
        if not stream:
            raise HTTPException(status_code=404, detail="Поток не найден")
        group.stream_id = stream.id
        await db.flush()
        await load_registry(db)
    await ensure_group_subject_copies(db, group.name)
    kept_subjects: list[str] = []
    if payload.subjects:
        dumped = [s.model_dump() for s in payload.subjects]
        await upsert_scope_subjects(db, group.name, dumped)
        kept_subjects = await prune_group_subjects(db, group.name, [s.name for s in payload.subjects])
    students = await add_students_to_group(db, group.name, _student_names(payload.students_text))
    try:
        await set_group_curator(db, group.name, payload.curator_id)
        await set_group_starosta(db, group.name, payload.starosta_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    data = await group_setup_payload(db, group)
    data["created_students"] = students
    data["kept_subjects"] = kept_subjects
    return data
