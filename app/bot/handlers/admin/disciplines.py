"""Управление дисциплинами (админ)."""
from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func

from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, Lesson, Homework, SubjectMaterial, Grade
from app.bot.keyboards import admin_back_kb
from app.bot.states import DiscEdSG, DiscNewSG
from app.services import schedule_utils as su

router = Router(name="admin-disciplines")


async def _discipline_usage(session, subject_id: int) -> dict:
    """Статистика использования дисциплины."""
    schedule = (await session.execute(
        select(func.count(Lesson.id)).where(Lesson.subject_id == subject_id)
    )).scalar() or 0
    homework = (await session.execute(
        select(func.count(Homework.id)).where(Homework.subject_id == subject_id)
    )).scalar() or 0
    materials = (await session.execute(
        select(func.count(SubjectMaterial.id)).where(SubjectMaterial.subject_id == subject_id)
    )).scalar() or 0
    grades = (await session.execute(
        select(func.count(Grade.id)).join(Lesson, Grade.lesson_id == Lesson.id).where(Lesson.subject_id == subject_id)
    )).scalar() or 0
    return {"schedule": schedule, "homework": homework, "textbooks": materials, "grades": grades}


def _discipline_html(subj: Subject, usage: dict) -> str:
    return (
        f"📐 {subj.emoji} <b>{su.esc(subj.name)}</b>\n"
        f"👩‍🏫 {su.esc(subj.teacher or '—')}\n\n"
        f"Использование: расписание {usage['schedule']} • ДЗ {usage['homework']} • "
        f"материалы {usage['textbooks']} • оценки {usage['grades']}"
    )


def _discipline_kb(subj: Subject) -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="✏️ Название", callback_data=f"adm:di:f:{subj.id}:name"),
            types.InlineKeyboardButton(text="😀 Эмодзи", callback_data=f"adm:di:f:{subj.id}:emoji"),
        ],
        [
            types.InlineKeyboardButton(text="👩‍🏫 Преподаватель", callback_data=f"adm:di:f:{subj.id}:teacher"),
            types.InlineKeyboardButton(text="🗑 Удалить", callback_data=f"adm:di:delc:{subj.id}"),
        ],
        [types.InlineKeyboardButton(text="◀ К списку", callback_data="adm:disc")],
    ])


@router.callback_query(F.data == "adm:disc")
async def cb_disciplines_list(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        subjects = (await session.execute(
            select(Subject).order_by(Subject.name)
        )).scalars().all()
    
    rows = []
    for s in subjects:
        rows.append([types.InlineKeyboardButton(text=f"{s.emoji} {s.name}", callback_data=f"adm:di:{s.id}")])
    rows.append([types.InlineKeyboardButton(text="➕ Добавить дисциплину", callback_data="adm:di:add")])
    rows.append([types.InlineKeyboardButton(text="◀ Админ-панель", callback_data="adm")])
    
    await call.message.answer("📐 <b>Дисциплины</b>", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data == "adm:di:add")
async def cb_disc_add(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(DiscNewSG.name)
    await call.message.answer("➕ Введите название дисциплины:\n<i>/cancel — отмена</i>")
    await call.answer()


@router.message(DiscNewSG.name, F.text & ~F.text.startswith("/"))
async def fsm_disc_add_name(message: types.Message, state: FSMContext):
    name = (message.text or "").strip()
    async with AsyncSessionLocal() as session:
        existing = (await session.execute(
            select(Subject).where(Subject.name == name)
        )).scalar_one_or_none()
        if existing:
            await message.answer("⚠️ Такая дисциплина уже есть. Введите другое название:")
            return
    await state.update_data(name=name)
    await state.set_state(DiscNewSG.emoji)
    await message.answer("😀 Введите эмодзи дисциплины или «-» для стандартного (📚):")


@router.message(DiscNewSG.emoji, F.text)
async def fsm_disc_add_emoji(message: types.Message, state: FSMContext):
    emoji = (message.text or "").strip()
    await state.update_data(emoji=None if emoji == "-" else emoji[:4])
    await state.set_state(DiscNewSG.teacher)
    await message.answer("👩‍🏫 Введите преподавателя (Фамилия И.О.) или «-»:")


@router.message(DiscNewSG.teacher, F.text)
async def fsm_disc_add_teacher(message: types.Message, state: FSMContext):
    teacher = (message.text or "").strip()
    data = await state.get_data()
    
    async with AsyncSessionLocal() as session:
        session.add(Subject(
            name=data["name"],
            emoji=data.get("emoji") or "📚",
            teacher=None if teacher == "-" else teacher,
        ))
        await session.commit()
    
    await state.clear()
    await message.answer("✅ Дисциплина добавлена.")
    await cb_disciplines_list(message)


@router.callback_query(F.data.startswith("adm:di:f:"))
async def cb_disc_edit_field(call: types.CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    try:
        subject_id, field = int(parts[3]), parts[4]
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj:
            await call.answer("Не найдена", show_alert=True)
            return
    
    await state.set_state(DiscEdSG.input)
    await state.update_data(subject_id=subject_id, field=field)
    prompts = {
        "name": "✏️ Введите новое название дисциплины:",
        "emoji": "😀 Введите новый эмодзи:",
        "teacher": "👩‍🏫 Введите преподавателя (или «-» чтобы убрать):",
    }
    await call.message.edit_text(prompts[field])
    await call.answer()


@router.message(DiscEdSG.input, F.text & ~F.text.startswith("/"))
async def fsm_disc_edit_input(message: types.Message, state: FSMContext):
    data = await state.get_data()
    subject_id, field = data.get("subject_id"), data.get("field")
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj:
            await state.clear()
            await message.answer("⚠️ Дисциплина не найдена.")
            return
        
        value = (message.text or "").strip()
        if field == "name":
            subj.name = value
        elif field == "emoji":
            subj.emoji = value[:4] or "📚"
        elif field == "teacher":
            subj.teacher = None if value == "-" else value
        
        await session.commit()
        usage = await _discipline_usage(session, subject_id)
    
    await state.clear()
    await message.answer("✅ Сохранено.\n\n" + _discipline_html(subj, usage), reply_markup=_discipline_kb(subj))


@router.callback_query(F.data.startswith("adm:di:delc:"))
async def cb_disc_del_confirm(call: types.CallbackQuery):
    try:
        subject_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj:
            await call.answer("Не найдена", show_alert=True)
            return
        
        usage = await _discipline_usage(session, subject_id)
        total = sum(usage.values())
        
        if total:
            await call.message.edit_text(
                _discipline_html(subj, usage) + "\n\n⚠️ Нельзя удалить: дисциплина используется (см. использование выше).",
                reply_markup=_discipline_kb(subj),
            )
            await call.answer()
            return
    
    await call.message.edit_text(
        f"🗑 Удалить дисциплину <b>{su.esc(subj.name)}</b>?",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"adm:di:del:{subject_id}")],
            [types.InlineKeyboardButton(text="◀ Отмена", callback_data=f"adm:di:{subject_id}")],
        ]),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:di:del:"))
async def cb_disc_delete(call: types.CallbackQuery):
    try:
        subject_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if subj:
            await session.delete(subj)
            await session.commit()
    
    await call.answer("Удалена")
    await cb_disciplines_list(call)


@router.callback_query(F.data.startswith("adm:di:"))
async def cb_disc_view(call: types.CallbackQuery):
    try:
        subject_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj:
            await call.answer("Не найдена", show_alert=True)
            return
        usage = await _discipline_usage(session, subject_id)
    
    await call.message.answer(_discipline_html(subj, usage), reply_markup=_discipline_kb(subj))
    await call.answer()
