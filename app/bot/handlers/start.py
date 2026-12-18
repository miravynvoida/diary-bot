import re
from datetime import datetime
from aiogram import Router, types, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select, or_

from app.core.config import ADMIN_IDS, WEBAPP_URL, MSK
from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, Lesson, Grade, SystemSetting, Homework, ScheduleItem, Attendance, SubjectMaterial, HomeworkDone
from app.core.config import PAIR_SLOTS
from app.api.schedule import get_live_status

router = Router()

class AuthStates(StatesGroup):
    waiting_fio = State()
    waiting_code = State()

def get_main_menu_keyboard(user: User):
    from app.bot.keyboards import main_menu_kb
    is_admin = user.role in ("admin", "uch_otdel", "director", "founder") or (
        user.tg_id and user.tg_id in ADMIN_IDS
    )
    return main_menu_kb(is_admin, user.tg_id, user.group_name, role=user.role, user=user)

@router.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    tg_id = message.from_user.id

    async with AsyncSessionLocal() as session:
        # Проверяем, авторизован ли пользователь по tg_id
        res = await session.execute(select(User).where(User.tg_id == tg_id))
        user = res.scalar_one_or_none()

        # Авто-привязка супер-админов
        if not user and tg_id in ADMIN_IDS:
            from app.core.config import OWNER_IDS
            user = User(
                tg_id=tg_id,
                full_name="Создатель" if tg_id in OWNER_IDS else f"Администратор {tg_id}",
                role="student" if tg_id in OWNER_IDS else "uch_otdel",
                is_vip=False,
                group_name="all",
            )
            session.add(user)
            await session.commit()

        # Если не авторизован — запускаем онбординг
        if not user:
            await message.answer(
                "👋 **Привет!**\n\n"
                "Это электронный дневник.\n\n"
                "🔍 Чтобы войти, введи свою **фамилию** (или ФИО полностью):",
                parse_mode="Markdown"
            )
            await state.set_state(AuthStates.waiting_fio)
            return

        # Проверка блокировки
        if user.is_blocked and user.role != "admin" and (not user.tg_id or user.tg_id not in ADMIN_IDS):
            await message.answer(
                "⛔ **Ваш аккаунт заблокирован администратором.**\n\n"
                "Доступ к функциям бота и электронному дневнику ограничен.\n"
                "По вопросам разблокировки обратитесь к старосте или в деканат.",
                parse_mode="Markdown"
            )
            return

        # Пользователь авторизован — показываем личное меню с живым статусом
        await show_student_home(message, user, session)

@router.message(AuthStates.waiting_fio, F.text & ~F.text.startswith("/"))
async def process_fio_lookup(message: types.Message, state: FSMContext):
    query_text = message.text.strip().lower()
    async with AsyncSessionLocal() as session:
        # Ищем совпадения по фамилии среди обеих групп
        users = (await session.execute(select(User))).scalars().all()
        matched = []
        for u in users:
            surname = u.full_name.split()[0].lower()
            if query_text in u.full_name.lower() or query_text == surname:
                matched.append(u)

        if not matched:
            await message.answer(
                "❌ Студент с такой фамилией не найден в списках групп Р 26-1 и Р 26-2.\n\n"
                "Проверь написание и попробуй ещё раз, либо обратись к старосте:",
                parse_mode="Markdown"
            )
            return

        if len(matched) > 1:
            # Если несколько однофамильцев
            names_text = "\n".join([f"• {u.full_name} ({u.group_name})" for u in matched])
            await message.answer(
                f"Найдено несколько совпадений:\n{names_text}\n\nПожалуйста, введи ФИО более полно:",
                parse_mode="Markdown"
            )
            return

        found_user = matched[0]
        if found_user.tg_id and found_user.tg_id != message.from_user.id:
            await message.answer(
                f"⚠️ Студент **{found_user.full_name}** уже привязан к другому Telegram-аккаунту.\n"
                "Если это ты — обратись к старосте для сброса привязки.",
                parse_mode="Markdown"
            )
            await state.clear()
            return

        await state.update_data(target_user_id=found_user.id)
        await state.set_state(AuthStates.waiting_code)

        group_badge = f"🏛 **Группа: {found_user.group_name}**"
        await message.answer(
            f"✅ Найдено: **{found_user.full_name}**\n"
            f"{group_badge}\n\n"
            f"🔑 Теперь введи твой индивидуальный **6-значный код входа**\n"
            f"*(код выдается старостой группы)*:",
            parse_mode="Markdown"
        )

@router.message(AuthStates.waiting_code, F.text & ~F.text.startswith("/"))
async def process_code_verify(message: types.Message, state: FSMContext):
    data = await state.get_data()
    user_id = data.get("target_user_id")
    if not user_id:
        await state.clear()
        await message.answer("⚠️ Сессия устарела. Нажми /start.")
        return

    code_entered = message.text.strip().upper()

    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user:
            await state.clear()
            await message.answer("Студент не найден. Нажми /start.")
            return

        # Проверка кода
        if user.code and user.code.upper() != code_entered:
            await message.answer("❌ **Неверный код доступа.** Попробуй ещё раз:", parse_mode="Markdown")
            return

        # Привязываем Telegram ID к найденному студенту
        user.tg_id = message.from_user.id
        await session.commit()
        await state.clear()

        await message.answer(
            f"🎉 **Успешная авторизация!**\n\n"
            f"Студент: **{user.full_name}**\n"
            f"Учебная группа: **{user.group_name}**\n"
            f"Статус: **{'👑 VIP-студент' if user.is_vip else '🎓 Студент'}**\n\n"
            f"Теперь тебе доступно расписание, журнал успеваемости и ДЗ твоей группы.",
            parse_mode="Markdown"
        )
        await show_student_home(message, user, session)

async def show_student_home(message: types.Message, user: User, session):
    # Единое ролевое меню (студент / преподаватель / уч. отдел / …)
    from app.bot.handlers.menu import render_main_menu
    await render_main_menu(message, user, session)

# Callback-хэндлеры для кнопок меню
@router.callback_query(F.data == "btn_sch_today")
async def cb_sch_today(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
        today_code = weekday_ru[datetime.now(MSK).weekday()]

        pairs = (await session.execute(
            select(ScheduleItem).where(
                ScheduleItem.day == today_code,
                or_(ScheduleItem.group_name == user.group_name, ScheduleItem.group_name == "all")
            ).order_by(ScheduleItem.pair_number)
        )).scalars().all()

        if not pairs:
            await call.message.answer(f"🎉 **{today_code}**: пар нет, выходной!")
        else:
            lines = [f"📅 **Расписание на сегодня ({today_code}, группа {user.group_name}):**\n"]
            for p in pairs:
                times = PAIR_SLOTS.get(p.pair_number, ("08:30", "10:00"))
                st = p.start_time or times[0]
                et = p.end_time or times[1]
                lines.append(f"• **{p.pair_number} пара** ({st}–{et}): {p.subject_name} ({p.lesson_type}) | ауд. {p.room} (преп. {p.teacher})")
            await call.message.answer("\n".join(lines), parse_mode="Markdown")

    await call.answer()

@router.callback_query(F.data == "btn_hw_list")
async def cb_hw_list(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        hw_res = await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,
                or_(Homework.group_name == user.group_name, Homework.group_name == "all")
            )
            .order_by(Homework.id.desc())
            .limit(5)
        )
        records = hw_res.all()

        if not records:
            await call.message.answer(f"🎉 Для группы **{user.group_name}** нет актуальных домашних заданий.")
        else:
            lines = [f"📚 **Актуальные домашние задания ({user.group_name}):**\n"]
            for hw, subj in records:
                vip_badge = " [👑 ГДЗ доступно]" if hw.solution_text and user.is_vip else (" [🔒 ГДЗ (VIP)]" if hw.solution_text else "")
                lines.append(
                    f"📌 **{subj.name}**: {hw.title}{vip_badge}\n"
                    f"Срок: {hw.due_date or 'Не указан'}\n"
                    f"Задание: {hw.task_text[:120]}...\n"
                )
            await call.message.answer("\n".join(lines), parse_mode="Markdown")

    await call.answer()

@router.callback_query(F.data == "btn_grades_summary")
async def cb_grades_summary(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        subjects = (await session.execute(select(Subject).order_by(Subject.id))).scalars().all()
        lines = [f"📊 **Твоя успеваемость (Группа {user.group_name}):**\n"]

        total_sum, total_cnt, total_debts = 0, 0, 0
        for subj in subjects:
            lessons = (await session.execute(
                select(Lesson).where(
                    Lesson.subject_id == subj.id,
                    or_(Lesson.group_name == user.group_name, Lesson.group_name == "all")
                )
            )).scalars().all()
            l_ids = [l.id for l in lessons]
            if not l_ids:
                continue

            grades = (await session.execute(
                select(Grade).where(Grade.student_id == user.id, Grade.lesson_id.in_(l_ids))
            )).scalars().all()

            vals = []
            s_sum, s_cnt = 0, 0
            for g in grades:
                vals.append(g.value)
                for p in g.value.split("/"):
                    if p in ["5", "4", "3", "2"]:
                        s_sum += int(p)
                        s_cnt += 1
                        total_sum += int(p)
                        total_cnt += 1
                    elif p == "Н":
                        total_debts += 1

            if vals:
                avg = f"{(s_sum/s_cnt):.2f}" if s_cnt > 0 else "—"
                lines.append(f"• **{subj.name}**: {', '.join(vals)} *(ср. {avg})*")

        overall_avg = f"{(total_sum/total_cnt):.2f}" if total_cnt > 0 else "—"
        header = f"⭐️ **Общий средний балл GPA:** `{overall_avg}` | Пропусков (Н): `{total_debts}`\n\n"
        await call.message.answer(header + "\n".join(lines), parse_mode="Markdown")

    await call.answer()

@router.callback_query(F.data == "btn_admin_codes")
async def cb_admin_codes(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user or (user.role not in ["admin", "starosta"] and user.tg_id not in ADMIN_IDS):
            await call.answer("Доступно только старостам и админам")
            return

        target_group = user.group_name if user.group_name != "all" else "Р 26-2"
        students = (await session.execute(
            select(User).where(User.group_name == target_group).order_by(User.full_name)
        )).scalars().all()

        lines = [f"🔑 **Коды входа для студентов группы {target_group}:**\n"]
        for s in students:
            linked_icon = "🟢" if s.tg_id else "⚪️"
            lines.append(f"{linked_icon} `{s.code}` — {s.full_name}")

        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:4000]
        await call.message.answer(text, parse_mode="Markdown")

    await call.answer()

@router.callback_query(F.data == "btn_profile")
async def cb_profile(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        role_name = "Главный администратор" if user.role == "admin" else ("Староста группы" if user.role == "starosta" else ("VIP-студент" if user.is_vip else "Студент"))
        text = (
            f"👤 **Твой личный кабинет:**\n\n"
            f"• ФИО: **{user.full_name}**\n"
            f"• Учебная группа: **{user.group_name}**\n"
            f"• Статус: **{role_name}**\n"
            f"• VIP-доступ: **{'Да (решебники и ГДЗ открыты)' if user.is_vip else 'Нет (базовый)'}**\n"
            f"• Режим пушей: `{user.notification_mode}`\n"
            f"• Напоминание перед парой: `{user.notify_next_pair_min} мин`\n"
            f"• Расписание на завтра: `{user.notify_tomorrow_time}`\n\n"
            f"📱 Все настройки можно менять прямо в Mini App дневника."
        )
        await call.message.answer(text, parse_mode="Markdown")
    await call.answer()

# --- ДОПОЛНИТЕЛЬНЫЕ КОМАНДЫ (СОВМЕЩЕНИЕ ФУНКЦИОНАЛА ОБОИХ БОТОВ) ---

@router.message(Command("menu"))
async def cmd_menu(message: types.Message, state: FSMContext):
    await cmd_start(message, state)

@router.message(Command("schedule"))
async def cmd_schedule(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user:
            await message.answer("Сначала введи /start для авторизации.")
            return

        weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
        today_code = weekday_ru[datetime.now(MSK).weekday()]
        pairs = (await session.execute(
            select(ScheduleItem).where(
                ScheduleItem.day == today_code,
                or_(ScheduleItem.group_name == user.group_name, ScheduleItem.group_name == "all")
            ).order_by(ScheduleItem.pair_number)
        )).scalars().all()

        if not pairs:
            await message.answer(f"🎉 **{today_code}**: сегодня пар нет, выходной!")
        else:
            lines = [f"📅 **Расписание на сегодня ({today_code}, группа {user.group_name}):**\n"]
            for p in pairs:
                times = PAIR_SLOTS.get(p.pair_number, ("08:30", "10:00"))
                st = p.start_time or times[0]
                et = p.end_time or times[1]
                lines.append(f"• **{p.pair_number} пара** ({st}–{et}): {p.subject_name} ({p.lesson_type}) | ауд. {p.room} ({p.teacher})")
            await message.answer("\n".join(lines), parse_mode="Markdown")

@router.message(Command("hw", "homework"))
async def cmd_hw(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user:
            await message.answer("Сначала введи /start для авторизации.")
            return

        hw_res = await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,
                or_(Homework.group_name == user.group_name, Homework.group_name == "all")
            )
            .order_by(Homework.id.desc())
            .limit(5)
        )
        records = hw_res.all()
        if not records:
            await message.answer(f"🎉 Для группы **{user.group_name}** нет актуальных домашних заданий.")
            return

        lines = [f"📚 **Актуальные домашние задания ({user.group_name}):**\n"]
        for hw, subj in records:
            vip_badge = " [👑 ГДЗ доступно]" if hw.solution_text and user.is_vip else (" [🔒 ГДЗ (VIP)]" if hw.solution_text else "")
            lines.append(
                f"📌 **{subj.name}**: {hw.title}{vip_badge}\n"
                f"Срок: {hw.due_date or 'Не указан'}\n"
                f"Задание: {hw.task_text[:140]}...\n"
            )
        await message.answer("\n".join(lines), parse_mode="Markdown")

@router.message(Command("grades"))
async def cmd_grades(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user:
            await message.answer("Сначала введи /start для авторизации.")
            return

        subjects = (await session.execute(select(Subject).order_by(Subject.id))).scalars().all()
        lines = [f"📊 **Твоя успеваемость (Группа {user.group_name}):**\n"]
        total_sum, total_cnt, total_debts = 0, 0, 0
        for subj in subjects:
            lessons = (await session.execute(
                select(Lesson).where(
                    Lesson.subject_id == subj.id,
                    or_(Lesson.group_name == user.group_name, Lesson.group_name == "all")
                )
            )).scalars().all()
            l_ids = [l.id for l in lessons]
            if not l_ids:
                continue

            grades = (await session.execute(
                select(Grade).where(Grade.student_id == user.id, Grade.lesson_id.in_(l_ids))
            )).scalars().all()

            vals = []
            s_sum, s_cnt = 0, 0
            for g in grades:
                vals.append(g.value)
                for p in g.value.split("/"):
                    if p in ["5", "4", "3", "2"]:
                        s_sum += int(p)
                        s_cnt += 1
                        total_sum += int(p)
                        total_cnt += 1
                    elif p == "Н":
                        total_debts += 1

            if vals:
                avg = f"{(s_sum/s_cnt):.2f}" if s_cnt > 0 else "—"
                lines.append(f"• **{subj.name}**: {', '.join(vals)} *(ср. {avg})*")

        overall_avg = f"{(total_sum/total_cnt):.2f}" if total_cnt > 0 else "—"
        header = f"⭐️ **Общий средний балл GPA:** `{overall_avg}` | Пропусков (Н): `{total_debts}`\n\n"
        await message.answer(header + "\n".join(lines), parse_mode="Markdown")

@router.message(Command("attendance"))
async def cmd_attendance(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user:
            await message.answer("Сначала введи /start для авторизации.")
            return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Буду на всех парах", callback_data="att:full")],
        [InlineKeyboardButton(text="⚖️ Буду не на всех (опоздаю)", callback_data="att:partial")],
        [InlineKeyboardButton(text="🤒 Болею (справка)", callback_data="att:sick")],
        [InlineKeyboardButton(text="❌ Не смогу присутствовать", callback_data="att:none")]
    ])
    await message.answer(
        f"✋ **Утренний опрос посещаемости ({user.group_name}):**\n\n"
        f"Привет, {user.full_name.split()[1] if len(user.full_name.split()) > 1 else user.full_name}!\n"
        f"Будешь ли ты сегодня на парах в университете?",
        reply_markup=kb,
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "btn_att_prompt")
async def cb_att_prompt(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Сначала введи /start")
            return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Буду на всех парах", callback_data="att:full")],
        [InlineKeyboardButton(text="⚖️ Буду не на всех (опоздаю)", callback_data="att:partial")],
        [InlineKeyboardButton(text="🤒 Болею (справка)", callback_data="att:sick")],
        [InlineKeyboardButton(text="❌ Не смогу присутствовать", callback_data="att:none")]
    ])
    await call.message.answer(
        f"✋ **Опрос посещаемости ({user.group_name}):**\n\nБудешь сегодня на парах?",
        reply_markup=kb,
        parse_mode="Markdown"
    )
    await call.answer()

@router.callback_query(F.data.startswith("att:"))
async def cb_att_status(call: types.CallbackQuery):
    status_code = call.data.split(":")[1]
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        today_str = datetime.now(MSK).strftime("%Y-%m-%d")
        now_time = datetime.now(MSK).strftime("%H:%M")

        existing = (await session.execute(
            select(Attendance).where(Attendance.student_id == user.id, Attendance.date == today_str)
        )).scalar_one_or_none()

        if status_code == "partial":
            weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
            today_code = weekday_ru[datetime.now(MSK).weekday()]
            pairs = (await session.execute(
                select(ScheduleItem).where(
                    ScheduleItem.day == today_code,
                    or_(ScheduleItem.group_name == user.group_name, ScheduleItem.group_name == "all")
                ).order_by(ScheduleItem.pair_number)
            )).scalars().all()

            if pairs:
                kb_pairs = []
                for p in pairs:
                    st = p.start_time or PAIR_SLOTS.get(p.pair_number, ("08:30", "10:00"))[0]
                    btn_text = f"❌ Пропуск: {p.pair_number}. {p.subject_name} ({st})"
                    kb_pairs.append([InlineKeyboardButton(text=btn_text, callback_data=f"attmiss:{p.pair_number}")])
                kb_pairs.append([InlineKeyboardButton(text="✅ Завершить выбор", callback_data="attmiss:done")])
                
                if existing:
                    existing.status = "partial"
                    existing.responded_at = now_time
                else:
                    new_rec = Attendance(
                        date=today_str,
                        student_id=user.id,
                        group_name=user.group_name,
                        status="partial",
                        missing_pairs="[]",
                        responded_at=now_time
                    )
                    session.add(new_rec)
                await session.commit()

                await call.message.edit_text(
                    f"🟡 **Отметь пары, которые пропустишь ({user.group_name}):**\n"
                    f"Нажимай на предметы из расписания на сегодня:",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_pairs),
                    parse_mode="Markdown"
                )
                await call.answer()
                return

        if existing:
            existing.status = status_code
            existing.responded_at = now_time
        else:
            new_rec = Attendance(
                date=today_str,
                student_id=user.id,
                group_name=user.group_name,
                status=status_code,
                missing_pairs="[]",
                responded_at=now_time
            )
            session.add(new_rec)
        await session.commit()

    labels = {
        "full": "✅ Отлично! Записано: ты будешь на всех парах.",
        "partial": "⚖️ Записано: ты будешь частично (опоздаешь).",
        "sick": "🤒 Скорейшего выздоровления! Отмечено, что ты на больничном.",
        "none": "❌ Понял. Записано: тебя сегодня не будет."
    }
    await call.message.edit_text(labels.get(status_code, "✅ Ответ записан!"))
    await call.answer("Ответ сохранён!")

@router.callback_query(F.data.startswith("attmiss:"))
async def cb_att_miss_pair(call: types.CallbackQuery):
    action = call.data.split(":")[1]
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == call.from_user.id))).scalar_one_or_none()
        if not user:
            await call.answer("Требуется /start")
            return

        today_str = datetime.now(MSK).strftime("%Y-%m-%d")
        existing = (await session.execute(
            select(Attendance).where(Attendance.student_id == user.id, Attendance.date == today_str)
        )).scalar_one_or_none()

        if not existing:
            await call.answer("Запись не найдена")
            return

        try:
            missing = json.loads(existing.missing_pairs) if existing.missing_pairs else []
        except Exception:
            missing = []

        if action == "done":
            summary = ", ".join(f"{p} пара" for p in sorted(missing)) if missing else "без указания пар"
            await call.message.edit_text(f"✅ **Ответ сохранён!**\nЗафиксирован пропуск пар: `{summary}`.", parse_mode="Markdown")
            await call.answer("Сохранено!")
            return

        pair_num = int(action)
        if pair_num in missing:
            missing.remove(pair_num)
            await call.answer(f"Пара {pair_num} снята с пропуска")
        else:
            missing.append(pair_num)
            await call.answer(f"Пара {pair_num} добавлена в пропуск")

        existing.missing_pairs = json.dumps(missing)
        await session.commit()

        # Обновляем инлайн клавиатуру с галочками
        weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
        today_code = weekday_ru[datetime.now(MSK).weekday()]
        pairs = (await session.execute(
            select(ScheduleItem).where(
                ScheduleItem.day == today_code,
                or_(ScheduleItem.group_name == user.group_name, ScheduleItem.group_name == "all")
            ).order_by(ScheduleItem.pair_number)
        )).scalars().all()

        kb_pairs = []
        for p in pairs:
            st = p.start_time or PAIR_SLOTS.get(p.pair_number, ("08:30", "10:00"))[0]
            is_miss = p.pair_number in missing
            icon = "❌ ПРОПУСК: " if is_miss else "⚪️ Буду: "
            btn_text = f"{icon}{p.pair_number}. {p.subject_name} ({st})"
            kb_pairs.append([InlineKeyboardButton(text=btn_text, callback_data=f"attmiss:{p.pair_number}")])
        kb_pairs.append([InlineKeyboardButton(text="✅ Завершить выбор", callback_data="attmiss:done")])

        try:
            await call.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_pairs))
        except Exception:
            pass

@router.callback_query(F.data == "btn_materials")
@router.message(Command("materials", "textbooks"))
async def show_materials(event: types.Message | types.CallbackQuery):
    is_call = isinstance(event, types.CallbackQuery)
    user_tg = event.from_user.id

    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == user_tg))).scalar_one_or_none()
        if not user:
            if is_call: await event.answer("Сначала введи /start")
            else: await event.answer("Сначала введи /start")
            return

        materials = (await session.execute(
            select(SubjectMaterial, Subject)
            .join(Subject, SubjectMaterial.subject_id == Subject.id)
            .where(or_(SubjectMaterial.group_name == user.group_name, SubjectMaterial.group_name == "all"))
            .order_by(Subject.name)
        )).all()

        if not materials:
            text = f"📚 Для группы **{user.group_name}** пока нет загруженных учебников и материалов."
        else:
            lines = [f"📚 **Учебники, методички и решения ({user.group_name}):**\n"]
            for mat, subj in materials:
                vip_flag = " 👑 [VIP ГДЗ]" if mat.is_vip_only else ""
                if mat.is_vip_only and not user.is_vip:
                    lines.append(f"• **{subj.name}**: {mat.title}{vip_flag} — 🔒 *(доступно для VIP)*")
                else:
                    link_text = f" [Ссылка]({mat.url})" if mat.url else ""
                    lines.append(f"• **{subj.name}**: {mat.title}{vip_flag}{link_text}")
            text = "\n".join(lines)

    if is_call:
        await event.message.answer(text, parse_mode="Markdown")
        await event.answer()
    else:
        await event.answer(text, parse_mode="Markdown")

@router.message(Command("bsod", "crash"))
async def cmd_bsod(message: types.Message):
    """Прикол второго бота: интерактивный Windows Blue Screen of Death"""
    bsod_url = f"{WEBAPP_URL}/?bsod=1"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💀 Открыть синий экран смерти (BSOD)", web_app=WebAppInfo(url=bsod_url))]
    ])
    await message.answer(
        "😱 **СИСТЕМНАЯ КРИТИЧЕСКАЯ ОШИБКА KERNEL_DATA_INPAGE_ERROR**\n\n"
        "Ваш ПК столкнулся с проблемой и требует перезагрузки. Мы лишь собираем некоторые сведения об ошибке...\n\n"
        "*(Нажмите кнопку ниже для запуска симуляции BSOD из второго бота)*",
        reply_markup=kb,
        parse_mode="Markdown"
    )

@router.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "💡 **Доступные команды электронного деканата ВВФ МТУСИ:**\n\n"
        "• /start или /menu — главное меню с живым статусом пар и кнопкой Mini App\n"
        "• /schedule — расписание на сегодня с аудиториями и звонками\n"
        "• /hw — список актуальных домашних заданий\n"
        "• /grades — сводка успеваемости, средний балл GPA и пропуски\n"
        "• /attendance — утренний опрос посещаемости (будешь ли на парах)\n"
        "• /materials — методички, учебники и решебники ГДЗ\n"
        "• /bsod — симулятор синего экрана смерти Windows (прикол)\n"
        "• /status — статус сервера и режима техработ (для старосты)\n"
        "• /backup — выгрузка резервной копии базы данных (для старосты)\n\n"
        f"💬 Техподдержка: {SUPPORT_URL}",
        parse_mode="Markdown"
    )