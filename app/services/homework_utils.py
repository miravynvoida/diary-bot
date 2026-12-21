"""ДЗ с привязкой к паре: срок = дата + номер пары. Когда пара прошла, задание уходит в архив."""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Homework
from app.services import schedule_utils as su

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_iso_due(value: str | None) -> bool:
    return bool(value) and bool(_ISO.match(value.strip()))


def due_human(hw: Homework) -> str:
    """Срок для показа: «28.10.26 · 2 пара» или исходный текст для старых записей."""
    if hw.due_date and is_iso_due(hw.due_date):
        base = su.fmt_dmy(hw.due_date)
        return f"{base} · {hw.due_pair} пара" if hw.due_pair else base
    return hw.due_date or ""


async def _due_end(session: AsyncSession, hw: Homework) -> datetime | None:
    """Момент, после которого ДЗ считается «прошедшим»: конец пары (из расписания группы) либо конец дня."""
    if not is_iso_due(hw.due_date):
        return None
    day = hw.due_date.strip()
    end_hm = "23:59"
    if hw.due_pair:
        end_hm = su.pair_times(hw.due_pair)[1]
        for lesson in await su.get_day_lessons(session, day, hw.group_name):
            if lesson.pair_number == hw.due_pair:
                end_hm = su.pair_times(lesson.pair_number, lesson.start_time, lesson.end_time)[1]
                break
    h, m = [int(x) for x in end_hm.split(":")]
    d = su.parse_iso(day)
    return datetime(d.year, d.month, d.day, h, m, tzinfo=su.now().tzinfo)


async def archive_expired_homework(session: AsyncSession, n: datetime | None = None) -> int:
    """Переносит в архив ДЗ, чья пара уже прошла. Старые записи со свободным текстом срока не трогаем."""
    n = n or su.now()
    today = su.today_iso(n)
    rows = (await session.execute(
        select(Homework).where(Homework.archived == False, Homework.due_date.isnot(None))  # noqa: E712
    )).scalars().all()
    moved = 0
    for hw in rows:
        if not is_iso_due(hw.due_date) or hw.due_date.strip() > today:
            continue
        end = await _due_end(session, hw)
        if end and n >= end:
            hw.archived = True
            hw.archived_at = n.strftime("%d.%m.%y %H:%M")
            moved += 1
    if moved:
        await session.commit()
    return moved
