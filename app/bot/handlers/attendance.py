"""Опрос посещаемости (бот): «Буду на всех» / «Опоздаю» / «Буду частично» / «Меня не будет».

Опоздаю и частично — следом раскрывается выбор пар (правка той же клавиатуры), «не будет» — список популярных причин
(необязательно: можно «Без объяснения» или написать свою)."""
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.models.models import User, Attendance
from app.bot.keyboards import attendance_kb, attendance_pick_kb, attendance_reason_kb
from app.bot.states import AttSG
from app.services import campus_schedule as campus
from app.services import schedule_utils as su
from app.services.schedule_utils import get_day_lessons, lessons_dicts
from app.services.attendance_utils import (
    POPULAR_REASONS, AttendanceError, save_attendance, loads_pairs, describe, clean_reason,
)

router = Router()

SAVED_HINT = "\n<i>Ответ можно изменить до конца последней пары.</i>"


def _parse_day(raw: str) -> str | None:
    """'20261101' -> '2026-11-01'"""
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return None


async def _edit_or_answer(call: types.CallbackQuery, text: str, reply_markup=None) -> None:
    """Перезаписывает сообщение опроса; новый answer — только если сообщение уже нельзя править."""
    try:
        await call.message.edit_text(text, reply_markup=reply_markup)
        return
    except Exception as e:
        # Повторный клик с тем же текстом → Telegram: "message is not modified" — это не ошибка
        if "message is not modified" in str(e).lower():
            return
    try:
        await call.message.edit_reply_markup(reply_markup=reply_markup)
    except Exception as e:
        if "message is not modified" in str(e).lower():
            return
        try:
            await call.message.answer(text, reply_markup=reply_markup)
        except Exception:
            pass


async def _lessons(user: User, day_iso: str) -> list[dict]:
    async with AsyncSessionLocal() as session:
        return lessons_dicts(await get_day_lessons(session, day_iso, user.group_name))


async def _save(user: User, day_iso: str, status: str, pairs=None, reason=None) -> Attendance | None:
    async with AsyncSessionLocal() as session:
        try:
            return await save_attendance(session, user, day_iso, status, pairs, reason)
        except AttendanceError:
            return None


async def ask_attendance(bot_message_target, user: User, day_iso: str, note: str = ""):
    """Отправить опрос посещаемости (используется и тиком, и ручным вызовом)."""
    async with AsyncSessionLocal() as session:
        if not await feature_enabled(session, "attendance", user.group_name):
            return False
        lessons = lessons_dicts(await get_day_lessons(session, day_iso, user.group_name))
    if not lessons:
        return False
    wd = su.WEEKDAYS_FULL[su.parse_iso(day_iso).weekday()]
    text = (
        f"👋 <b>{su.esc(wd)}, {su.fmt_dmy(day_iso)}</b> — {len(lessons)} пар(ы). "
        f"Первая — в {lessons[0]['start_time']}.\n"
        + (note + "\n" if note else "")
        + "Будешь ли ты на парах? Ответ видят староста и админы.\n"
        + SAVED_HINT.strip()
    )
    await bot_message_target.answer(text, reply_markup=attendance_kb(day_iso))
    return True


async def _need_user(call: types.CallbackQuery, user: User | None) -> bool:
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return False
    return True


@router.callback_query(F.data == "att:ask")
@router.message(Command("attendance"))
async def cb_att_ask(event: types.Message | types.CallbackQuery, user: User | None = None):
    if user is None:
        if isinstance(event, types.CallbackQuery):
            await event.answer("Сначала /start", show_alert=True)
        else:
            await event.answer("Сначала введи /start для авторизации.")
        return
    if campus.is_teacher_bot(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Опрос — раздел студентов", show_alert=True)
        else:
            await event.answer("Опрос посещаемости доступен студентам.")
        return
    target = event.message if isinstance(event, types.CallbackQuery) else event
    ok = await ask_attendance(target, user, su.today_iso())
    if isinstance(event, types.CallbackQuery):
        await event.answer("Сегодня опроса нет" if not ok else "")
    elif not ok:
        await event.answer("🎉 Сегодня пар нет (или опрос выключен для группы).")


@router.callback_query(F.data.startswith("att:reset:"))
async def cb_att_reset(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    day_iso = _parse_day(call.data.split(":")[2])
    if not day_iso:
        await call.answer()
        return
    await state.clear()
    async with AsyncSessionLocal() as session:
        rec = (await session.execute(
            select(Attendance).where(Attendance.student_id == user.id, Attendance.date == day_iso)
        )).scalar_one_or_none()
        if rec:
            await session.delete(rec)
            await session.commit()
    await _edit_or_answer(
        call,
        "🗑 Ответ сброшен. Можешь ответить заново:" + SAVED_HINT,
        reply_markup=attendance_kb(day_iso),
    )
    await call.answer("Сброшено")


@router.callback_query(F.data.startswith("att:back:"))
async def cb_att_back(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    day_iso = _parse_day(call.data.split(":")[2]) or su.today_iso()
    await state.clear()
    try:
        await call.message.edit_reply_markup(reply_markup=attendance_kb(day_iso))
    except Exception:
        pass
    await call.answer()


async def _open_pick(call: types.CallbackQuery, state: FSMContext, user: User, mode: str):
    day_iso = _parse_day(call.data.split(":")[2]) or su.today_iso()
    lessons = await _lessons(user, day_iso)
    if not lessons:
        await call.answer("Сегодня пар нет", show_alert=True)
        return
    await state.update_data(att_date=day_iso, att_chosen=[], att_mode=mode)
    await state.set_state(AttSG.pick)
    title = "⏰ <b>На какие пары опоздаешь?</b>" if mode == "late" else "⚖️ <b>Какие пары пропустишь?</b>"
    await call.message.edit_text(title, reply_markup=attendance_pick_kb(day_iso, lessons, [], mode))
    await call.answer()


@router.callback_query(F.data.startswith("att:late:"))
async def cb_att_late(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if await _need_user(call, user):
        await _open_pick(call, state, user, "late")


@router.callback_query(F.data.startswith("att:partial:"))
async def cb_att_partial(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if await _need_user(call, user):
        await _open_pick(call, state, user, "partial")


@router.callback_query(F.data.startswith("att:t:"))
async def cb_att_toggle_pair(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    try:
        pair_no = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    data = await state.get_data()
    day_iso = data.get("att_date") or su.today_iso()
    mode = data.get("att_mode") or "partial"
    chosen = list(data.get("att_chosen", []))
    if pair_no in chosen:
        chosen.remove(pair_no)
    else:
        chosen.append(pair_no)
    await state.update_data(att_date=day_iso, att_chosen=chosen, att_mode=mode)
    await state.set_state(AttSG.pick)
    lessons = await _lessons(user, day_iso)
    try:
        await call.message.edit_reply_markup(reply_markup=attendance_pick_kb(day_iso, lessons, chosen, mode))
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("att:ok:"))
async def cb_att_ok(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    data = await state.get_data()
    day_iso = data.get("att_date") or _parse_day(call.data.split(":")[2]) or su.today_iso()
    chosen, mode = data.get("att_chosen", []), data.get("att_mode") or "partial"
    if not chosen:
        await call.answer("Выбери хотя бы одну пару или вернись назад", show_alert=True)
        return
    rec = await _save(user, day_iso, mode, chosen)
    await state.clear()
    if rec is None:
        await call.answer("Не удалось сохранить", show_alert=True)
        return
    await _edit_or_answer(call, f"{su.esc(describe(rec))}{SAVED_HINT}", reply_markup=attendance_kb(day_iso))
    await call.answer("Сохранено!")


# --- «Меня не будет»: причина необязательна -------------------------------------------------

@router.callback_query(F.data.startswith("att:none:"))
async def cb_att_none(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    day_iso = _parse_day(call.data.split(":")[2]) or su.today_iso()
    await state.update_data(att_date=day_iso)
    await call.message.edit_text(
        "❌ <b>Меня не будет.</b>\nМожно указать причину — это необязательно:",
        reply_markup=attendance_reason_kb(day_iso),
    )
    await call.answer()


@router.callback_query(F.data.startswith("att:r:"))
async def cb_att_reason(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    """att:r:{day}:{i|o|x} — готовая причина (индекс) / своя / без объяснения."""
    if not await _need_user(call, user):
        return
    parts = call.data.split(":")
    day_iso = _parse_day(parts[2]) if len(parts) > 2 else None
    choice = parts[3] if len(parts) > 3 else "x"
    day_iso = day_iso or su.today_iso()

    if choice == "o":
        await state.update_data(att_date=day_iso)
        await state.set_state(AttSG.reason)
        await call.message.edit_text("✍️ Напиши причину одним сообщением (до 120 символов):")
        await call.answer()
        return

    reason = None
    if choice.isdigit() and int(choice) < len(POPULAR_REASONS):
        reason = POPULAR_REASONS[int(choice)]
    rec = await _save(user, day_iso, "none", None, reason)
    await state.clear()
    if rec is None:
        await call.answer("Не удалось сохранить", show_alert=True)
        return
    await _edit_or_answer(call, f"{su.esc(describe(rec))}{SAVED_HINT}", reply_markup=attendance_kb(day_iso))
    await call.answer("Записано")


@router.message(AttSG.reason, F.text & ~F.text.startswith("/"))
async def msg_att_reason(message: types.Message, state: FSMContext, user: User | None = None):
    if user is None:
        await state.clear()
        return
    data = await state.get_data()
    day_iso = data.get("att_date") or su.today_iso()
    rec = await _save(user, day_iso, "none", None, clean_reason(message.text))
    await state.clear()
    if rec is None:
        await message.answer("Не удалось сохранить, попробуй ещё раз: /attendance")
        return
    await message.answer(f"{su.esc(describe(rec))}{SAVED_HINT}", reply_markup=attendance_kb(day_iso))


@router.callback_query(F.data.startswith("att2:"))
async def cb_att_pair_answer(call: types.CallbackQuery, user: User | None = None):
    """Ответ по конкретной паре из повторного опроса: att2:{y|n}:{pair}:{day}"""
    if not await _need_user(call, user):
        return
    parts = call.data.split(":")
    if len(parts) != 4:
        await call.answer()
        return
    will, pair_raw, day_raw = parts[1], parts[2], parts[3]
    day_iso = _parse_day(day_raw) or su.today_iso()
    try:
        pair_no = int(pair_raw)
    except ValueError:
        await call.answer()
        return

    async with AsyncSessionLocal() as session:
        rec = (await session.execute(
            select(Attendance).where(Attendance.student_id == user.id, Attendance.date == day_iso)
        )).scalar_one_or_none()
        if rec and rec.status in ("none", "sick", "late"):
            await call.answer(f"Ты уже ответил(а): {describe(rec)}. Измени ответ в опросе (/attendance).", show_alert=True)
            return
        missing = loads_pairs(rec.missing_pairs) if rec else []
        # Идемпотентность: повторный клик по той же паре не меняет и не спамит
        if will == "n" and pair_no in missing:
            await call.answer(f"Уже отмечено: пропустишь {pair_no} пару")
            return
        if will == "y" and pair_no not in missing and rec and rec.status == "full":
            await call.answer(f"Уже отмечено: будешь на {pair_no} паре")
            return
        if will == "n" and pair_no not in missing:
            missing.append(pair_no)
        if will == "y" and pair_no in missing:
            missing.remove(pair_no)
        if missing:
            rec = await save_attendance(session, user, day_iso, "partial", missing)
        else:
            rec = await save_attendance(session, user, day_iso, "full")

    note = f"❌ Записал: пропустишь {pair_no} пару." if will == "n" else f"✅ Записал: будешь на {pair_no} паре."
    await _edit_or_answer(call, f"{note}{SAVED_HINT}", reply_markup=attendance_kb(day_iso))
    await call.answer("Ок")


@router.callback_query(F.data.startswith("att:full:"))
async def cb_att_full(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _need_user(call, user):
        return
    day_iso = _parse_day(call.data.split(":")[2]) or su.today_iso()
    rec = await _save(user, day_iso, "full")
    await state.clear()
    if rec is None:
        await call.answer("Не удалось сохранить", show_alert=True)
        return
    await _edit_or_answer(call, f"{su.esc(describe(rec))}{SAVED_HINT}", reply_markup=attendance_kb(day_iso))
    await call.answer("Ответ сохранён!")
