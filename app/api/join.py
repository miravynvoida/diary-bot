"""Вход по ссылке-приглашению: ссылка и режим группы, заявки на подтверждение (староста / админ)."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import identity
from app.core.config import BOT_TOKEN_VALID, WEB_LOGIN_ENABLED
from app.core.database import get_db
from app.core.groups import group_exists
from app.core.security import get_current_user, resolve_scope
from app.models.models import JoinRequest, User
from app.services import join as joinsvc

router = APIRouter(prefix="/api/join", tags=["Join"])
logger = logging.getLogger(__name__)


def _group(user: User, requested: str | None) -> str:
    target = resolve_scope(user, requested, write=True)
    if not group_exists(target):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")
    return target


async def _require_join_staff(db: AsyncSession, user: User, group_name: str) -> None:
    if not await joinsvc.can_decide_join(db, user, group_name):
        raise HTTPException(status_code=403, detail="Недостаточно прав, чтобы решать заявки этой группы")


async def _invite_bundle(token: str | None) -> dict:
    return {
        "link": joinsvc.page_invite_link(token),
        "telegram_link": await joinsvc.telegram_invite_link(token),
        "max_link": joinsvc.max_invite_link(token),
    }


class SettingsIn(BaseModel):
    group: str | None = None
    mode: str | None = None       # off | approve | auto
    rotate: bool = False          # перевыпустить ссылку (старая перестаёт работать)


async def _request_dto(db: AsyncSession, r: JoinRequest) -> dict:
    target = await db.get(User, r.user_id) if r.user_id else None
    return {
        "id": r.id, "group_name": r.group_name, "status": r.status,
        "name": joinsvc.request_title(r, target), "typed": bool(not r.user_id),
        "tg_name": r.tg_name,
        "provider": getattr(r, "provider", None) or "telegram",
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/invite/{token}")
async def public_invite(token: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Публично: карточка приглашения для страницы /join/{token} (без roster/ФИО)."""
    ip = request.client.host if request.client else "?"
    key = f"invite:{ip}"
    if joinsvc.bad_token_limiter.blocked(key):
        raise HTTPException(status_code=429, detail="Слишком много попыток. Подождите немного.")
    group = await joinsvc.group_by_token(db, token)
    if group is None or group.join_mode == "off":
        joinsvc.bad_token_limiter.record(key)
        raise HTTPException(status_code=404, detail="Ссылка недействительна или вход по ней отключён")
    links = await _invite_bundle(group.invite_token)
    return {
        "group_name": group.name,
        "mode": group.join_mode,
        "page_link": links["link"],
        "telegram_link": links["telegram_link"],
        "max_link": links["max_link"],
        "web_login": WEB_LOGIN_ENABLED,
        "max_enabled": identity.max_enabled(),
        "telegram_enabled": BOT_TOKEN_VALID or bool(await joinsvc.bot_username()),
    }


@router.get("/overview")
async def overview(
    group: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target = _group(user, group)
    await _require_join_staff(db, user, target)
    g = await joinsvc.ensure_invite(db, target)
    pending = (await db.execute(select(JoinRequest).where(
        JoinRequest.group_name == target, JoinRequest.status == "pending",
    ).order_by(JoinRequest.id))).scalars().all()
    free = await joinsvc.roster(db, target)
    links = await _invite_bundle(g.invite_token)
    return {
        "group_name": target, "mode": g.join_mode,
        "link": links["link"],
        "telegram_link": links["telegram_link"],
        "max_link": links["max_link"],
        "has_token": bool(g.invite_token), "bot_username": await joinsvc.bot_username(),
        "free_slots": len(free), "requests": [await _request_dto(db, r) for r in pending],
    }


@router.post("/settings")
async def update_settings(
    payload: SettingsIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target = _group(user, payload.group)
    await _require_join_staff(db, user, target)
    if payload.mode is not None and payload.mode not in joinsvc.JOIN_MODES:
        raise HTTPException(status_code=400, detail="Режим: off, approve или auto")
    g = await joinsvc.ensure_invite(db, target, rotate=payload.rotate)
    if payload.mode is not None:
        g.join_mode = payload.mode
        await db.commit()
    links = await _invite_bundle(g.invite_token)
    return {"status": "ok", "mode": g.join_mode, **links}


async def _decide(db: AsyncSession, user: User, req_id: int, approve: bool) -> dict:
    try:
        if approve:
            req, student = await joinsvc.approve_request(db, req_id, user)
            if getattr(req, "provider", "telegram") == "max":
                notice = f"✅ Заявка подтверждена: ты в группе «{req.group_name}». Открой дневник."
            else:
                notice = f"✅ Заявка подтверждена: ты в группе «{req.group_name}». Нажми /start."
        else:
            req = await joinsvc.reject_request(db, req_id, user)
            notice = "😔 Заявку на вход отклонили. Уточни у старосты."
    except joinsvc.JoinError as e:
        raise HTTPException(status_code=409, detail=str(e))
    await joinsvc.notify_applicant(req, notice)
    return {"status": req.status}


@router.post("/requests/{req_id}/approve")
async def approve(req_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _decide(db, user, req_id, True)


@router.post("/requests/{req_id}/reject")
async def reject(req_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _decide(db, user, req_id, False)
