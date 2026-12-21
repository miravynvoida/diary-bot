from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import User, Grade, Lesson, Subject
from app.bot.keyboards import cabinet_kb, minutes_kb, times_kb, NOTIFY_TIMES, HW_TIMES
from app.bot.states import CabSG
from app.bot.handlers.menu import grade_stats, role_str
from app.services.tg_files import parse_files

router = Router()


def cabinet_text(u: User, avg, debts) -> str:
    q = "🌙 включена — напоминания о паре не приходят во время занятий" if u.quiet_mode else "🔔 выключена"
    mode = {"instant": "⚡ мгновенно", "batch_3h": "📦 сводка раз в 3 часа", "off": "🔕 отключены"}.get(u.notification_mode, u.notification_mode)
    teacher = (u.role or "").strip().lower() in ("teacher", "curator")
    extra = ""
    if not teacher:
        extra = (
            f"• ДЗ на завтра: {'вкл' if u.notify_hw_tomorrow else 'выкл'} ({u.notify_hw_tomorrow_time})\n"
            f"• Утренний опрос: {'вкл' if getattr(u, 'notify_attendance', False) else 'выкл'}\n"
        )
    grades = "" if teacher or avg is None else f"• Средний балл: <b>{avg:.2f}</b> | Н: <b>{debts}</b>\n"
    return (
        f"👤 <b>Личный кабинет</b>\n\n"
        f"• ФИО: <b>{u.full_name}</b>\n"
        f"• Группа: <b>{u.group_name}</b>\n"
        f"• Статус: {role_str(u)}\n"
        + grades
        + "\n<b>⚙️ Уведомления:</b>\n"
        f"• «Через N мин — пара»: {'вкл' if u.notify_next_pair else 'выкл'} ({u.notify_next_pair_min} мин)\n"
        f"• Расписание на завтра: {'вкл' if u.notify_tomorrow else 'выкл'} ({u.notify_tomorrow_time})\n"
        + extra
        + f"• Оценки: {mode}\n"
        f"• Тихая пара: {q}\n\n"
        f"🔒 <i>Важные уведомления (замены, метки дня) приходят всегда.</i>\n"
        f"📱 Продвинутые настройки — в Mini App «Дневник»."
    )


@router.message(Command("auth"))
async def cmd_link_code(message: types.Message, user: User | None = None):
    """Одноразовый код (8 цифр, 5 минут): сайт, MAX, другой Telegram — один код на всё."""
    if user is None:
        await message.answer(
            "Сначала войди в бота: /start\n"
            "Если уже вошли в MAX — пришлите 8-значный код из MAX (/auth)."
        )
        return
    from app.core import identity
    from app.core.config import MAX_BOT_USERNAME, WEB_LOGIN_ENABLED, WEBAPP_URL
    async with AsyncSessionLocal() as session:
        code = await identity.create_link_code(session, user)
    where = []
    if WEB_LOGIN_ENABLED:
        where.append(f"• на сайте {WEBAPP_URL} — «Войти по коду из бота»")
    if identity.max_enabled():
        max_tip = f"https://max.ru/{MAX_BOT_USERNAME.lstrip('@')}" if MAX_BOT_USERNAME else "боте MAX"
        where.append(f"• в {max_tip} — одним сообщением")
    if not where:
        where.append("• на сайте или в другом мессенджере (когда подключены)")
    await message.answer(
        f"🔑 <b>Код /auth:</b> <code>{code}</code>\n"
        f"Действует {identity.LINK_CODE_TTL_MIN} минут, один раз. Один код — для сайта, MAX и Telegram.\n"
        f"Куда ввести:\n" + "\n".join(where) +
        "\n\nВ MAX та же команда: <b>/auth</b>.\n"
        "⚠️ Не показывай код другим — по нему входят в твой аккаунт."
    )


@router.callback_query(F.data == "cab")
async def cb_cabinet(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        grades = (await session.execute(select(Grade).where(Grade.student_id == user.id))).scalars().all()
    avg, debts = grade_stats(grades)
    try:
        await call.message.edit_text(cabinet_text(user, avg, debts), reply_markup=cabinet_kb(user))
    except TelegramBadRequest:
        await call.message.answer(cabinet_text(user, avg, debts), reply_markup=cabinet_kb(user))
    await call.answer()


@router.callback_query(F.data == "cab:np:tgl")
async def cb_np_toggle(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.notify_next_pair = not u.notify_next_pair
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer("Включено" if u.notify_next_pair else "Выключено")


@router.callback_query(F.data == "cab:np:menu")
async def cb_np_menu(call: types.CallbackQuery, user: User | None = None):
    try:
        await call.message.edit_text("⏱ <b>За сколько минут напоминать о паре?</b>", reply_markup=minutes_kb())
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("cab:np:"))
async def cb_np_set(call: types.CallbackQuery, user: User | None = None):
    try:
        minutes = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.notify_next_pair = True
        u.notify_next_pair_min = minutes
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer(f"Напомню за {minutes} мин")


@router.callback_query(F.data == "cab:tm:tgl")
async def cb_tm_toggle(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.notify_tomorrow = not u.notify_tomorrow
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer("Включено" if u.notify_tomorrow else "Выключено")


@router.callback_query(F.data == "cab:tm:menu")
async def cb_tm_menu(call: types.CallbackQuery, user: User | None = None):
    try:
        await call.message.edit_text("⏰ <b>Во сколько присылать расписание на завтра?</b>", reply_markup=times_kb("cab:tm:", NOTIFY_TIMES))
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("cab:tm:"))
async def cb_tm_set(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    arg = call.data.split(":")[2]
    if arg == "c":
        await state.set_state(CabSG.tmrw_time)
        await call.message.answer("✍️ Введи время в формате <b>ЧЧ:ММ</b> (например 19:30). /cancel — отмена.")
        await call.answer()
        return
    await _set_time(call, user, "notify_tomorrow_time", arg)


@router.callback_query(F.data == "cab:hw:tgl")
async def cb_hw_toggle(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.notify_hw_tomorrow = not u.notify_hw_tomorrow
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer("Включено" if u.notify_hw_tomorrow else "Выключено")


@router.callback_query(F.data == "cab:hw:menu")
async def cb_hw_menu_time(call: types.CallbackQuery, user: User | None = None):
    try:
        await call.message.edit_text("⏰ <b>Во сколько присылать ДЗ на завтра?</b>", reply_markup=times_kb("cab:hw:", HW_TIMES))
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("cab:hw:"))
async def cb_hw_set(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    arg = call.data.split(":")[2]
    if arg == "c":
        await state.set_state(CabSG.hw_time)
        await call.message.answer("✍️ Введи время в формате <b>ЧЧ:ММ</b> (например 18:30). /cancel — отмена.")
        await call.answer()
        return
    await _set_time(call, user, "notify_hw_tomorrow_time", arg)


@router.callback_query(F.data == "cab:att:tgl")
async def cb_att_notify_toggle(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.notify_attendance = not bool(getattr(u, "notify_attendance", False))
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer("Опрос включён" if u.notify_attendance else "Опрос выключен")


@router.callback_query(F.data == "cab:q:tgl")
async def cb_q_toggle(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        u.quiet_mode = not u.quiet_mode
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer("Тихая пара включена" if u.quiet_mode else "Тихая пара выключена")


@router.callback_query(F.data == "cab:mode")
async def cb_mode_cycle(call: types.CallbackQuery, user: User | None = None):
    order = ["instant", "batch_3h", "off"]
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        cur = order.index(u.notification_mode) if u.notification_mode in order else 1
        u.notification_mode = order[(cur + 1) % len(order)]
        await session.commit()
        await session.refresh(u)
    if u.notification_mode in ("instant", "off"):
        from app.services.grade_notify import flush_pending_grade_notifications

        await flush_pending_grade_notifications(student_ids=[u.id])
    await _rerender(call, u)
    label = {"instant": "мгновенно", "batch_3h": "сводка 3ч", "off": "выключены"}[u.notification_mode]
    await call.answer(f"Оценки: {label}")


# --- FSM ввод времени ----------------------------------------------------------

@router.message(CabSG.tmrw_time, F.text)
async def fsm_tmrw_time(message: types.Message, state: FSMContext, user: User | None = None):
    from app.services.schedule_utils import parse_hm
    t = parse_hm(message.text or "")
    if not t:
        await message.answer("❌ Не похоже на время. Формат <b>ЧЧ:ММ</b>, например 19:30:")
        return
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        setattr(u, "notify_tomorrow_time", t)
        await session.commit()
        await session.refresh(u)
    await state.clear()
    await message.answer(f"✅ Расписание на завтра будет приходить в <b>{t}</b>.", reply_markup=cabinet_kb(u))


@router.message(CabSG.hw_time, F.text)
async def fsm_hw_time(message: types.Message, state: FSMContext, user: User | None = None):
    from app.services.schedule_utils import parse_hm
    t = parse_hm(message.text or "")
    if not t:
        await message.answer("❌ Не похоже на время. Формат <b>ЧЧ:ММ</b>, например 18:30:")
        return
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        setattr(u, "notify_hw_tomorrow_time", t)
        await session.commit()
        await session.refresh(u)
    await state.clear()
    await message.answer(f"✅ ДЗ на завтра будет приходить в <b>{t}</b>.", reply_markup=cabinet_kb(u))


# --- Хелперы ---------------------------------------------------------------------

async def _set_time(call: types.CallbackQuery, user: User | None, field: str, value: str):
    from app.services.schedule_utils import parse_hm
    t = parse_hm(value)
    if not t:
        await call.answer("Некорректное время", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        u = await session.get(User, user.id)
        setattr(u, field, t)
        await session.commit()
        await session.refresh(u)
    await _rerender(call, u)
    await call.answer(f"Установлено: {t}")


async def _rerender(call: types.CallbackQuery, u: User):
    from sqlalchemy import select as _sel
    async with AsyncSessionLocal() as session:
        grades = (await session.execute(_sel(Grade).where(Grade.student_id == u.id))).scalars().all()
    avg, debts = grade_stats(grades)
    try:
        await call.message.edit_text(cabinet_text(u, avg, debts), reply_markup=cabinet_kb(u))
    except TelegramBadRequest:
        pass
