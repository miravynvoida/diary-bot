"""Онбординг преподавателя: критерии автомата после привязки Telegram."""
from __future__ import annotations

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from app.bot.handlers.menu import render_main_menu
from app.bot.states import TeacherReqSG
from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, SubjectRequirement

router = Router()


async def start_teacher_avtomat(message: types.Message, state: FSMContext, user: User):
    async with AsyncSessionLocal() as session:
        subjects = (
            await session.execute(
                select(Subject).where(Subject.teacher_user_id == user.id).order_by(Subject.name)
            )
        ).scalars().all()
        # уникальные по имени
        seen: set[str] = set()
        uniq: list[Subject] = []
        for s in subjects:
            key = s.name.strip().lower()
            if key in seen:
                continue
            seen.add(key)
            uniq.append(s)

    if not uniq:
        await message.answer(
            "К вам пока не привязаны дисциплины — критерии автомата можно задать позже в админке.\n"
            "Открываю меню."
        )
        async with AsyncSessionLocal() as session:
            await render_main_menu(message, user, session)
        return

    rows = [
        [types.InlineKeyboardButton(text=f"{s.emoji or '📘'} {s.name}"[:60], callback_data=f"tav:s:{s.id}")]
        for s in uniq[:20]
    ]
    rows.append([types.InlineKeyboardButton(text="⏭ Пропустить", callback_data="tav:skip")])
    await state.set_state(TeacherReqSG.pick_subject)
    await state.update_data(teacher_id=user.id)
    await message.answer(
        "Выберите дисциплину для критериев автомата:",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data == "tav:skip")
async def tav_skip(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.clear()
    await call.answer("Ок")
    if user:
        async with AsyncSessionLocal() as session:
            try:
                await call.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            await render_main_menu(call.message, user, session)


@router.callback_query(F.data.startswith("tav:s:"), TeacherReqSG.pick_subject)
async def tav_pick(call: types.CallbackQuery, state: FSMContext):
    try:
        sid = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    await state.update_data(subject_id=sid)
    await state.set_state(TeacherReqSG.min_grade)
    await call.message.answer(
        "Минимальный средний балл для автомата?\n"
        "Например: <b>4.0</b> или <b>—</b> / <b>пропуск</b>, если не важно."
    )
    await call.answer()


@router.message(TeacherReqSG.min_grade, F.text)
async def tav_grade(message: types.Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".")
    if raw in ("—", "-", "нет", "пропуск", "skip", ""):
        min_grade = 0.0
    else:
        try:
            min_grade = float(raw)
        except ValueError:
            await message.answer("Введите число вроде 4.0 или «пропуск»:")
            return
    await state.update_data(min_grade=min_grade)
    await state.set_state(TeacherReqSG.min_attendance)
    await message.answer(
        "Минимальная посещаемость в %?\n"
        "Например: <b>75</b> или <b>пропуск</b>."
    )


@router.message(TeacherReqSG.min_attendance, F.text)
async def tav_att(message: types.Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw.lower() in ("—", "-", "нет", "пропуск", "skip", ""):
        min_att = 0
    else:
        try:
            min_att = int(raw.replace("%", "").strip())
        except ValueError:
            await message.answer("Введите целое число 0–100 или «пропуск»:")
            return
    await state.update_data(min_attendance=max(0, min(100, min_att)))
    await state.set_state(TeacherReqSG.other)
    await message.answer(
        "Другие условия автомата одним сообщением "
        "(контрольные, тетрадь, доклад…) или напишите <b>нет</b>:"
    )


@router.message(TeacherReqSG.other, F.text)
async def tav_other(message: types.Message, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    sid = data.get("subject_id")
    if not sid:
        await state.clear()
        await message.answer("Сессия устарела. /start")
        return
    other = (message.text or "").strip()
    if other.lower() in ("нет", "—", "-", "skip", "пропуск"):
        other = ""
    async with AsyncSessionLocal() as session:
        req = (
            await session.execute(select(SubjectRequirement).where(SubjectRequirement.subject_id == sid))
        ).scalar_one_or_none()
        if req:
            req.min_grade = float(data.get("min_grade") or 0)
            req.min_attendance = int(data.get("min_attendance") or 0)
            req.conditions_text = other[:500]
        else:
            session.add(
                SubjectRequirement(
                    subject_id=sid,
                    min_grade=float(data.get("min_grade") or 0),
                    min_attendance=int(data.get("min_attendance") or 0),
                    conditions_text=other[:500],
                )
            )
        await session.commit()
        u = user or (await session.get(User, data.get("teacher_id")))
    await state.clear()
    await message.answer("✅ Критерии автомата сохранены.")
    kb = types.InlineKeyboardMarkup(
        inline_keyboard=[
            [types.InlineKeyboardButton(text="Ещё дисциплина", callback_data="tav:again")],
            [types.InlineKeyboardButton(text="В меню", callback_data="tav:skip")],
        ]
    )
    await message.answer("Добавить критерии к другой дисциплине?", reply_markup=kb)
    if u:
        await state.update_data(teacher_id=u.id)


@router.callback_query(F.data == "tav:again")
async def tav_again(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    tid = data.get("teacher_id") or (user.id if user else None)
    if not tid:
        await call.answer("Нет данных")
        return
    async with AsyncSessionLocal() as session:
        u = await session.get(User, tid)
    if not u:
        await call.answer("Не найден")
        return
    await call.answer()
    await start_teacher_avtomat(call.message, state, u)
