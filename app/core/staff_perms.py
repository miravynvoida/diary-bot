"""Права старосты и уч. отдела, которые задаёт создатель (OWNER_IDS).

Хранятся в system_settings: `perms_admin` / `perms_starosta` — список включённых ключей через запятую.
Ключ `perms_admin` = права уч. отдела (legacy имя). Нет записи = дефолты DEFAULTS.
Создатель (OWNER_IDS) / founder / director всегда имеют полный доступ.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import ADMIN_IDS
from app.core.identity import is_owner
from app.models.models import SystemSetting, User

PERM_KEYS = (
    "journal", "attendance", "homework", "schedule", "students", "teachers",
    "materials", "announcements", "tickets", "mail", "vip", "ocr", "broadcast",
    "structure", "features", "modes_visibility", "campus", "join",
)

PERM_LABELS = {
    "journal": "Журнал оценок",
    "attendance": "Посещаемость",
    "homework": "Домашние задания",
    "schedule": "Расписание",
    "students": "Студенты и коды",
    "teachers": "Преподаватели",
    "materials": "Материалы",
    "announcements": "Объявления",
    "tickets": "Почта (legacy-ключ)",
    "mail": "Почта / обращения",
    "vip": "VIP",
    "ocr": "OCR журнала",
    "broadcast": "Рассылка (бот)",
    "structure": "Потоки и группы",
    "features": "Флаги функций",
    "modes_visibility": "Видимость разделов",
    "campus": "Кампус (аудитории)",
    "join": "Заявки на вступление",
}

PERM_CODES = {
    "journal": "ALLOW_JOURNAL",
    "attendance": "ALLOW_ATTENDANCE_ADMIN",
    "homework": "ALLOW_HOMEWORK",
    "schedule": "ALLOW_SCHEDULE",
    "students": "ALLOW_STUDENTS",
    "teachers": "ALLOW_TEACHERS",
    "materials": "ALLOW_MATERIALS",
    "announcements": "ALLOW_ANNOUNCEMENTS",
    "tickets": "ALLOW_MAIL",
    "mail": "ALLOW_MAIL",
    "vip": "ALLOW_VIP_ADMIN",
    "ocr": "ALLOW_OCR",
    "broadcast": "ALLOW_BROADCAST",
    "structure": "ALLOW_STRUCTURE",
    "features": "ALLOW_FEATURES",
    "modes_visibility": "ALLOW_MODES",
    "campus": "ALLOW_CAMPUS_ADMIN",
    "join": "ALLOW_JOIN",
}

# Жёстко выключено для старосты даже если в system_settings старые флаги.
STAROSTA_HARD_DENY = frozenset({
    "teachers", "materials", "homework", "vip", "ocr", "broadcast",
    "structure", "features", "modes_visibility", "schedule",
})

DEFAULTS: dict[str, dict[str, bool]] = {
    "admin": {k: True for k in PERM_KEYS},
    "starosta": {
        # journal=True: видит сетку журнала, но без оценок (редактирование режется в API/UI)
        "journal": True, "attendance": True, "homework": False, "schedule": False,
        "students": True, "teachers": False, "materials": False, "announcements": True,
        "tickets": True, "mail": True, "vip": False, "ocr": False, "broadcast": False,
        "structure": False, "features": False, "modes_visibility": False,
        "campus": True, "join": True,
    },
}


def _parse(raw: str | None, role: str) -> dict[str, bool]:
    base = dict(DEFAULTS[role])
    if raw is None:
        return base
    enabled = {x.strip() for x in raw.split(",") if x.strip()}
    parsed = {k: k in enabled for k in PERM_KEYS}
    if "mail" not in enabled and "tickets" in enabled:
        parsed["mail"] = True
    if "tickets" not in enabled and "mail" in enabled:
        parsed["tickets"] = True
    return parsed


async def load_perms(db: AsyncSession) -> dict[str, dict[str, bool]]:
    from app.core.settings_cache import setting_value

    out: dict[str, dict[str, bool]] = {}
    for role in ("admin", "starosta"):
        raw = await setting_value(db, f"perms_{role}")
        out[role] = _parse(raw, role)
    return out


async def save_perms(db: AsyncSession, role: str, perms: dict[str, bool]) -> dict[str, bool]:
    if role not in ("admin", "starosta"):
        raise ValueError("role")
    clean = {k: bool(perms.get(k, False)) for k in PERM_KEYS}
    if role == "starosta":
        for k in STAROSTA_HARD_DENY:
            clean[k] = False
    if clean.get("mail") != clean.get("tickets"):
        if "mail" in perms:
            clean["tickets"] = clean["mail"]
        else:
            clean["mail"] = clean["tickets"]
    value = ",".join(k for k, on in clean.items() if on)
    key = f"perms_{role}"
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))
    from app.core.settings_cache import invalidate_settings_cache
    invalidate_settings_cache()
    return clean


def role_bucket(user: User) -> str | None:
    """Какая таблица прав применяется. None = полный доступ (создатель / директор / founder)."""
    if is_owner(user):
        return None
    role = (user.role or "").lower()
    if user.tg_id and user.tg_id in ADMIN_IDS:
        return None
    if role in ("founder", "director"):
        return None
    if role in ("admin", "uch_otdel"):
        return "admin"
    if role in ("starosta", "zam_starosta"):
        return "starosta"
    return None


async def has_perm(db: AsyncSession, user: User, perm: str) -> bool:
    bucket = role_bucket(user)
    if bucket is None:
        return True
    if bucket not in ("admin", "starosta"):
        return False
    if bucket == "starosta" and perm in STAROSTA_HARD_DENY:
        return False
    perms = await load_perms(db)
    bucket_perms = perms.get(bucket, {})
    if bucket == "starosta":
        # не даём старым сохранённым флагам снова включить запрещённое
        bucket_perms = {**bucket_perms, **{k: False for k in STAROSTA_HARD_DENY}}
    if bucket_perms.get(perm, False):
        return True
    if perm == "mail" and bucket_perms.get("tickets"):
        return True
    if perm == "tickets" and bucket_perms.get("mail"):
        return True
    return False


async def require_perm(db: AsyncSession, user: User, perm: str) -> None:
    from fastapi import HTTPException
    if not await has_perm(db, user, perm):
        raise HTTPException(status_code=403, detail=f"Недостаточно прав: {PERM_LABELS.get(perm, perm)}")
