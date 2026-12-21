"""Метки дня / каникулы: список диапазонов, блокировка выставления пар."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import WEEKDAYS_RU
from app.core.groups import scope_names
from app.models.models import DayNotice
from app.services.schedule_utils import iso, week_bounds


def is_holiday_text(text: str | None) -> bool:
    return "каникул" in (text or "").casefold()


def week_day_iso(week_num: int, day: str) -> str | None:
    if day not in WEEKDAYS_RU:
        return None
    monday, _ = week_bounds(int(week_num))
    return iso(monday + timedelta(days=WEEKDAYS_RU.index(day)))


async def notices_for_group(db: AsyncSession, group_name: str) -> list[DayNotice]:
    return list(
        (
            await db.execute(
                select(DayNotice)
                .where(DayNotice.group_name.in_(scope_names(group_name)))
                .order_by(DayNotice.date_iso, DayNotice.id)
            )
        ).scalars().all()
    )


async def notice_text_on(db: AsyncSession, group_name: str, day_iso: str) -> str | None:
    rows = (
        await db.execute(
            select(DayNotice).where(
                DayNotice.date_iso == day_iso,
                DayNotice.group_name.in_(scope_names(group_name)),
            ).order_by(DayNotice.id)
        )
    ).scalars().all()
    if not rows:
        return None
    holiday = next((r.text for r in rows if is_holiday_text(r.text)), None)
    return holiday or rows[0].text


async def is_holiday_day(db: AsyncSession, group_name: str, day_iso: str) -> bool:
    text = await notice_text_on(db, group_name, day_iso)
    return is_holiday_text(text)


def collapse_notice_ranges(rows: list[DayNotice]) -> list[dict]:
    """Склеить подряд идущие дни с одним текстом и группой в диапазоны."""
    items = sorted(rows, key=lambda r: (r.group_name, r.text, r.date_iso, r.id))
    out: list[dict] = []
    cur: dict | None = None
    prev_date: date | None = None
    for row in items:
        try:
            d = date.fromisoformat(row.date_iso)
        except ValueError:
            continue
        if (
            cur
            and cur["group_name"] == row.group_name
            and cur["text"] == row.text
            and prev_date is not None
            and d == prev_date + timedelta(days=1)
        ):
            cur["date_to"] = row.date_iso
            cur["ids"].append(row.id)
            cur["days"] += 1
        else:
            if cur:
                out.append(cur)
            cur = {
                "group_name": row.group_name,
                "text": row.text,
                "date_from": row.date_iso,
                "date_to": row.date_iso,
                "ids": [row.id],
                "days": 1,
                "holiday": is_holiday_text(row.text),
            }
        prev_date = d
    if cur:
        out.append(cur)
    out.sort(key=lambda x: (x["date_from"], x["group_name"]))
    return out
