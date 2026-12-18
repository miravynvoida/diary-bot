"""Бета-панель для тестового бота/сервера (BETA_TEST=on). Всё скрыто за 404, если бета выключена
или вызывающий не тестировщик (админ / создатель / BETA_TESTERS) — наличие панели не раскрываем.

Намеренно использует `get_real_user` (без проверки техработ и без «войти как»): тестировщику нужна панель и во время техработ."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import beta as core_beta
from app.core.beta import is_tester
from app.core.database import get_db
from app.core.identity import is_owner
from app.core.security import get_real_user, resolve_scope
from app.models.models import User
from app.services import beta as svc

router = APIRouter(prefix="/api/beta", tags=["Beta"])


async def require_tester(user: User = Depends(get_real_user)) -> User:
    """Проверка по НАСТОЯЩЕМУ пользователю (даже когда тестировщик «вошёл как» другой человек)."""
    if not is_tester(user):
        raise HTTPException(status_code=404, detail="Not Found")
    return user


class ClockIn(BaseModel):
    shift_minutes: int | None = None
    set_time: str | None = None        # ГГГГ-ММ-ДДTЧЧ:ММ (МСК)
    today_at: str | None = None        # ЧЧММ — сегодня (по реальному календарю) в это время
    to_poll: bool = False              # «за N минут до 1-й пары» — момент рассылки опроса
    reset: bool = False
    group: str | None = None


class AsIn(BaseModel):
    user_id: int | None = None   # None → выйти из роли


class ActionIn(BaseModel):
    action: str


class SeedIn(BaseModel):
    group: str | None = None


def _wrap(fn):
    async def inner(*a, **kw):
        try:
            return await fn(*a, **kw)
        except svc.BetaError as e:
            raise HTTPException(status_code=400, detail=str(e))
    return inner


@router.get("/state")
async def beta_state(
    group: str | None = Query(default=None),
    user: User = Depends(require_tester),
    db: AsyncSession = Depends(get_db),
):
    scope = resolve_scope(user, group) if group else user.group_name
    return await svc.state(db, user, scope)


@router.post("/clock")
async def beta_clock(payload: ClockIn, user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    async def go():
        if payload.to_poll:
            group = resolve_scope(user, payload.group) if payload.group else user.group_name
            return await svc.clock_to_poll(db, group)
        if payload.today_at:
            return await svc.clock_to_today_at(db, payload.today_at)
        return await svc.set_clock(db, shift_minutes=payload.shift_minutes, set_time=payload.set_time, reset=payload.reset)
    return {"clock": await _wrap(go)()}


@router.post("/action")
async def beta_action(payload: ActionIn, user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    message = await _wrap(svc.run_action)(db, user, payload.action)
    return {"ok": True, "message": message}


@router.post("/seed")
async def beta_seed(payload: SeedIn, user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    group = resolve_scope(user, payload.group, write=True) if payload.group else user.group_name
    return await _wrap(svc.seed_demo)(db, user, group)


@router.post("/purge")
async def beta_purge(user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    return {"deleted": await _wrap(svc.purge_demo)(db)}


@router.get("/people")
async def beta_people(user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    """Кого можно «надеть»: все пользователи (студент/староста/преподаватель/админ), с полным набором ролей."""
    from app.core.roles import roles_of

    rows = (await db.execute(select(User).order_by(User.group_name, User.full_name))).scalars().all()
    as_id = core_beta.impersonated_id(user.id)
    people = []
    for u in rows:
        roles = sorted(await roles_of(db, u))
        people.append({
            "id": u.id,
            "name": u.full_name,
            "role": u.role,
            "roles": roles,
            "group": u.group_name or "",
            "owner": is_owner(u),
            "has_tg": bool(u.tg_id),
            "me": u.id == user.id,
        })
    return {"as_user_id": as_id, "people": people}


@router.post("/as")
async def beta_as(payload: AsIn, user: User = Depends(require_tester), db: AsyncSession = Depends(get_db)):
    """«Войти как» пользователь (или выйти, если user_id пуст). Действует и в боте, и в Mini App, до рестарта."""
    if payload.user_id is not None:
        target = await db.get(User, payload.user_id)
        if not target:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        core_beta.set_impersonation(user.id, target.id)
        return {"as_user": {"id": target.id, "name": target.full_name, "role": target.role, "group": target.group_name}}
    core_beta.set_impersonation(user.id, None)
    return {"as_user": None}
