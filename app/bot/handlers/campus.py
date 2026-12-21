"""Бот: кампус-инструменты (свободная аудитория, поиск по ауд./преподавателю/группе)."""
from __future__ import annotations

from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.keyboards import (
    campus_group_pick_kb,
    campus_group_week_kb,
    campus_menu_kb,
    campus_teacher_week_kb,
)
from app.bot.states import CampusSearchSG, FreeRoomSG
from app.bot.ui import show
from app.core.config import PAIR_SLOTS
from app.core.database import AsyncSessionLocal
from app.core.groups import is_global_admin
from app.models.models import User
from app.services import campus_schedule as campus
from app.services import schedule_utils as su

router = Router(name="campus")

_CAMPUS_ROLES = frozenset({
    "teacher", "curator", "admin", "uch_otdel", "director", "founder",
    "starosta", "zam_starosta",
})


def _can_campus(user: User | None) -> bool:
    if not user:
        return False
    if is_global_admin(user):
        return True
    return (user.role or "") in _CAMPUS_ROLES


def _pair_kb() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for n in range(1, 8):
        st, en = PAIR_SLOTS.get(n, ("?", "?"))
        row.append(InlineKeyboardButton(text=f"{n} ({st})", callback_data=f"free:p:{n}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([
        InlineKeyboardButton(text="◀ Кампус", callback_data="camp"),
        InlineKeyboardButton(text="Отмена", callback_data="free:cancel"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _pairs_text(items: list[dict], *, empty: str) -> str:
    if not items:
        return empty
    lines = []
    for p in items[:40]:
        raw_day = p.get("date_iso") or ""
        day = su.fmt_dmy(raw_day) if raw_day and len(raw_day) == 10 else (p.get("day") or raw_day)
        week = f" · нед.{p['week_num']}" if p.get("week_num") else ""
        room = f" · ауд. {p['room']}" if p.get("room") else ""
        lines.append(
            f"• <b>{day}</b>{week} · {p.get('pair_number')} пара · {p.get('time_str') or ''}{room}\n"
            f"  {su.esc(p.get('subject_name') or '—')} · {su.esc(p.get('group_name') or '')}\n"
            f"  {su.esc(p.get('teacher') or '')}"
        )
    more = f"\n\n…ещё {len(items) - 40}" if len(items) > 40 else ""
    return "\n\n".join(lines) + more


@router.callback_query(F.data == "camp")
@router.message(Command("campus"))
async def campus_hub(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Кампус доступен сотрудникам и преподавателям", show_alert=True)
        else:
            await event.answer("Кампус доступен сотрудникам и преподавателям.")
        return
    await state.clear()
    await show(
        event,
        "🚪 <b>Кампус</b>\n"
        "Свободные аудитории, поиск по кабинету, парам преподавателя и расписанию группы.",
        reply_markup=campus_menu_kb(),
    )


@router.message(Command("free"))
@router.callback_query(F.data == "free:start")
async def cmd_free(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Нет доступа", show_alert=True)
        else:
            await event.answer("Команда доступна преподавателям и сотрудникам.")
        return
    await state.set_state(FreeRoomSG.pair)
    await show(
        event,
        "🚪 <b>Свободная аудитория</b>\nВыберите номер пары (сегодня по умолчанию):",
        reply_markup=_pair_kb(),
    )


@router.callback_query(F.data == "free:cancel")
async def free_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await show(call, "Отменено.", reply_markup=campus_menu_kb())


@router.callback_query(FreeRoomSG.pair, F.data.startswith("free:p:"))
async def free_pick_pair(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        pair = int(call.data.split(":")[-1])
    except ValueError:
        await call.answer("Ошибка", show_alert=True)
        return
    await state.update_data(pair=pair)
    await state.set_state(FreeRoomSG.date)
    today = su.today_iso()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Сегодня ({today})", callback_data=f"free:d:{today}")],
            [InlineKeyboardButton(text="Ввести дату YYYY-MM-DD", callback_data="free:d:ask")],
            [
                InlineKeyboardButton(text="◀ Назад", callback_data="free:start"),
                InlineKeyboardButton(text="Отмена", callback_data="free:cancel"),
            ],
        ]
    )
    await show(call, f"Пара <b>{pair}</b>. Какая дата?", reply_markup=kb)


@router.callback_query(FreeRoomSG.date, F.data.startswith("free:d:"))
async def free_pick_date(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        await call.answer("Нет доступа", show_alert=True)
        return
    token = call.data.split(":", 2)[-1]
    if token == "ask":
        await show(call, "Введите дату в формате <code>YYYY-MM-DD</code>:")
        return
    await _reply_free(call, state, user, token)


@router.message(FreeRoomSG.date)
async def free_date_text(message: types.Message, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        return
    day = (message.text or "").strip()
    try:
        su.parse_iso(day)
    except Exception:
        await message.answer("Нужна дата вида <code>2026-11-23</code>")
        return
    await _reply_free(message, state, user, day)


async def _reply_free(
    event: types.Message | types.CallbackQuery,
    state: FSMContext,
    user: User | None,
    day: str,
):
    data = await state.get_data()
    pair = int(data.get("pair") or 1)
    await state.clear()
    async with AsyncSessionLocal() as db:
        try:
            sid = campus.resolve_user_stream_id(user)
            payload = await campus.free_rooms(db, day, pair, sid)
            text = campus.free_rooms_text(payload)
        except Exception as e:
            text = f"Не удалось посчитать: {e}"
    await show(event, text, reply_markup=campus_menu_kb())


@router.callback_query(F.data == "camp:room")
@router.message(Command("room"))
async def camp_room_start(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Нет доступа", show_alert=True)
        else:
            await event.answer("Команда доступна сотрудникам и преподавателям.")
        return
    await state.set_state(CampusSearchSG.room_q)
    await show(
        event,
        "🔎 Введите номер или фрагмент аудитории (например <code>415</code>):\n"
        "Аудитории: 302, 303, 404–406, 411–417, С/зал (спортивный зал).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀ Кампус", callback_data="camp")],
        ]),
    )


@router.message(CampusSearchSG.room_q, F.text)
async def camp_room_query(message: types.Message, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        await state.clear()
        return
    q = (message.text or "").strip()
    await state.clear()
    if len(q) < 1:
        await message.answer("Слишком короткий запрос.")
        return
    async with AsyncSessionLocal() as db:
        try:
            sid = campus.resolve_user_stream_id(user)
            items = await campus.find_by_room(db, q, sid)
            text = f"🔎 Аудитория «{su.esc(q)}» — найдено {len(items)}:\n\n" + _pairs_text(
                items, empty="Ничего не найдено в каталоге потока."
            )
        except Exception as e:
            text = f"Ошибка поиска: {e}"
    await show(message, text, reply_markup=campus_menu_kb())


@router.callback_query(F.data == "camp:teacher")
@router.message(Command("teacher"))
async def camp_teacher_start(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Нет доступа", show_alert=True)
        else:
            await event.answer("Команда доступна сотрудникам и преподавателям.")
        return
    await state.set_state(CampusSearchSG.teacher_q)
    await show(
        event,
        "👩‍🏫 Введите фамилию или ФИО преподавателя:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀ Кампус", callback_data="camp")],
        ]),
    )


@router.message(CampusSearchSG.teacher_q, F.text)
async def camp_teacher_query(message: types.Message, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        await state.clear()
        return
    q = (message.text or "").strip()
    if len(q) < 2:
        await message.answer("Нужно минимум 2 символа.")
        return
    await state.update_data(camp_teacher_q=q)
    await state.set_state(None)
    async with AsyncSessionLocal() as db:
        try:
            week = await su.get_current_academic_week(db)
        except Exception:
            week = 1
    await _show_teacher_week(message, user, q, week, state)


async def _show_teacher_week(event, user: User, query: str, week: int, state: FSMContext):
    async with AsyncSessionLocal() as db:
        try:
            sid = campus.resolve_user_stream_id(user)
            items = await campus.find_by_teacher(db, query, sid, week=week)
            monday, _ = su.week_bounds(week)
            title = query
            teachers = sorted({(p.get("teacher") or "").strip() for p in items if (p.get("teacher") or "").strip()})
            if len(teachers) == 1:
                title = teachers[0]
            text = campus.teacher_week_html(title, week, campus.days_map_from_items(items), su.iso(monday))
            if not items:
                text = f"👩‍🏫 «{su.esc(query)}»\nНа этой неделе пар не найдено."
        except Exception as e:
            text = f"Ошибка поиска: {e}"
    await state.update_data(camp_teacher_q=query)
    await show(event, text, reply_markup=campus_teacher_week_kb(week))


@router.callback_query(F.data.startswith("camp:tw:"))
async def camp_teacher_week(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        await call.answer("Нет доступа", show_alert=True)
        return
    data = await state.get_data()
    query = (data.get("camp_teacher_q") or "").strip()
    if len(query) < 2:
        await call.answer("Сначала найдите преподавателя", show_alert=True)
        return
    try:
        week = int(call.data.removeprefix("camp:tw:"))
    except ValueError:
        await call.answer("Некорректная неделя", show_alert=True)
        return
    await _show_teacher_week(call, user, query, max(1, week), state)


def _campus_groups(user: User | None) -> list[str]:
    if not user:
        return []
    try:
        return campus.campus_group_names(user)
    except Exception:
        return []


async def _show_group_week(event, user: User, idx: int, week: int):
    groups = _campus_groups(user)
    if idx < 0 or idx >= len(groups):
        await show(event, "Группа не найдена.", reply_markup=campus_group_pick_kb(groups))
        return
    group = groups[idx]
    async with AsyncSessionLocal() as db:
        try:
            data = await campus.group_week_schedule(db, group, week)
            text = campus.group_week_html(
                group,
                week,
                data.get("days") or {},
                data.get("monday") or su.iso(su.week_bounds(week)[0]),
            )
        except Exception as e:
            text = f"Ошибка расписания: {e}"
    await show(event, text, reply_markup=campus_group_week_kb(idx, week))


@router.callback_query(F.data == "camp:grp")
@router.message(Command("groupsch"))
async def camp_group_start(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not _can_campus(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Нет доступа", show_alert=True)
        else:
            await event.answer("Команда доступна сотрудникам и преподавателям.")
        return
    await state.clear()
    groups = _campus_groups(user)
    if not groups:
        await show(event, "Нет доступных групп потока.", reply_markup=campus_menu_kb())
        return
    await show(event, "📅 Выберите группу:", reply_markup=campus_group_pick_kb(groups))


@router.callback_query(F.data.startswith("camp:gi:"))
async def camp_group_pick(call: types.CallbackQuery, user: User | None = None):
    if not _can_campus(user):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        idx = int(call.data.removeprefix("camp:gi:"))
    except ValueError:
        await call.answer("Некорректная группа", show_alert=True)
        return
    async with AsyncSessionLocal() as db:
        week = await su.get_current_academic_week(db)
    await _show_group_week(call, user, idx, week)


@router.callback_query(F.data.startswith("camp:gw:"))
async def camp_group_week(call: types.CallbackQuery, user: User | None = None):
    if not _can_campus(user):
        await call.answer("Нет доступа", show_alert=True)
        return
    parts = (call.data or "").split(":")
    if len(parts) != 4:
        await call.answer("Некорректный запрос", show_alert=True)
        return
    try:
        idx = int(parts[2])
        week = int(parts[3])
    except ValueError:
        await call.answer("Некорректная неделя", show_alert=True)
        return
    await _show_group_week(call, user, idx, max(1, week))
