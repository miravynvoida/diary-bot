"""Режим техработ: чтение настроек и серверная проверка доступа.

Раньше техработы проверялись только на фронте — API отдавал данные студентам как обычно.
Теперь `enforce_maintenance` вызывается из `get_current_user` (security.py) и режет запросы
студентов с HTTP 503 / ERR_MAINTENANCE_ACTIVE. Логика совпадает с фронтом
(new-site/src/utils/portalHelpers.ts): админ и преподаватель всегда работают в обход.
"""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import ADMIN_IDS
from app.core.errors import AppError, ErrorCode
from app.models.models import SystemSetting, User
from app.services import schedule_utils as su

MAINT_TARGET_KEYS = ["fullSite", "grades", "schedule", "homework", "attendance", "materials", "tickets"]

# Роли, для которых техработы не действуют (персонал). Студенты и VIP блокируются.
MAINT_BYPASS_ROLES = {
    "admin", "uch_otdel", "director", "founder",
    "starosta", "zam_starosta", "teacher", "curator",
}

# Эндпоинты, которые доступны всегда: фронт должен узнать о техработах (/api/me),
# иначе студент увидит «ошибку сети» вместо экрана техработ.
MAINT_EXEMPT_PREFIXES = ("/api/me", "/api/track-visit", "/api/groups")

# Префикс пути API -> модуль техработ (ключи совпадают с MaintenanceModuleKey на фронте).
# Пути вне карты (например /api/announcements, /api/subjects) закрывает только fullSite.
MAINT_PATH_MODULES: tuple[tuple[str, str], ...] = (
    ("/api/schedule", "schedule"),
    ("/api/homework", "homework"),
    ("/api/attendance", "attendance"),
    ("/api/materials", "materials"),
    ("/api/tickets", "tickets"),
    ("/api/student", "grades"),
    ("/api/group-stats", "grades"),
    ("/api/settings", "grades"),
    ("/api/lessons", "grades"),
    ("/api/journal", "grades"),
    ("/api/grades", "grades"),
    ("/api/grade", "grades"),
)


def parse_maint_targets(raw: str | None) -> dict[str, bool]:
    """«fullSite,grades» -> {fullSite: True, grades: True, ...}. Нет значения = весь сайт (старое поведение)."""
    if raw is None or raw == "":
        return {k: True for k in MAINT_TARGET_KEYS}
    enabled = {x.strip() for x in raw.split(",") if x.strip()}
    return {k: k in enabled for k in MAINT_TARGET_KEYS}


def _path_matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def maintenance_module_for_path(path: str) -> str | None:
    for prefix, module in MAINT_PATH_MODULES:
        if _path_matches(path, prefix):
            return module
    return None


def is_maintenance_bypass(user: User) -> bool:
    return (
        user.role in MAINT_BYPASS_ROLES
        or bool(user.tg_id and user.tg_id in ADMIN_IDS)
    )


_UNTIL_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}):(\d{2})")


def maint_until_passed(until_raw: str | None, now: datetime | None = None) -> bool:
    """True — срок окончания прошёл (строка YYYY-MM-DDTHH:MM, МСК). Старый текст «до 18:00» не гасим."""
    m = _UNTIL_RE.match((until_raw or "").strip())
    if not m:
        return False
    try:
        end = datetime(
            int(m.group(1)[:4]), int(m.group(1)[5:7]), int(m.group(1)[8:10]),
            int(m.group(2)), int(m.group(3)),
            tzinfo=su.MSK,
        )
    except Exception:
        return False
    cur = now or su.now()
    if cur.tzinfo is None:
        cur = cur.replace(tzinfo=su.MSK)
    return cur >= end


async def enforce_maintenance(request: Request, db: AsyncSession, user: User) -> None:
    """Бросает 503, если для этого пользователя и этого эндпоинта идут техработы."""
    if is_maintenance_bypass(user):
        return
    path = request.url.path
    if any(_path_matches(path, p) for p in MAINT_EXEMPT_PREFIXES):
        return

    rows = (await db.execute(
        select(SystemSetting).where(SystemSetting.key.in_(
            ["maintenance", "maint_targets", "maint_until", "maint_message"]
        ))
    )).scalars().all()
    kv = {r.key: r.value for r in rows}
    if kv.get("maintenance") != "true":
        return
    until = (kv.get("maint_until") or "").strip()
    if maint_until_passed(until):
        return

    targets = parse_maint_targets(kv.get("maint_targets"))
    if not targets.get("fullSite"):
        module = maintenance_module_for_path(path)
        if module is None or not targets.get(module):
            return

    message = (kv.get("maint_message") or "").strip() or "Ведутся технические работы."
    if until:
        message = f"{message} Ориентировочно до: {until}."
    raise AppError(ErrorCode.ERR_MAINTENANCE_ACTIVE, f"🛠 {message}", status_code=503)
