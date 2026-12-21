from datetime import datetime, timedelta

from aiogram import Router, types, F
from aiogram.filters import Command
from sqlalchemy import select, or_

from app.core.config import MSK, WEEKDAYS_RU
from app.core.database import AsyncSessionLocal
from app.core.groups import scope_names
from app.models.models import User, DayNotice
from app.bot.keyboards import sch_menu_kb, day_nav_kb, month_kb, teacher_week_nav_kb
from app.bot.ui import show
from app.services import campus_schedule as campus
from app.services import schedule_utils as su
from app.services.schedule_utils import get_day_lessons, lessons_dicts, day_view_html

router = Router()


async def day_notices(session, day_iso: str, group: str) -> list[str]:
    res = await session.execute(
        select(DayNotice).where(DayNotice.date_iso == day_iso, DayNotice.group_name.in_(scope_names(group)))
    )
    return [n.text for n in res.scalars().all()]


async def send_day_view(
    event: types.Message | types.CallbackQuery,
    user: User,
    day_iso: str,
):
    d = su.parse_iso(day_iso)
    kb = day_nav_kb(day_iso, su.iso(d - timedelta(days=1)), su.iso(d + timedelta(days=1)))
    if campus.is_teacher_bot(user):
        async with AsyncSessionLocal() as session:
            week = su.study_week(datetime(d.year, d.month, d.day, 12))
            data = await campus.teacher_week_schedule(session, user, week)
        code = WEEKDAYS_RU[d.weekday()]
        pairs = (data.get("days") or {}).get(code) or []
        text = campus.teacher_day_html(user.full_name or "Преподаватель", day_iso, pairs)
        await show(event, text, reply_markup=kb)
        return

    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day_iso, user.group_name))
        notices = await day_notices(session, day_iso, user.group_name)

    n = su.now()
    text = day_view_html(day_iso, lessons, n, user.group_name)
    if notices:
        text = "\n".join(f"⚠️ <b>Метка дня:</b> {su.esc(t)}" for t in notices) + "\n\n" + text

    await show(event, text, reply_markup=kb)


@router.callback_query(F.data == "sch")
async def cb_sch_menu(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    n = su.now()
    teacher = campus.is_teacher_bot(user)
    await show(
        call,
        "📅 <b>Расписание</b>\nВыберите период:",
        reply_markup=sch_menu_kb(su.today_iso(n), su.iso(n.date() + timedelta(days=1)), teacher=teacher),
    )


async def _send_teacher_week(event: types.Message | types.CallbackQuery, user: User, week: int):
    async with AsyncSessionLocal() as session:
        data = await campus.teacher_week_schedule(session, user, week)
    text = campus.teacher_week_html(
        user.full_name or "Преподаватель",
        week,
        data.get("days") or {},
        data.get("monday") or su.iso(su.week_bounds(week)[0]),
    )
    await show(event, text, reply_markup=teacher_week_nav_kb(week))


@router.callback_query(F.data == "sch:week")
@router.callback_query(F.data.startswith("sch:w:"))
async def cb_sch_week(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    if not campus.is_teacher_bot(user):
        await call.answer("Неделя преподавателя недоступна", show_alert=True)
        return
    week = None
    if call.data.startswith("sch:w:"):
        try:
            week = int(call.data.removeprefix("sch:w:"))
        except ValueError:
            week = None
    if week is None:
        async with AsyncSessionLocal() as session:
            week = await su.get_current_academic_week(session)
    await _send_teacher_week(call, user, max(1, week))


@router.callback_query(F.data.startswith("sch:d:"))
async def cb_sch_day(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    day_iso = call.data.removeprefix("sch:d:")
    try:
        su.parse_iso(day_iso)
    except Exception:
        await call.answer("Некорректная дата", show_alert=True)
        return
    await send_day_view(call, user, day_iso)


@router.callback_query(F.data == "sch:cal")
@router.callback_query(F.data.startswith("sch:cal:"))
async def cb_sch_calendar(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    arg = call.data.removeprefix("sch:cal").lstrip(":")
    n = su.now()
    if arg:
        try:
            y, m = [int(x) for x in arg.split("-")]
        except ValueError:
            y, m = n.year, n.month
    else:
        y, m = n.year, n.month
    await show(
        call,
        f"🗓 <b>Выбери день</b> ({m:02d}.{y}):",
        reply_markup=month_kb(y, m, "sch:", su.today_iso(n)),
    )


@router.message(Command("schedule"))
async def cmd_schedule(message: types.Message, user: User | None = None):
    if user is None:
        await message.answer("Сначала введи /start для авторизации.")
        return
    if campus.is_teacher_bot(user):
        async with AsyncSessionLocal() as session:
            week = await su.get_current_academic_week(session)
        await _send_teacher_week(message, user, week)
        return
    await send_day_view(message, user, su.today_iso())
