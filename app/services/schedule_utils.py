"""Общие утилиты времени, дат и расписания — единый источник правды для бота, API и джобов."""
from __future__ import annotations

import html
from datetime import datetime, date, timedelta, timezone

from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MSK, FIRST_WEEK_START, PAIR_SLOTS, WEEKDAYS_RU
from app.core.groups import scope_names
from app.models.models import ScheduleItem, SystemSetting
from app.services.lesson_types import normalize_journal_lesson_type

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Moscow")
except Exception:  # pragma: no cover
    TZ = MSK


# --- Дата/время -------------------------------------------------------------

def now() -> datetime:
    """Текущее время МСК (в бета-режиме со сдвигом часов — см. app/core/beta.py)."""
    from app.core.beta import clock_offset
    try:
        return datetime.now(TZ) + clock_offset()
    except Exception:  # pragma: no cover
        return datetime.now(MSK) + clock_offset()


def today_iso(n: datetime | None = None) -> str:
    return (n or now()).strftime("%Y-%m-%d")


def iso(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def parse_iso(day_iso: str) -> date:
    y, m, d = [int(x) for x in day_iso.split("-")]
    return date(y, m, d)


def day_code(n: datetime | None = None) -> str:
    return WEEKDAYS_RU[(n or now()).weekday()]


def esc(s: str | None) -> str:
    return html.escape(str(s or ""))


def fmt_dmy(day_iso: str) -> str:
    """Показ даты: ДД.ММ.ГГ."""
    y, m, d = day_iso.split("-")
    return f"{d}.{m}.{y[-2:]}"


def fmt_dm(day_iso: str) -> str:
    """Канон даты журнала: ДД.ММ. На экране — fmt_dmy (ДД.ММ.ГГ)."""
    _y, m, d = day_iso.split("-")
    return f"{d}.{m}"


def hm_ru(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} мин"
    h, m = divmod(minutes, 60)
    if m == 0:
        return f"{h} ч"
    return f"{h} ч {m} мин"


def short_name(fio: str) -> str:
    parts = (fio or "").split()
    if len(parts) == 1:
        return parts[0]
    initials = " ".join(f"{p[0]}." for p in parts[1:] if p)
    return f"{parts[0]} {initials}".strip()


def parse_hm(text: str) -> str | None:
    """'19:30' / '1930' / '19.30' -> '19:30' | None"""
    t = (text or "").strip().replace(".", ":").replace("-", ":")
    if t.isdigit() and len(t) in (3, 4):
        t = f"{t[:-2].zfill(2)}:{t[-2:]}"
    parts = t.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return f"{h:02d}:{m:02d}"


def pair_times(pair_no: int, start: str | None = None, end: str | None = None) -> tuple[str, str]:
    st, en = PAIR_SLOTS.get(pair_no, ("08:30", "10:00"))
    return start or st, end or en


# --- Учебные недели ---------------------------------------------------------

def week1_bounds() -> tuple[date, date]:
    start = FIRST_WEEK_START
    monday = start - timedelta(days=start.weekday())
    return monday, monday + timedelta(days=6)


def week_bounds(week_num: int) -> tuple[date, date]:
    monday1, _ = week1_bounds()
    monday = monday1 + timedelta(days=7 * (week_num - 1))
    return monday, monday + timedelta(days=6)


def study_week(n: datetime | None = None) -> int:
    """Номер учебной недели по дате (минимум 1)."""
    n = n or now()
    monday1, _ = week1_bounds()
    this_monday = (n.date()) - timedelta(days=n.date().weekday())
    return max(1, (this_monday - monday1).days // 7 + 1)


async def get_current_academic_week(session: AsyncSession) -> int:
    """Ручная неделя из SystemSetting имеет приоритет, иначе расчёт по МСК."""
    from app.core.settings_cache import setting_value

    raw = await setting_value(session, "manual_week")
    if raw and str(raw).strip().isdigit():
        return int(str(raw).strip())
    return study_week()


# Лимиты числа учебных недель в семестре (настраивается в system_settings.total_weeks).
DEFAULT_TOTAL_WEEKS = 18
MIN_TOTAL_WEEKS = 1
MAX_TOTAL_WEEKS = 40


def clamp_total_weeks(n: int) -> int:
    return max(MIN_TOTAL_WEEKS, min(MAX_TOTAL_WEEKS, int(n)))


async def get_total_weeks(session: AsyncSession) -> int:
    """Сколько учебных недель показывать в редакторе расписания (по умолчанию 18)."""
    from app.core.settings_cache import setting_value

    raw = await setting_value(session, "total_weeks")
    if raw and str(raw).strip().isdigit():
        return clamp_total_weeks(int(str(raw).strip()))
    return DEFAULT_TOTAL_WEEKS


async def set_total_weeks(session: AsyncSession, n: int) -> int:
    """Сохранить число недель семестра. Возвращает нормализованное значение."""
    from app.core.settings_cache import invalidate_settings_cache

    value = clamp_total_weeks(n)
    res = await session.execute(select(SystemSetting).where(SystemSetting.key == "total_weeks"))
    row = res.scalar_one_or_none()
    if row:
        row.value = str(value)
    else:
        session.add(SystemSetting(key="total_weeks", value=str(value)))
    await session.commit()
    invalidate_settings_cache()
    return value


# --- Расписание дня ---------------------------------------------------------

async def get_day_lessons(session: AsyncSession, day_iso: str, group_name: str) -> list[ScheduleItem]:
    """Пары дня: точечные (date_iso) перекрывают шаблон недели. Сортировка по номеру пары."""
    d = parse_iso(day_iso)
    wn = study_week(datetime(d.year, d.month, d.day, 12))
    code = WEEKDAYS_RU[d.weekday()]
    week_num = max(1, (d - week1_bounds()[0]).days // 7 + 1)

    res = await session.execute(
        select(ScheduleItem).where(
            ScheduleItem.group_name.in_(scope_names(group_name)),
            or_(ScheduleItem.date_iso == day_iso,
                (ScheduleItem.date_iso.is_(None)) & (ScheduleItem.day == code) & (ScheduleItem.week_num == week_num)),
        ).order_by(ScheduleItem.pair_number)
    )
    items = list(res.scalars().all())

    by_pair: dict[int, ScheduleItem] = {}
    for it in items:
        prev = by_pair.get(it.pair_number)
        # точечная запись (date_iso) сильнее шаблонной
        if prev is None or (it.date_iso == day_iso and prev.date_iso != day_iso):
            by_pair[it.pair_number] = it
    return [by_pair[k] for k in sorted(by_pair)]


def norm_subject(name: str | None) -> str:
    """Сравнение названий дисциплин без регистра, «ё» и лишних пробелов (SQLite lower() не знает кириллицу)."""
    return " ".join((name or "").casefold().replace("ё", "е").split())


def same_subject(a: str | None, b: str | None) -> bool:
    na, nb = norm_subject(a), norm_subject(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    return len(short) >= 4 and long_.startswith(short)  # «Математика» ↔ «Математика (лек.)»


async def _schedule_dates_for_subject(
    session: AsyncSession, group_name: str, subject_name: str,
) -> list[tuple[date, str]]:
    """Уникальные даты пар дисциплины по расписанию группы → [(date, lesson_type), …] по возрастанию."""
    items = (await session.execute(
        select(ScheduleItem).where(ScheduleItem.group_name.in_(scope_names(group_name)))
    )).scalars().all()
    monday1 = week1_bounds()[0]
    # (дата, тип) — в один день лекция и практика дают два столбца журнала
    seen: set[tuple[date, str]] = set()
    out: list[tuple[date, str]] = []
    for it in items:
        if not same_subject(it.subject_name, subject_name):
            continue
        if getattr(it, "status", None) == "canceled":
            continue
        try:
            if it.date_iso:
                d = parse_iso(it.date_iso)
            else:
                if not it.day or it.week_num is None:
                    continue
                d = monday1 + timedelta(days=7 * (it.week_num - 1) + WEEKDAYS_RU.index(it.day))
        except (ValueError, TypeError):
            continue
        lt = normalize_journal_lesson_type(it.lesson_type)
        key = (d, lt)
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return sorted(out, key=lambda x: (x[0], x[1]))


async def past_subject_dates(
    session: AsyncSession, group_name: str, subject_name: str, *,
    days_back: int = 180, include_today_finished: bool = True, n: datetime | None = None,
) -> list[dict]:
    """Прошедшие (и сегодня уже закончившиеся) даты пар дисциплины — для колонок журнала."""
    n = n or now()
    today = n.date()
    hm_now = n.strftime("%H:%M")
    out: list[dict] = []
    for d, lesson_type in await _schedule_dates_for_subject(session, group_name, subject_name):
        if d < today - timedelta(days=days_back):
            continue
        if d > today:
            continue
        if d == today and include_today_finished:
            # колонка имеет смысл, если хотя бы одна пара предмета сегодня уже кончилась
            finished = False
            for lesson in await get_day_lessons(session, iso(d), group_name):
                if not same_subject(lesson.subject_name, subject_name) or lesson.status == "canceled":
                    continue
                _st, en = pair_times(lesson.pair_number, lesson.start_time, lesson.end_time)
                if en <= hm_now:
                    finished = True
                    break
            if not finished:
                continue
        elif d == today and not include_today_finished:
            continue
        out.append({
            "date_iso": iso(d),
            "date_str": fmt_dm(iso(d)),
            "lesson_type": lesson_type,
        })
    return out


async def journal_subject_dates(
    session: AsyncSession, group_name: str, subject_name: str,
) -> list[dict]:
    """Все даты пар дисциплины из расписания (прошлые и будущие) — колонки журнала."""
    from app.services.schedule_notices import is_holiday_day

    out: list[dict] = []
    for d, lesson_type in await _schedule_dates_for_subject(session, group_name, subject_name):
        day_iso = iso(d)
        if await is_holiday_day(session, group_name, day_iso):
            continue
        out.append({
            "date_iso": day_iso,
            "date_str": fmt_dm(day_iso),
            "lesson_type": lesson_type,
        })
    return out


async def upcoming_lessons(
    session: AsyncSession, group_name: str, subject_name: str, *, limit: int = 12, horizon_days: int = 150,
    n: datetime | None = None,
) -> list[dict]:
    """Ближайшие будущие пары дисциплины у группы (шаблон недели + точечные записи, без отменённых).

    Берём только даты, где у этой дисциплины вообще есть записи, и для каждой даты спрашиваем `get_day_lessons` —
    так точечные замены и отмены учитываются так же, как в остальной системе."""
    n = n or now()
    today = n.date()
    hm_now = n.strftime("%H:%M")
    monday1 = week1_bounds()[0]
    dates: set[date] = set()
    for d, _lt in await _schedule_dates_for_subject(session, group_name, subject_name):
        if today <= d <= today + timedelta(days=horizon_days):
            dates.add(d)

    out: list[dict] = []
    for d in sorted(dates):
        for lesson in await get_day_lessons(session, iso(d), group_name):
            if not same_subject(lesson.subject_name, subject_name) or lesson.status == "canceled":
                continue
            st, en = pair_times(lesson.pair_number, lesson.start_time, lesson.end_time)
            if d == today and en <= hm_now:
                continue  # пара уже закончилась
            out.append({
                "date": iso(d), "weekday": WEEKDAYS_RU[d.weekday()], "week": max(1, (d - monday1).days // 7 + 1),
                "pair_number": lesson.pair_number, "start_time": st, "end_time": en,
                "subject_name": lesson.subject_name, "lesson_type": lesson.lesson_type,
                "room": lesson.room, "teacher": lesson.teacher, "is_today": d == today,
                "label": f"{fmt_dmy(iso(d))} {WEEKDAYS_RU[d.weekday()]} · {lesson.pair_number} пара · {st}",
            })
        if len(out) >= limit:
            break
    return out[:limit]


def lessons_dicts(lessons: list[ScheduleItem]) -> list[dict]:
    out = []
    for p in lessons:
        st, en = pair_times(p.pair_number, p.start_time, p.end_time)
        out.append({
            "pair_number": p.pair_number,
            "subject_name": p.subject_name,
            "lesson_type": p.lesson_type,
            "room": p.room,
            "teacher": p.teacher,
            "start_time": st,
            "end_time": en,
            "status": p.status,
            "replacement_note": p.replacement_note,
        })
    return out


# --- Статусы и HTML-виды ----------------------------------------------------

def lesson_status(ls: dict, n: datetime) -> str:
    if ls.get("status") == "canceled":
        return "done"
    if ls["end_time"] <= n.strftime("%H:%M"):
        return "done"
    if ls["start_time"] <= n.strftime("%H:%M") <= ls["end_time"]:
        return "now"
    return "next"


def lesson_block_html(ls: dict, status: str | None = None) -> str:
    icon = {"done": "✅", "now": "🔴", "next": "⏳"}.get(status, "•")
    title = f"{ls['start_time']}–{ls['end_time']} — {ls['pair_number']} пара"
    if ls.get("lesson_type"):
        title += f" | {ls['lesson_type']}"
    line = f"{icon} <b>{esc(title)}</b>\n"
    line += f"{esc(ls.get('subject_name'))}"
    extra = []
    if ls.get("teacher"):
        extra.append(esc(ls["teacher"]))
    if ls.get("room"):
        extra.append(f"ауд. {esc(ls['room'])}")
    if extra:
        line += f"\n{' • '.join(extra)}"
    if ls.get("status") == "canceled":
        line += "\n❌ <i>Пара отменена</i>"
    elif ls.get("status") == "replaced" and ls.get("replacement_note"):
        line += f"\n⚠️ <i>{esc(ls['replacement_note'])}</i>"
    elif ls.get("replacement_note"):
        line += f"\n📝 <i>{esc(ls['replacement_note'])}</i>"
    return line


WEEKDAYS_FULL = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


def day_header_html(day_iso: str, n: datetime, group: str) -> str:
    d = parse_iso(day_iso)
    label = "сегодня" if day_iso == today_iso(n) else ("завтра" if day_iso == iso(n.date() + timedelta(days=1)) else "")
    head = f"📅 <b>Расписание — {WEEKDAYS_FULL[d.weekday()]}, {fmt_dmy(day_iso)}</b>"
    if label:
        head += f" <i>({label})</i>"
    head += f"\n🏛 Группа: <b>{esc(group)}</b> | {study_week(n)}-я неделя"
    return head


def day_view_html(day_iso: str, lessons: list[dict], n: datetime, group: str, with_statuses: bool = True) -> str:
    head = day_header_html(day_iso, n, group)
    if not lessons:
        tail = "\n\n📭 На этот день ещё нет расписания."
        if parse_iso(day_iso).weekday() == 6:
            tail = "\n\n📭 Воскресенье — выходной."
        return head + tail
    body = "\n\n".join(lesson_block_html(ls, lesson_status(ls, n) if with_statuses and day_iso == today_iso(n) else None) for ls in lessons)
    legend = "\n\n<i>✅ прошла • 🔴 идёт • ⏳ впереди</i>" if with_statuses and day_iso == today_iso(n) else ""
    return f"{head}\n\n{body}{legend}"


def main_status_html(lessons: list[dict], n: datetime | None = None) -> str:
    """Живой статус для главного меню."""
    n = n or now()
    hm = n.strftime("%H:%M")
    if not lessons:
        return "📅 Сегодня пар нет — отдыхай."
    first, last = lessons[0], lessons[-1]
    if hm < first["start_time"]:
        diff = _diff_min(hm, first["start_time"])
        return f"⏳ Через {hm_ru(diff)} — {esc(first['subject_name'])} ({first['start_time']})"
    if hm >= last["end_time"]:
        return "🌙 На сегодня пары закончились. Отдыхай!"
    for ls in lessons:
        if ls["start_time"] <= hm <= ls["end_time"] and ls.get("status") != "canceled":
            left = _diff_min(hm, ls["end_time"])
            return f"🔴 Сейчас идёт {ls['pair_number']} пара — {esc(ls['subject_name'])} (осталось {hm_ru(left)})"
    for i in range(len(lessons) - 1):
        if lessons[i]["end_time"] <= hm <= lessons[i + 1]["start_time"]:
            diff = _diff_min(hm, lessons[i + 1]["start_time"])
            return f"☕ Перемена • через {hm_ru(diff)} — {esc(lessons[i+1]['subject_name'])}"
    return "📅 Учебный день в процессе"


def _diff_min(a_hm: str, b_hm: str) -> int:
    ah, am = [int(x) for x in a_hm.split(":")]
    bh, bm = [int(x) for x in b_hm.split(":")]
    return (bh * 60 + bm) - (ah * 60 + am)


def is_inside_any_lesson(lessons: list[dict], n: datetime | None = None) -> bool:
    n = n or now()
    hm = n.strftime("%H:%M")
    return any(ls["start_time"] <= hm <= ls["end_time"] and ls.get("status") != "canceled" for ls in lessons)


# --- Дедуп уведомлений ------------------------------------------------------

async def notif_once(session: AsyncSession, day: str, kind: str, key: str) -> bool:
    """Атомарный дедуп: True — метку ещё не ставили (можно слать)."""
    from sqlalchemy.exc import IntegrityError
    from app.models.models import NotificationLog

    session.add(NotificationLog(day=day, kind=kind, key=key))
    try:
        await session.commit()
        return True
    except IntegrityError:
        await session.rollback()
        return False
