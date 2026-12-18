"""Обзор и статистика + техработы (админ)."""
from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func

from app.core.database import AsyncSessionLocal
from app.core.group_settings import attestation_summary, get_group_setting, set_group_setting, ATTESTATION_LABELS
from app.core.groups import all_group_names
from app.models.models import User, Subject, ScheduleItem, Homework, SubjectMaterial, Attendance, SystemSetting
from app.bot.keyboards import admin_back_kb
from app.bot.states import MntSG
from app.services import schedule_utils as su

router = Router(name="admin-statistics")


async def _stats_html() -> str:
    async with AsyncSessionLocal() as session:
        students_cnt = (await session.execute(
            select(func.count(User.id))
        )).scalar() or 0
        
        authed_cnt = (await session.execute(
            select(func.count(User.id)).where(User.tg_id.isnot(None))
        )).scalar() or 0
        
        subjects_cnt = (await session.execute(
            select(func.count(Subject.id))
        )).scalar() or 0
        
        schedule_dates = (await session.execute(
            select(func.count(func.distinct(ScheduleItem.date_iso))).where(ScheduleItem.date_iso.isnot(None))
        )).scalar() or 0
        
        hw_active = (await session.execute(
            select(func.count(Homework.id)).where(Homework.archived == False)  # noqa: E712
        )).scalar() or 0
        
        hw_archived = (await session.execute(
            select(func.count(Homework.id)).where(Homework.archived == True)  # noqa: E712
        )).scalar() or 0
        
        materials_cnt = (await session.execute(
            select(func.count(SubjectMaterial.id))
        )).scalar() or 0
        
        day_iso = su.today_iso()
        att_cnt = (await session.execute(
            select(func.count(Attendance.id)).where(Attendance.date == day_iso)
        )).scalar() or 0
        
        m_mode = (await session.execute(
            select(SystemSetting).where(SystemSetting.key == "maintenance")
        )).scalar_one_or_none()
        
        att_label = await attestation_summary(session)
    
    return "\n".join([
        "📊 <b>Обзор и статистика</b>",
        "",
        f"👥 Студентов: <b>{students_cnt}</b> (авторизовано: {authed_cnt})",
        f"📐 Дисциплин: <b>{subjects_cnt}</b>",
        f"📅 Дней с расписанием: <b>{schedule_dates}</b>",
        f"📚 ДЗ: активных <b>{hw_active}</b> • в архиве <b>{hw_archived}</b>",
        f"📖 Материалов: <b>{materials_cnt}</b>",
        f"📋 Сегодня ответили о посещаемости: {att_cnt}/{authed_cnt}",
        f"🛠 Тех. работы: <b>{'ВКЛ' if m_mode and m_mode.value == 'true' else 'ВЫКЛ'}</b>",
        f"⚠️ Контрольная неделя: <b>{su.esc(att_label)}</b>",
    ])


@router.callback_query(F.data == "adm:st")
async def cb_stats_view(call: types.Message | types.CallbackQuery, state: FSMContext | None = None, is_owner: bool = False):
    """Принимает и CallbackQuery (кнопка), и Message (из FSM-флоу техработ)."""
    is_call = isinstance(call, types.CallbackQuery)
    text = await _stats_html()
    rows = []
    if is_owner:  # техработы и контрольная неделя — только создатель
        rows.append([
            types.InlineKeyboardButton(text="🛠 Тех. работы", callback_data="adm:mnt"),
            types.InlineKeyboardButton(text="⚠️ Контрольная", callback_data="adm:exam"),
        ])
    rows += [
        [types.InlineKeyboardButton(text="🔄 Обновить", callback_data="adm:st")],
        [types.InlineKeyboardButton(text="◀ Админ-панель", callback_data="adm")],
    ]
    target = call.message if is_call else call
    await target.answer(text, reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows))
    if is_call:
        await call.answer()


@router.callback_query(F.data == "adm:mnt")
async def cb_maintenance_toggle(call: types.CallbackQuery, state: FSMContext, is_owner: bool = False):
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        m_mode = (await session.execute(
            select(SystemSetting).where(SystemSetting.key == "maintenance")
        )).scalar_one_or_none()
        
        if m_mode and m_mode.value == "true":
            m_mode.value = "false"
            await session.commit()
            await call.answer("Тех. работы выключены")
            await cb_stats_view(call, is_owner=True)
            return
        
        await state.set_state(MntSG.until)
        await call.message.edit_text(
            "🛠 Введите дату и время окончания тех. работ в формате <code>DD.MM.YYYY ЧЧ:ММ</code>\n"
            "или отправьте «-», чтобы включить бессрочно.\n<i>/cancel — отмена</i>"
        )
        await call.answer()


@router.callback_query(F.data == "adm:exam")
async def cb_exam_toggle(call: types.CallbackQuery, is_owner: bool = False):
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        groups = all_group_names()
        current = await get_group_setting(session, "attestation_mode", groups[0] if groups else None, "none")
        modes = ["none", "prep", "active"]
        idx = modes.index(current) if current in modes else 0
        new = modes[(idx + 1) % len(modes)]
        await set_group_setting(session, "attestation_mode", None, new)
        await session.commit()
    
    await call.answer(f"Контрольная неделя (все группы): {ATTESTATION_LABELS[new]}")
    await cb_stats_view(call, is_owner=True)


@router.message(MntSG.until, F.text & ~F.text.startswith("/"))
async def fsm_maintenance_until(message: types.Message, state: FSMContext, is_owner: bool = False):
    text = (message.text or "").strip()
    if not is_owner:
        await state.clear()
        await message.answer("⛔ Техработы может включать только создатель проекта.")
        return
    
    async with AsyncSessionLocal() as session:
        if text in ("-", "—"):
            m_mode = (await session.execute(
                select(SystemSetting).where(SystemSetting.key == "maintenance")
            )).scalar_one_or_none()
            if m_mode:
                m_mode.value = "true"
            else:
                session.add(SystemSetting(key="maintenance", value="true"))
            await session.commit()
            await state.clear()
            await message.answer("🛠 Тех. работы включены <b>бессрочно</b>. Выключить — в статистике.")
            await cb_stats_view(message, is_owner=True)
            return
        
        # Парсинг даты DD.MM.YYYY ЧЧ:ММ
        try:
            parts = text.split()
            if len(parts) != 2:
                raise ValueError
            d_part, t_part = parts
            d, m, y = [int(x) for x in d_part.split(".")]
            hh, mm = [int(x) for x in t_part.split(":")]
            # Дополнительная валидация
            from datetime import datetime
            dt = datetime(y, m, d, hh, mm)
            until_str = dt.strftime("%d.%m.%Y %H:%M")
        except Exception:
            await message.answer("⚠️ Формат: DD.MM.YYYY ЧЧ:ММ (например, 25.10.2026 18:00) или «-»:")
            return
        
        m_mode = (await session.execute(
            select(SystemSetting).where(SystemSetting.key == "maintenance")
        )).scalar_one_or_none()
        if m_mode:
            m_mode.value = "true"
        else:
            session.add(SystemSetting(key="maintenance", value="true"))
        
        m_until = (await session.execute(
            select(SystemSetting).where(SystemSetting.key == "maint_until")
        )).scalar_one_or_none()
        if m_until:
            m_until.value = until_str
        else:
            session.add(SystemSetting(key="maint_until", value=until_str))
        
        await session.commit()
        await state.clear()
        await message.answer(f"🛠 Тех. работы включены до <b>{until_str}</b>.")
        await cb_stats_view(message, is_owner=True)
