"""Campus tools: аудитории, свободные кабинеты, поиск преподавателя, неделя группы."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.groups import can_access_scope, group_exists, is_global_admin
from app.core.security import get_current_user, resolve_scope
from app.models.models import User
from app.services import campus_schedule as campus
from app.services import schedule_utils as su

router = APIRouter(prefix="/api/campus", tags=["Campus"])


def _stream(user: User, group: str | None) -> int:
    try:
        return campus.resolve_user_stream_id(user, group)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/rooms")
async def list_rooms(
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sid = _stream(user, group)
    rooms = await campus.rooms_catalog(db, sid)
    return {"stream_id": sid, "rooms": rooms, "count": len(rooms)}


@router.get("/rooms/search")
async def search_rooms(
    q: str = Query(..., min_length=1),
    week: int | None = Query(default=None),
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sid = _stream(user, group)
    items = await campus.find_by_room(db, q, sid, week=week)
    return {"query": q, "count": len(items), "items": items}


@router.get("/rooms/free")
async def free_rooms(
    date: str | None = Query(default=None, description="YYYY-MM-DD"),
    pair: int = Query(..., ge=1, le=7),
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sid = _stream(user, group)
    day = date or su.today_iso()
    try:
        su.parse_iso(day)
    except Exception as e:
        raise HTTPException(status_code=400, detail="Дата: YYYY-MM-DD") from e
    payload = await campus.free_rooms(db, day, pair, sid)
    payload["text"] = campus.free_rooms_text(payload)
    return payload


@router.get("/teachers/search")
async def search_teachers(
    q: str = Query(..., min_length=2),
    week: int | None = Query(default=None, ge=1, le=52),
    days: int | None = Query(default=None, ge=1, le=60),
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sid = _stream(user, group)
    items = await campus.find_by_teacher(
        db, q, sid, week=week, days_ahead=None if week is not None else days
    )
    return {"query": q, "count": len(items), "items": items}


@router.get("/teachers/me/week")
async def my_teacher_week(
    week: int | None = Query(default=None, ge=1, le=52),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Расписание текущего преподавателя по всем его группам."""
    from app.core.groups import is_global_admin
    from app.core.roles import has_any_role

    allowed = is_global_admin(user) or await has_any_role(
        db, user, ["teacher", "curator", "uch_otdel", "director", "founder", "admin"]
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Раздел только для преподавателей")
    wn = week if week is not None else await su.get_current_academic_week(db)
    return await campus.teacher_week_schedule(db, user, wn)


@router.get("/groups/{group_name}/week")
async def group_week(
    group_name: str,
    week: int | None = Query(default=None, ge=1, le=52),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target = resolve_scope(user, group_name)
    if not group_exists(target) and not is_global_admin(user):
        # resolve_scope мог оставить shared tag — для недели нужна конкретная группа
        raise HTTPException(status_code=400, detail="Укажите конкретную группу")
    if not group_exists(target):
        raise HTTPException(status_code=400, detail="Неизвестная группа")
    if not can_access_scope(user, target):
        raise HTTPException(status_code=403, detail="Нет доступа к группе")
    wn = week if week is not None else await su.get_current_academic_week(db)
    return await campus.group_week_schedule(db, target, wn)
