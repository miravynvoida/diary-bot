import json
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.security import (
    get_current_user, require_roles, verify_group_access, resolve_scope,
    require_subject_in_scope, is_group_starosta,
)
from app.core.groups import scope_names, is_global_admin
from app.core.config import PAIR_SLOTS
from app.core.features import vip_access, vip_enabled_for, feature_enabled
from app.models.models import User, Homework, HomeworkDone, Subject
from app.services.homework_utils import archive_expired_homework, due_human, is_iso_due
from app.services.file_store import save_upload
from app.services.schedule_utils import now as su_now

router = APIRouter(prefix="/api/homework", tags=["Homework"])

_MAX_PAIR = max(PAIR_SLOTS)


def _deny_starosta_hw(user: User) -> None:
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="Домашние задания публикуют преподаватели")


def _normalize_files(raw) -> list[dict]:
    """Единый вид вложений: type/name/url/storage_id/file_id (url всегда для локального стора)."""
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return []
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for f in raw:
        if not isinstance(f, dict):
            continue
        sid = f.get("storage_id") or f.get("storage_file_id")
        try:
            sid_i = int(sid) if sid is not None else None
        except (TypeError, ValueError):
            sid_i = None
        url = (f.get("url") or "").strip() or None
        if sid_i and not url:
            url = f"/api/files/{sid_i}"
        item = {
            "type": (f.get("type") or "document"),
            "name": f.get("name") or "файл",
            "url": url,
            "file_id": f.get("file_id") or None,
            "storage_id": sid_i,
            "size": f.get("size"),
        }
        # пустые дескрипторы не отдаём
        if not item["file_id"] and not item["storage_id"] and not item["url"]:
            continue
        out.append(item)
    return out


def _hw_to_dict(hw: Homework, subj: Subject, user: User, done_ids: set, viewed_ids: set, *, vip_on: bool = True) -> dict:
    """Сериализация ДЗ для смоук-тестов и внутренней проверки VIP-скрытия ГДЗ."""
    is_staff = user.role in ("admin", "starosta") or is_global_admin(user)
    vip_ok = bool(user.is_vip or is_staff)
    has_solution = bool(hw.solution_text) and (vip_on or is_staff)
    if vip_ok or is_staff:
        solution, locked = hw.solution_text, False
    else:
        solution, locked = None, bool(hw.solution_text) and vip_on
    return {
        "id": hw.id,
        "subject_id": subj.id,
        "subject_name": subj.name,
        "group_name": hw.group_name,
        "title": hw.title,
        "task_text": hw.task_text,
        "solution_text": solution,
        "has_vip_solution": has_solution,
        "is_solution_locked": locked,
        "due_date": hw.due_date,
        "archived": hw.archived,
        "is_done": hw.id in done_ids,
        "is_new": hw.id not in viewed_ids,
    }


class HomeworkCreate(BaseModel):
    subject_id: int
    title: str
    task_text: str
    solution_text: str | None = None # VIP ГДЗ
    due_date: str | None = None      # YYYY-MM-DD (выбор пары из списка) или произвольный текст (старый формат)
    due_pair: int | None = None      # номер пары, к которой задано
    due_type: str | None = None
    explanation: str | None = None
    group_name: str = "all" # конкретная группа или "all" = все группы СВОЕГО потока
    files: list[dict] = []
    is_ai_solved: bool = False # Решено нейросетью AI (Gemini solver reserve)

class HomeworkDoneToggle(BaseModel):
    done: bool

@router.get("")
async def get_homework(
    group: str | None = Query(default=None),
    archived: bool = Query(default=False, description="true — архив (пара прошла или убрано вручную)"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)
    await archive_expired_homework(db)  # пара прошла → ДЗ уходит в архив

    # Выбираем ДЗ для целевой группы или общие для её потока
    stmt = (
        select(Homework, Subject)
        .join(Subject, Homework.subject_id == Subject.id)
        .where(
            Homework.archived == archived,
            Homework.group_name.in_(scope_names(target_group))
        )
        .order_by(Homework.id.desc())
    )
    res = await db.execute(stmt)
    records = res.all()

    # Проверяем выполненные пользователем ДЗ
    done_res = await db.execute(select(HomeworkDone.homework_id).where(HomeworkDone.student_id == user.id))
    done_ids = set(done_res.scalars().all())

    vip_ok = await vip_access(db, user)
    vip_on = await vip_enabled_for(db, user)
    is_staff = user.role in ("admin", "starosta") or is_global_admin(user)

    items = []
    for hw, subj in records:
        files_list = _normalize_files(hw.files)

        is_done = hw.id in done_ids

        # VIP логика: решенная домашка доступна только VIP-студентам и администрации
        # Если у группы VIP выключен — ГДЗ не существует вовсе (ни текста, ни замочка)
        # Староста/админ всегда видят текст (чтобы править), даже если флаг vip выключен
        has_solution = bool(hw.solution_text) and (vip_on or is_staff)
        if vip_ok or is_staff:
            solution = hw.solution_text
            is_solution_locked = False
        else:
            solution = None
            is_solution_locked = bool(hw.solution_text) and vip_on

        items.append({
            "id": hw.id,
            "subject_id": subj.id,
            "subject_name": subj.name,
            "subject_emoji": subj.emoji,
            "group_name": hw.group_name,
            "title": hw.title,
            "task_text": hw.task_text,
            "solution_text": solution,
            "has_vip_solution": has_solution,
            "is_solution_locked": is_solution_locked,
            "due_date": hw.due_date,
            "due_pair": hw.due_pair,
            "due_label": due_human(hw),
            "due_type": hw.due_type,
            "archived": hw.archived,
            "archived_at": hw.archived_at,
            "explanation": hw.explanation,
            "files": files_list,
            "published_at": hw.published_at,
            "is_ai_solved": hw.is_ai_solved,
            "is_done": is_done
        })

    return {
        "group_name": target_group,
        "is_vip": vip_ok,
        "archived": archived,
        "items": items
    }

@router.post("/{hw_id}/done")
async def toggle_homework_done(
    hw_id: int,
    payload: HomeworkDoneToggle,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    hw = (await db.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
    if not hw or not verify_group_access(user, hw.group_name):
        raise HTTPException(status_code=404, detail="ДЗ не найдено")

    res = await db.execute(
        select(HomeworkDone).where(HomeworkDone.student_id == user.id, HomeworkDone.homework_id == hw_id)
    )
    existing = res.scalar_one_or_none()

    if payload.done:
        if not existing:
            db.add(HomeworkDone(student_id=user.id, homework_id=hw_id))
    else:
        if existing:
            await db.delete(existing)

    await db.commit()
    return {"status": "ok", "done": payload.done}


@router.post("/{hw_id}/send-files")
async def send_homework_files_to_bot(
    hw_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Прислать вложения ДЗ в Telegram-чат пользователя (для file_id и storage_id)."""
    from app.bot.loader import bot
    from app.services.tg_files import send_files, parse_files

    hw = (await db.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
    if not hw or not verify_group_access(user, hw.group_name):
        raise HTTPException(status_code=404, detail="ДЗ не найдено")
    if not user.tg_id:
        raise HTTPException(status_code=400, detail="Аккаунт не привязан к Telegram")
    if not parse_files(hw.files):
        raise HTTPException(status_code=400, detail="У задания нет вложений")
    try:
        n = await send_files(bot, user.tg_id, hw.files)
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Не удалось отправить файлы (нажмите /start в боте и повторите)",
        )
    if n <= 0:
        raise HTTPException(status_code=500, detail="Файлы не удалось отправить")
    return {"status": "sent", "count": n}


@router.post("/upload-file")
async def upload_homework_file(
    group_name: str = Form("all"),
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Фото/файл ДЗ с сайта → локальный стор; дескриптор кладут в HomeworkCreate.files."""
    _deny_starosta_hw(user)
    target = resolve_scope(user, group_name, write=True)
    if not file.filename:
        raise HTTPException(status_code=400, detail="Нет файла")
    stored = await save_upload(db, file, uploaded_by=user.id, group_name=target)
    await db.commit()
    mime = stored.mime or ""
    ftype = "photo" if mime.startswith("image/") else "document"
    return {
        "type": ftype,
        "name": stored.original_name,
        "storage_id": stored.id,
        "url": f"/api/files/{stored.id}",
        "size": stored.size,
    }


@router.post("")
async def create_homework(
    data: HomeworkCreate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_hw(user)
    target_group = resolve_scope(user, data.group_name, write=True)
    await require_subject_in_scope(db, data.subject_id, target_group)

    solution_text = data.solution_text
    if solution_text and not (is_global_admin(user) or await feature_enabled(db, "vip", target_group)):
        raise HTTPException(status_code=403, detail="VIP/ГДЗ выключены для этой группы")
    if data.due_pair is not None and not (1 <= data.due_pair <= _MAX_PAIR):
        raise HTTPException(status_code=422, detail=f"due_pair: номер пары 1–{_MAX_PAIR}")
    if data.due_pair is not None and not is_iso_due(data.due_date):
        raise HTTPException(status_code=422, detail="Для привязки к паре нужна дата YYYY-MM-DD")

    now_str = su_now().strftime("%d.%m.%y %H:%M")
    hw = Homework(
        subject_id=data.subject_id,
        group_name=target_group,
        title=data.title,
        task_text=data.task_text,
        solution_text=solution_text,
        due_date=data.due_date,
        due_pair=data.due_pair,
        due_type=data.due_type,
        explanation=data.explanation,
        files=json.dumps(data.files, ensure_ascii=False),
        published_at=now_str,
        created_by=user.tg_id,
        is_ai_solved=data.is_ai_solved
    )
    db.add(hw)
    await db.commit()
    return {"status": "created", "id": hw.id}


@router.put("/{hw_id}")
async def update_homework(
    hw_id: int,
    data: HomeworkCreate,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Править ДЗ и прикрепить/обновить VIP-решение."""
    _deny_starosta_hw(user)
    hw = (await db.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
    if not hw:
        raise HTTPException(status_code=404, detail="ДЗ не найдено")
    if not verify_group_access(user, hw.group_name):
        raise HTTPException(status_code=403, detail="Нельзя править ДЗ чужой группы")

    target_group = resolve_scope(user, data.group_name, write=True)
    await require_subject_in_scope(db, data.subject_id, target_group)

    solution_text = data.solution_text
    if solution_text and not (is_global_admin(user) or await feature_enabled(db, "vip", target_group)):
        raise HTTPException(status_code=403, detail="VIP/ГДЗ выключены для этой группы")
    if data.due_pair is not None and not (1 <= data.due_pair <= _MAX_PAIR):
        raise HTTPException(status_code=422, detail=f"due_pair: номер пары 1–{_MAX_PAIR}")
    if data.due_pair is not None and not is_iso_due(data.due_date):
        raise HTTPException(status_code=422, detail="Для привязки к паре нужна дата YYYY-MM-DD")

    hw.subject_id = data.subject_id
    hw.group_name = target_group
    hw.title = data.title
    hw.task_text = data.task_text
    hw.solution_text = solution_text
    hw.due_date = data.due_date
    hw.due_pair = data.due_pair
    hw.due_type = data.due_type
    hw.explanation = data.explanation
    hw.files = json.dumps(data.files, ensure_ascii=False)
    hw.is_ai_solved = data.is_ai_solved
    await db.commit()
    return {"status": "updated", "id": hw.id}


@router.delete("/{hw_id}")
async def delete_homework(
    hw_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    _deny_starosta_hw(user)
    hw = (await db.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
    if not hw:
        raise HTTPException(status_code=404, detail="ДЗ не найдено")

    if not verify_group_access(user, hw.group_name):
        raise HTTPException(status_code=403, detail="Нельзя удалять ДЗ чужой группы")

    await db.delete(hw)
    await db.commit()
    return {"status": "deleted"}


@router.post("/{hw_id}/archive")
async def archive_homework(
    hw_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    return await _set_archived(db, user, hw_id, True)


@router.post("/{hw_id}/restore")
async def restore_homework(
    hw_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    return await _set_archived(db, user, hw_id, False)


async def _set_archived(db: AsyncSession, user: User, hw_id: int, value: bool):
    _deny_starosta_hw(user)
    hw = (await db.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
    if not hw or not verify_group_access(user, hw.group_name):
        raise HTTPException(status_code=404, detail="ДЗ не найдено")
    hw.archived = value
    hw.archived_at = su_now().strftime("%d.%m.%y %H:%M") if value else None
    if not value and is_iso_due(hw.due_date):
        # Восстановленное задание с прошедшим сроком сразу снова ушло бы в архив — снимаем срок
        hw.due_date, hw.due_pair = None, None
    await db.commit()
    return {"status": "archived" if value else "restored", "id": hw.id}
