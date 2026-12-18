"""Опрос посещаемости: пять ответов, одна логика сохранения для API и бота.

full    — буду на всех парах
late    — опоздаю (late_pairs — на какие пары)
partial — часть пар пропущу (missing_pairs — какие)
none    — меня не будет (reason — необязательная причина)
sick    — то же, что none, но причина «заболел» (оставлено для старых записей и сводок)
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Attendance, User
from app.services import schedule_utils as su

STATUSES = ("full", "late", "partial", "none", "sick")
PAIR_STATUSES = ("late", "partial")           # статусы, где нужно выбрать пары
POPULAR_REASONS = ["Заболел", "К врачу", "Мероприятие"]
_SICK_WORDS = {"заболел", "заболела", "болею", "болен", "больна", "болезнь"}
MAX_REASON = 120


class AttendanceError(ValueError):
    """Ошибка проверки ответа (текст можно показывать пользователю)."""


def clean_reason(reason: str | None) -> str | None:
    r = " ".join((reason or "").split())[:MAX_REASON]
    return r or None


def normalize_submission(
    status: str, pairs: list[int] | None, reason: str | None, valid_pairs: list[int] | None = None,
) -> tuple[str, list[int], list[int], str | None]:
    """Приводит ответ студента к виду для хранения. Возвращает (status, missing_pairs, late_pairs, reason).

    pairs — выбранные пары для late/partial. valid_pairs — пары сегодняшнего расписания (лишние отбрасываются)."""
    if status not in STATUSES:
        raise AttendanceError("Неизвестный ответ")
    chosen = sorted({int(p) for p in (pairs or []) if isinstance(p, int) or str(p).isdigit()})
    if valid_pairs is not None:
        chosen = [p for p in chosen if p in valid_pairs]
    if status in PAIR_STATUSES and not chosen:
        raise AttendanceError("Выбери хотя бы одну пару")
    reason = clean_reason(reason)
    if status == "none" and reason and reason.casefold().rstrip(".!") in _SICK_WORDS:
        status = "sick"
    if status == "full":
        return status, [], [], None
    if status == "late":
        return status, [], chosen, reason
    if status == "partial":
        return status, chosen, [], reason
    return status, [], [], reason  # none / sick


def loads_pairs(raw: str | None) -> list[int]:
    try:
        v = json.loads(raw) if raw else []
    except Exception:
        return []
    return [int(x) for x in v if isinstance(x, int) or str(x).isdigit()]


def _normalize_until(day_iso: str, until_date: str | None, status: str) -> str | None:
    """until_date только для none/sick; должен быть >= day_iso (YYYY-MM-DD)."""
    if status not in ("none", "sick"):
        return None
    raw = (until_date or "").strip()[:10]
    if not raw:
        return None
    if len(raw) != 10 or raw < day_iso:
        raise AttendanceError("Дата «до какого» должна быть не раньше сегодня")
    return raw


async def save_attendance(
    session: AsyncSession, user: User, day_iso: str, status: str, pairs: list[int] | None = None,
    reason: str | None = None, valid_pairs: list[int] | None = None, *, group_name: str | None = None,
    until_date: str | None = None,
) -> Attendance:
    status, missing, late, reason = normalize_submission(status, pairs, reason, valid_pairs)
    until = _normalize_until(day_iso, until_date, status)
    now_hm = su.now().strftime("%H:%M")
    poll_group = group_name or user.group_name
    rec = (await session.execute(
        select(Attendance).where(Attendance.student_id == user.id, Attendance.date == day_iso)
    )).scalar_one_or_none()
    if rec:
        rec.status, rec.responded_at = status, now_hm
        rec.missing_pairs, rec.late_pairs, rec.reason = json.dumps(missing), json.dumps(late), reason
        rec.group_name = poll_group
        rec.until_date = until
    else:
        rec = Attendance(
            date=day_iso, student_id=user.id, group_name=poll_group, status=status, responded_at=now_hm,
            missing_pairs=json.dumps(missing), late_pairs=json.dumps(late), reason=reason,
            until_date=until,
        )
        session.add(rec)
    await session.commit()
    return rec


STATUS_TEXT = {
    "full": "✅ Буду на всех парах",
    "late": "⏰ Опоздаю",
    "partial": "⚖️ Буду частично",
    "none": "❌ Меня не будет",
    "sick": "🤒 Меня не будет (заболел)",
}


def describe(rec: Attendance) -> str:
    """Короткая человекочитаемая подпись ответа для бота/сводок."""
    text = STATUS_TEXT.get(rec.status, rec.status)
    late, missing = loads_pairs(rec.late_pairs), loads_pairs(rec.missing_pairs)
    if rec.status == "late" and late:
        text += f": {', '.join(f'{p}' for p in late)} пара"
    if rec.status == "partial" and missing:
        text += f": пропущу {', '.join(f'{p}' for p in missing)} пару"
    if rec.reason:
        text += f" — {rec.reason}"
    until = getattr(rec, "until_date", None)
    if until and until != rec.date:
        text += f" (до {until})"
    return text


def covers_day(rec: Attendance, day_iso: str) -> bool:
    """Запись распространяется на day_iso (начало…until включительно)."""
    if rec.date == day_iso:
        return True
    until = getattr(rec, "until_date", None) or ""
    if until and rec.date <= day_iso <= until and rec.status in ("none", "sick"):
        return True
    return False
