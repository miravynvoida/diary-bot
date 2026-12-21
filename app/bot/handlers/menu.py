from datetime import timedelta

from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from app.core.config import SUPPORT_URL, ADMIN_IDS, MSK
from app.core.database import AsyncSessionLocal
from app.core.beta import is_impersonated
from app.core.features import feature_enabled
from app.core.identity import is_owner
from app.core.groups import scope_names
from app.models.models import User, Grade, Lesson, Subject
from app.bot.keyboards import main_menu_kb, webapp_https
from app.bot.ui import show
from app.bot.welcome_copy import menu_blurb
from app.services import schedule_utils as su
from app.services.scholarship import scholarship_for_user
from app.services.schedule_utils import get_day_lessons, lessons_dicts, main_status_html

router = Router()


def role_str(user: User) -> str:
    if is_owner(user):
        return "👑 Создатель"
    r = (user.role or "student").lower()
    labels = {
        "admin": "🏛 Уч. отдел",
        "uch_otdel": "🏛 Уч. отдел",
        "director": "🎓 Директор",
        "founder": "👑 Создатель",
        "starosta": "⭐ Староста",
        "zam_starosta": "⭐ Зам. старосты",
        "teacher": "👩‍🏫 Преподаватель",
        "curator": "🧭 Куратор",
        "vip": "🎓 Студент",
        "student": "🎓 Студент",
    }
    return labels.get(r, "🎓 Студент")


def grade_stats(grades: list[Grade]) -> tuple[float | None, int]:
    """(средний балл, число пропусков 'Н')"""
    g_sum = g_cnt = debts = 0
    for g in grades:
        for part in (g.value or "").split("/"):
            if part in ("5", "4", "3", "2"):
                g_sum += int(part)
                g_cnt += 1
            elif part == "Н":
                debts += 1
    return (g_sum / g_cnt if g_cnt else None), debts


async def render_main_menu(
    event: types.Message | types.CallbackQuery,
    user: User,
    session,
) -> None:
    from app.core.config import WEEKDAYS_RU
    from app.services.campus_schedule import is_teacher_bot, teacher_week_schedule

    if is_teacher_bot(user):
        week = await su.get_current_academic_week(session)
        data = await teacher_week_schedule(session, user, week)
        pairs = (data.get("days") or {}).get(WEEKDAYS_RU[su.now().weekday()]) or []
        status = f"Сегодня пар: <b>{len(pairs)}</b>" if pairs else "Сегодня пар нет"
    else:
        lessons = lessons_dicts(await get_day_lessons(session, su.today_iso(), user.group_name))
        status = main_status_html(lessons)
    role = (user.role or "student").lower()
    is_teacherish = role in ("teacher", "curator")
    is_admin = role in ("admin", "uch_otdel", "director", "founder") or (
        user.tg_id and user.tg_id in ADMIN_IDS
    )

    place = user.group_name or "—"
    header = (
        f"👋 Привет, <b>{user.full_name}</b>!\n"
        f"🏛 <b>Кабинет ВВФ МТУСИ</b> · <b>{place}</b> | {role_str(user)}\n\n"
        f"📍 {status}\n\n"
    )
    if is_teacherish or is_admin or role in ("starosta", "zam_starosta"):
        text = header + menu_blurb(user)
    else:
        grades = (await session.execute(select(Grade).where(Grade.student_id == user.id))).scalars().all()
        avg, debts = grade_stats(grades)
        avg_str = f"{avg:.2f}" if avg is not None else "—"
        text = (
            header
            + f"📊 Средний балл: <b>{avg_str}</b> | Долгов (Н): <b>{debts}</b>\n\n"
            + menu_blurb(user)
        )

    if not webapp_https():
        text += (
            "\n\n⚠️ <i>Mini App сейчас недоступен: WEBAPP_URL должен быть HTTPS "
            "(локальный http:// Telegram не принимает).</i>"
        )

    impersonated = is_impersonated(user.id)
    if impersonated:
        text = (
            "👁 <i>BETA: вы смотрите бота глазами этого пользователя. "
            "Вернуться — «🧪 Beta-панель» или /beta.</i>\n\n"
            + text
        )
    await show(
        event,
        text,
        reply_markup=main_menu_kb(
            is_admin,
            user.tg_id,
            user.group_name,
            show_beta=True if impersonated else None,
            role=user.role,
            user=user,
        ),
    )


@router.callback_query(F.data == "home")
async def cb_home(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.clear()
    if user is None:
        await call.answer("Войдите через /start", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        await render_main_menu(call, user, session)


@router.callback_query(F.data == "noop")
async def cb_noop(call: types.CallbackQuery):
    await call.answer()


@router.callback_query(F.data == "grades")
@router.message(Command("grades"))
async def show_grades(event: types.Message | types.CallbackQuery, user: User | None = None):
    if user is None:
        await _guard(event)
        return
    from app.services.campus_schedule import is_teacher_bot
    if is_teacher_bot(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Оценки — раздел студентов", show_alert=True)
        else:
            await event.answer("Оценки доступны студентам.")
        return
    async with AsyncSessionLocal() as session:
        subjects = (await session.execute(select(Subject).where(Subject.group_name.in_(scope_names(user.group_name))).order_by(Subject.id))).scalars().all()
        lines = [f"📊 <b>Твоя успеваемость (Группа {user.group_name}):</b>\n"]
        total_sum = total_cnt = total_debts = 0
        any_vals = False
        for subj in subjects:
            lesson_ids = (await session.execute(
                select(Lesson.id).where(
                    Lesson.subject_id == subj.id,
                    Lesson.group_name.in_(scope_names(user.group_name)),
                )
            )).scalars().all()
            if not lesson_ids:
                continue
            grades = (await session.execute(
                select(Grade).where(Grade.student_id == user.id, Grade.lesson_id.in_(lesson_ids))
            )).scalars().all()
            if not grades:
                continue
            vals = [g.value for g in grades]
            avg, debts = grade_stats(grades)
            total_debts += debts
            if avg is not None:
                total_sum += round(avg * 100)
                total_cnt += len([g for g in grades if any(p in "5432" for p in g.value.split("/"))])
                any_vals = True
                lines.append(f"• <b>{subj.name}</b>: {', '.join(vals)} <i>(ср. {avg:.2f})</i>")
            else:
                lines.append(f"• <b>{subj.name}</b>: {', '.join(vals)}")

        if not any_vals:
            lines = [f"📊 <b>Успеваемость (Группа {user.group_name}):</b>", "Пока нет оценок — всё впереди! 🙂"]
        else:
            overall = total_sum / (total_cnt * 100) if total_cnt else None
            header = f"⭐️ <b>Общий средний балл GPA:</b> <code>{overall:.2f}</code> | Пропусков (Н): <code>{total_debts}</code>\n\n"
            lines[0] += "\n" + header
        if await feature_enabled(session, "scholarship", user.group_name):
            sch = await scholarship_for_user(session, user)
            lines.append(f"\n🎓 <b>Стипендия:</b> {sch['label']}\n<i>{su.esc(sch['hint'])}</i>")
        text = "\n".join(lines)

    await show(event, text)


async def _guard(event: types.Message | types.CallbackQuery):
    if isinstance(event, types.CallbackQuery):
        await event.answer("Сначала введи /start", show_alert=True)
    else:
        await event.answer("Сначала введи /start для авторизации.")


@router.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "💡 <b>Доступные команды электронного дневника ВВФ МТУСИ:</b>\n\n"
        "• /start, /menu — главное меню с живым статусом пар\n"
        "• /schedule — расписание (сегодня / завтра / календарь)\n"
        "• /hw — домашние задания с файлами\n"
        "• /grades — успеваемость, средний балл и пропуски\n"
        "• /attendance — опрос посещаемости на сегодня\n"
        "• /materials — учебники, методички и решебники\n"
        "• /id — твой Telegram ID и статус\n"
        "• /cancel — сброс текущего действия\n"
        "• /bsod — синий экран смерти (прикол)\n\n"
        f"💬 Техподдержка: {SUPPORT_URL}"
    )


@router.message(Command("id"))
async def cmd_id(message: types.Message, user: User | None = None):
    status = f"{user.full_name} ({user.group_name})" if user else "не авторизован"
    await message.answer(
        f"🆔 Твой Telegram ID: <code>{message.from_user.id}</code>\n"
        f"👤 Статус: <b>{status}</b>"
    )


@router.message(Command("cancel"))
async def cmd_cancel(message: types.Message, state: FSMContext, user: User | None = None):
    await state.clear()
    if user:
        async with AsyncSessionLocal() as session:
            await render_main_menu(message, user, session)
    else:
        await message.answer("Действие отменено. Нажми /start для входа.")


@router.callback_query(F.data == "cancel")
async def cb_cancel(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.clear()
    if user:
        async with AsyncSessionLocal() as session:
            await render_main_menu(call, user, session)
    else:
        await show(call, "Действие отменено.")


@router.message(F.text & ~F.text.startswith("/"))
async def fallback_text(message: types.Message, state: FSMContext, user: User | None = None):
    """Ловим обычный текст вне состояний: для неавторизованных — продолжаем вход, для остальных — меню."""
    if user is None:
        async with AsyncSessionLocal() as session:
            matched = None
            try:
                from app.bot.handlers.auth import find_user_by_fio
                matched = await find_user_by_fio(session, message.text or "")
            except Exception:
                matched = None

            if matched and len(matched) == 1 and (not matched[0].tg_id or matched[0].tg_id == message.from_user.id):
                found = matched[0]
                await state.update_data(target_user_id=found.id)
                await state.set_state(AuthSG.code)
                await message.answer(
                    f"✅ Похоже, это ты: <b>{found.full_name}</b> ({found.group_name}).\n"
                    f"🔑 Введи свой <b>6-значный код входа</b>:"
                )
                return
        await message.answer("👋 Не понял сообщение. Нажми /start для входа или /help — список команд.")
        return

    async with AsyncSessionLocal() as session:
        await render_main_menu(message, user, session)
