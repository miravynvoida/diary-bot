import json
import secrets
import string

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from aiogram.types import BufferedInputFile, FSInputFile

from app.core.database import get_db
from app.core.security import (
    get_current_user, require_roles, is_group_starosta,
)
from app.core.groups import is_global_admin
from app.core.config import ADMIN_TG_ID
from app.models.models import User, SubjectMaterial, Subject, StoredFile
from app.bot.loader import bot
from app.services.file_store import (
    save_upload,
    delete_file,
    materialize_path,
    content_available,
    TG_OPTIONAL_MAX,
)

router = APIRouter(prefix="/api/materials", tags=["Materials"])

_WRITE_ROLES = ["admin", "starosta", "teacher"]


def _deny_starosta_materials(user: User) -> None:
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Староста не загружает материалы в библиотеку")


def _parse_tags(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip()[:40] for t in raw if str(t).strip()][:20]
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                return _parse_tags(json.loads(s))
            except Exception:
                pass
        return [x.strip()[:40] for x in s.replace(";", ",").split(",") if x.strip()][:20]
    return []


def _tags_list(m: SubjectMaterial) -> list[str]:
    try:
        return _parse_tags(getattr(m, "tags", None) or "[]")
    except Exception:
        return []


def _parse_courses(raw) -> list[int]:
    if raw is None:
        return []
    if isinstance(raw, list):
        out = []
        for x in raw:
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if 1 <= n <= 4 and n not in out:
                out.append(n)
        return out[:4]
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                return _parse_courses(json.loads(s))
            except Exception:
                return []
        out = []
        for part in s.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                n = int(part)
            except ValueError:
                continue
            if 1 <= n <= 4 and n not in out:
                out.append(n)
        return out[:4]
    return []


def _courses_list(m: SubjectMaterial) -> list[int]:
    return _parse_courses(getattr(m, "courses", None) or "[]")


class MaterialJSONCreate(BaseModel):
    subject_id: int
    title: str
    description: str | None = None
    url: str | None = None
    author_name: str
    year: int | None = Field(default=None, ge=1950, le=2100)
    courses: list[int] = Field(default_factory=list)


def _files_count(m: SubjectMaterial) -> int:
    from app.services.tg_files import parse_files
    return len(parse_files(getattr(m, "files", None)))


def _has_file(m: SubjectMaterial) -> bool:
    return bool(m.file_id or m.storage_file_id or _files_count(m))


def _download_url(m: SubjectMaterial) -> str | None:
    if m.storage_file_id:
        return f"/api/files/{m.storage_file_id}"
    # Вложения из бота после бэкфилла живут в files[].storage_id
    from app.services.tg_files import parse_files
    for f in parse_files(getattr(m, "files", None)):
        sid = f.get("storage_id") or f.get("storage_file_id")
        try:
            if sid is not None:
                return f"/api/files/{int(sid)}"
        except (TypeError, ValueError):
            continue
    return m.url


def _new_catalog_code() -> str:
    """Только цифры (8 знаков), без букв."""
    return "".join(secrets.choice(string.digits) for _ in range(8))


def _format_size(n: int | None) -> str | None:
    if n is None or n < 0:
        return None
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} КБ"
    return f"{n / (1024 * 1024):.1f} МБ"


async def _file_size_map(db: AsyncSession, mats: list[SubjectMaterial]) -> dict[int, int]:
    ids = {m.storage_file_id for m in mats if m.storage_file_id}
    if not ids:
        return {}
    rows = (await db.execute(select(StoredFile.id, StoredFile.size).where(StoredFile.id.in_(ids)))).all()
    return {int(i): int(sz or 0) for i, sz in rows}


def _serialize_material(
    m: SubjectMaterial,
    s: Subject,
    *,
    author: str | None = None,
    file_size: int | None = None,
) -> dict:
    code = (getattr(m, "catalog_code", None) or "").strip() or None
    if not code and m.id:
        code = f"{m.id:08d}"
    return {
        "id": m.id,
        "subject_id": m.subject_id,
        "subject_name": s.name,
        "subject_emoji": s.emoji,
        "title": m.title,
        "description": m.description,
        "url": _download_url(m),
        "has_file": _has_file(m),
        "storage_file_id": m.storage_file_id,
        "file_size": _format_size(file_size),
        "file_size_bytes": file_size,
        "is_vip_only": False,
        "is_locked": False,
        "group_name": m.group_name,
        "uploaded_by": m.uploaded_by,
        "author_name": (getattr(m, "author_name", None) or author or "") or None,
        "tags": _tags_list(m),
        "courses": _courses_list(m),
        "year": getattr(m, "year", None),
        "catalog_code": code,
    }


async def _authors_map(db: AsyncSession, rows: list) -> dict[int, str]:
    ids = {m.uploaded_by for m, _ in rows if m.uploaded_by}
    if not ids:
        return {}
    users = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {u.id: u.full_name for u in users}


# Единая электронная библиотека — без изоляции по группам/потокам
_LIBRARY_SCOPE = "all"


@router.get("")
async def get_all_materials(
    subject_id: int | None = Query(default=None),
    course: int | None = Query(default=None, ge=1, le=4),
    author_id: int | None = Query(default=None),
    q: str | None = Query(default=None),
    group: str | None = Query(default=None),  # ignored — каталог общий
    tag: str | None = Query(default=None),  # legacy ignored
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(SubjectMaterial, Subject).join(Subject, SubjectMaterial.subject_id == Subject.id)
    if subject_id:
        stmt = stmt.where(SubjectMaterial.subject_id == subject_id)
    if author_id:
        stmt = stmt.where(SubjectMaterial.uploaded_by == author_id)

    rows = (await db.execute(stmt)).all()
    authors = await _authors_map(db, rows)
    sizes = await _file_size_map(db, [m for m, _ in rows])
    needle = (q or "").strip().casefold()

    result = []
    for m, s in rows:
        courses = _courses_list(m)
        if course is not None and course not in courses:
            continue
        if needle:
            author = (getattr(m, "author_name", None) or authors.get(m.uploaded_by) or "")
            code = (getattr(m, "catalog_code", None) or f"{m.id:08d}").casefold()
            blob = (
                f"{m.title or ''} {m.description or ''} {s.name or ''} {author} "
                f"{code} {m.id} {' '.join(str(c) for c in courses)}"
            ).casefold()
            if needle not in blob and needle != code and needle != str(m.id):
                continue
        result.append(
            _serialize_material(
                m, s,
                author=authors.get(m.uploaded_by),
                file_size=sizes.get(m.storage_file_id) if m.storage_file_id else None,
            )
        )
    return result


@router.get("/search")
async def search_materials(
    q: str = Query(..., min_length=1),
    course: int | None = Query(default=None, ge=1, le=4),
    subject_id: int | None = Query(default=None),
    author_id: int | None = Query(default=None),
    group: str | None = Query(default=None),  # ignored
    tag: str | None = Query(default=None),  # ignored
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Поиск по названию / описанию / дисциплине / автору."""
    items = await get_all_materials(
        subject_id=subject_id, course=course, author_id=author_id,
        q=q, group=group, tag=tag, user=user, db=db,
    )
    return {"query": q, "count": len(items), "items": items}


async def _require_subject(db: AsyncSession, subject_id: int) -> Subject:
    subject = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    if not subject:
        raise HTTPException(status_code=404, detail="Дисциплина не найдена")
    return subject


@router.post("")
async def create_material_json(
    payload: MaterialJSONCreate,
    user: User = Depends(require_roles(_WRITE_ROLES)),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_materials(user)
    await _require_subject(db, payload.subject_id)
    author = (payload.author_name or "").strip()
    if not author:
        raise HTTPException(status_code=422, detail="Укажите автора учебника")
    courses = _parse_courses(payload.courses)
    if not courses:
        raise HTTPException(status_code=422, detail="Выберите хотя бы один курс (1–4)")
    mat = SubjectMaterial(
        subject_id=payload.subject_id,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        url=payload.url.strip() if payload.url else None,
        is_vip_only=False,
        group_name=_LIBRARY_SCOPE,
        uploaded_by=user.id,
        tags="[]",
        author_name=author[:100],
        year=payload.year,
        courses=json.dumps(courses, ensure_ascii=False),
        catalog_code=_new_catalog_code(),
    )
    db.add(mat)
    await db.commit()
    return {"status": "created", "id": mat.id, "catalog_code": mat.catalog_code}


@router.get("/{subject_id}")
async def get_subject_materials(
    subject_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    materials = (
        await db.execute(select(SubjectMaterial).where(SubjectMaterial.subject_id == subject_id))
    ).scalars().all()
    return [
        {
            "id": m.id,
            "title": m.title,
            "description": m.description,
            "url": _download_url(m),
            "is_locked": False,
            "has_file": _has_file(m),
            "storage_file_id": m.storage_file_id,
            "author_name": getattr(m, "author_name", None) or None,
            "courses": _courses_list(m),
            "year": getattr(m, "year", None),
            "catalog_code": getattr(m, "catalog_code", None),
        }
        for m in materials
    ]


@router.post("/upload")
async def upload_material(
    subject_id: int = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    url: str = Form(""),
    author_name: str = Form(...),
    year: str = Form(""),
    courses: str = Form(""),
    file: UploadFile | None = File(None),
    # legacy / ignored
    is_vip_only: bool = Form(False),
    group_name: str = Form("all"),
    tags: str = Form(""),
    user: User = Depends(require_roles(_WRITE_ROLES)),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_materials(user)
    await _require_subject(db, subject_id)

    author = (author_name or "").strip()
    if not author:
        raise HTTPException(status_code=422, detail="Укажите автора учебника")
    course_list = _parse_courses(courses)
    if not course_list:
        raise HTTPException(status_code=422, detail="Выберите хотя бы один курс (1–4)")

    year_val: int | None = None
    if (year or "").strip():
        try:
            year_val = int(str(year).strip())
        except ValueError as e:
            raise HTTPException(status_code=422, detail="Год должен быть числом") from e
        if year_val < 1950 or year_val > 2100:
            raise HTTPException(status_code=422, detail="Год вне допустимого диапазона")

    file_id = None
    storage_file_id = None
    out_url = url.strip() if url else ""

    if file and file.filename:
        stored = await save_upload(db, file, uploaded_by=user.id, group_name=_LIBRARY_SCOPE)
        storage_file_id = stored.id
        if stored.size <= TG_OPTIONAL_MAX and ADMIN_TG_ID:
            tmp = None
            try:
                path, is_temp = await materialize_path(stored)
                if is_temp:
                    tmp = path
                msg = await bot.send_document(
                    chat_id=ADMIN_TG_ID,
                    document=FSInputFile(str(path), filename=stored.original_name),
                    caption=f"Загрузка в базу: {title}",
                )
                if msg.document:
                    file_id = msg.document.file_id
                    stored.tg_file_id = file_id
            except Exception:
                pass
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass

    if not storage_file_id and not file_id and not out_url:
        raise HTTPException(status_code=400, detail="Нужно прикрепить файл или указать ссылку")

    mat = SubjectMaterial(
        subject_id=subject_id,
        title=title.strip(),
        description=description.strip() if description else None,
        url=out_url or None,
        file_id=file_id,
        storage_file_id=storage_file_id,
        is_vip_only=False,
        group_name=_LIBRARY_SCOPE,
        uploaded_by=user.id,
        tags="[]",
        author_name=author[:100],
        year=year_val,
        courses=json.dumps(course_list, ensure_ascii=False),
        catalog_code=_new_catalog_code(),
    )
    db.add(mat)
    await db.commit()
    return {
        "status": "created",
        "id": mat.id,
        "storage_file_id": storage_file_id,
        "catalog_code": mat.catalog_code,
    }


@router.post("/{mat_id}/send")
async def send_material_to_student(
    mat_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    mat = (await db.execute(select(SubjectMaterial).where(SubjectMaterial.id == mat_id))).scalar_one_or_none()
    if not mat:
        raise HTTPException(status_code=404, detail="Материал не найден")
    try:
        text = f"📚 <b>{mat.title}</b>"
        if mat.description:
            text += f"\n\n<i>{mat.description}</i>"
        if mat.url and not mat.file_id and not mat.storage_file_id:
            from app.services.notify import notify_user
            delivered = await notify_user(
                user, f'{text}\n\n📎 <a href="{mat.url}">Скачать по ссылке</a>',
            )
            if not delivered:
                raise HTTPException(status_code=400, detail="Нет привязанного мессенджера для доставки")
        elif not user.tg_id:
            raise HTTPException(
                status_code=400,
                detail="Файл материала пока уходит только в Telegram — привяжите Telegram или откройте в дневнике",
            )
        elif mat.file_id:
            # Старый путь / кэш TG
            await bot.send_document(chat_id=user.tg_id, document=mat.file_id, caption=text)
        elif mat.storage_file_id:
            stored = (await db.execute(select(StoredFile).where(StoredFile.id == mat.storage_file_id))).scalar_one_or_none()
            if not stored or not content_available(stored):
                raise HTTPException(status_code=404, detail="Файл отсутствует")
            tmp = None
            try:
                path, is_temp = await materialize_path(stored)
                if is_temp:
                    tmp = path
                await bot.send_document(
                    chat_id=user.tg_id,
                    document=FSInputFile(str(path), filename=stored.original_name),
                    caption=text,
                )
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
        else:
            raise HTTPException(status_code=400, detail="У материала нет файла")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Не удалось отправить файл в бот (возможно, вы не нажали /start в боте).",
        )

    return {"status": "sent"}


@router.delete("/{mat_id}")
async def delete_material(
    mat_id: int,
    user: User = Depends(require_roles(_WRITE_ROLES)),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_materials(user)
    res = await db.execute(select(SubjectMaterial).where(SubjectMaterial.id == mat_id))
    mat = res.scalar_one_or_none()
    if not mat:
        return {"status": "deleted"}
    if user.role == "teacher" and mat.uploaded_by != user.id and not is_global_admin(user):
        raise HTTPException(status_code=403, detail="Можно удалять только свои материалы")
    if mat.storage_file_id:
        stored = (await db.execute(select(StoredFile).where(StoredFile.id == mat.storage_file_id))).scalar_one_or_none()
        if stored:
            delete_file(stored)
            await db.delete(stored)
    await db.delete(mat)
    await db.commit()
    return {"status": "deleted"}
