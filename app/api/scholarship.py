"""Уровни стипендии (0–3): считаются по оценкам, см. app/services/scholarship.py."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.features import feature_enabled
from app.core.security import get_current_user, require_roles, resolve_scope
from app.models.models import User
from app.services.scholarship import LEVEL_LABELS, scholarship_for_group, scholarship_for_user

router = APIRouter(prefix="/api/scholarship", tags=["Scholarship"])


@router.get("")
async def my_scholarship(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not await feature_enabled(db, "scholarship", user.group_name):
        return {"enabled": False}
    return {"enabled": True, "levels": LEVEL_LABELS, **await scholarship_for_user(db, user)}


@router.get("/group")
async def group_scholarship(
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta", "teacher"])),
    db: AsyncSession = Depends(get_db),
):
    target = resolve_scope(user, group)
    if not await feature_enabled(db, "scholarship", target):
        raise HTTPException(status_code=403, detail="Уровни стипендии выключены для этой группы")
    items = await scholarship_for_group(db, target)
    distribution = {str(level): sum(1 for i in items if i["level"] == level) for level in LEVEL_LABELS}
    return {"enabled": True, "group_name": target, "levels": LEVEL_LABELS, "distribution": distribution, "items": items}
