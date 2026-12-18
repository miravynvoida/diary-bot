"""Опрос посещаемости в MAX без MemoryStorage: быстрые кнопки + pending_action TTL + Mini App."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.models.models import User
from app.services import schedule_utils as su
from app.services.attendance_utils import AttendanceError, describe, save_attendance
from app.services.max_svc.buttons import attendance_quick_keyboard
from app.services.notify import html_to_max_text
from app.services.schedule_utils import get_day_lessons, lessons_dicts

logger = logging.getLogger(__name__)

PENDING_TTL_MIN = 8  # 5–10 мин по плану


def _parse_day(raw: str) -> str | None:
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return raw
    return None


def _pending_payload(kind: str, day: str, **extra) -> str:
    expires = (su.now() + timedelta(minutes=PENDING_TTL_MIN)).isoformat()
    data = {"kind": kind, "day": day, "expires": expires, **extra}
    return json.dumps(data, ensure_ascii=False)[:500]


def clear_pending(user: User) -> None:
    user.pending_action = None


def pending_valid(user: User) -> dict | None:
    raw = getattr(user, "pending_action", None) or ""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    exp = data.get("expires") or ""
    try:
        exp_dt = datetime.fromisoformat(exp)
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=su.now().tzinfo)
        if su.now() > exp_dt:
            return None
    except Exception:
        return None
    return data if isinstance(data, dict) else None


async def ask_text_and_keyboard(user: User, day_iso: str | None = None, note: str = "") -> tuple[str, list] | None:
    day = day_iso or su.today_iso()
    async with AsyncSessionLocal() as session:
        if not await feature_enabled(session, "attendance", user.group_name):
            return None
        lessons = lessons_dicts(await get_day_lessons(session, day, user.group_name))
    if not lessons:
        return None
    wd = su.WEEKDAYS_FULL[su.parse_iso(day).weekday()]
    text = html_to_max_text(
        f"👋 <b>{su.esc(wd)}, {su.fmt_dmy(day)}</b> — {len(lessons)} пар(ы). "
        f"Первая — в {lessons[0]['start_time']}.\n"
        + (note + "\n" if note else "")
        + "Будешь ли ты на парах? Ответ видят староста и админы.\n"
        + "<i>Опоздание / частичный пропуск и произвольная причина — в дневнике.</i>"
    )
    return text, attendance_quick_keyboard(day)


async def apply_quick_status(user: User, status: str, day_raw: str) -> str:
    day = _parse_day(day_raw)
    if not day or status not in ("full", "none", "sick"):
        return "Не удалось сохранить ответ."
    async with AsyncSessionLocal() as session:
        db_user = (await session.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
        if not db_user:
            return "Пользователь не найден."
        try:
            rec = await save_attendance(session, db_user, day, status)
            clear_pending(db_user)
            await session.commit()
            return html_to_max_text(f"{su.esc(describe(rec))}\n<i>Изменить можно в дневнике.</i>")
        except AttendanceError as e:
            return str(e) or "Не удалось сохранить."
        except Exception as e:  # noqa: BLE001
            logger.info("max att save: %r", e)
            return "Ошибка сохранения. Откройте дневник."


async def set_pending_reason(user: User, day_iso: str) -> str:
    """Запасной путь: ждём текст причины ≤ TTL (без FSM)."""
    async with AsyncSessionLocal() as session:
        db_user = (await session.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
        if not db_user:
            return "Пользователь не найден."
        db_user.pending_action = _pending_payload("att_reason", day_iso, status="none")
        await session.commit()
    return (
        f"Напишите причину отсутствия одним сообщением (до {PENDING_TTL_MIN} мин) "
        "или откройте дневник."
    )


async def consume_pending_text(user: User, text: str) -> str | None:
    """Если есть живой pending_action — обработать текст. None = не pending."""
    data = pending_valid(user)
    if not data:
        if getattr(user, "pending_action", None):
            async with AsyncSessionLocal() as session:
                db_user = (await session.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
                if db_user:
                    clear_pending(db_user)
                    await session.commit()
        return None
    kind = data.get("kind")
    day = data.get("day")
    if kind != "att_reason" or not day:
        return None
    reason = (text or "").strip()[:120]
    async with AsyncSessionLocal() as session:
        db_user = (await session.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
        if not db_user:
            return "Пользователь не найден."
        try:
            rec = await save_attendance(session, db_user, day, "none", reason=reason or None)
            clear_pending(db_user)
            await session.commit()
            return html_to_max_text(f"{su.esc(describe(rec))}\n<i>Изменить можно в дневнике.</i>")
        except AttendanceError as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            logger.info("max att pending: %r", e)
            return "Ошибка сохранения."
