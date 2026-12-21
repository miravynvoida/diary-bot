"""Корень админ-панели: сетка разделов, статус, бэкап, коды, Excel-журнал, метки дня."""
import io
from datetime import timedelta, datetime

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile
from sqlalchemy import select, func

from app.core.config import ADMIN_IDS, MSK, BOT_TOKEN_VALID
from app.core.group_settings import attestation_summary
from app.core.groups import default_group_for, all_group_names, scope_names
from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, Lesson, Grade, SystemSetting, DayNotice
from app.bot.keyboards import admin_panel_kb, admin_groups_kb, admin_back_kb
from app.bot.states import NoticeSG, ExcelSG
from app.services import schedule_utils as su
from app.services.scheduler import send_db_backup

router = Router(name="admin-panel")


def staff_group(user: User | None) -> str:
    names = all_group_names()
    if user and getattr(user, "group_name", None) in names:
        return user.group_name
    return (default_group_for(user) if user else None) or (names[0] if names else "")


@router.callback_query(F.data == "adm")
async def cb_admin_panel(call: types.CallbackQuery, user: User | None = None, is_owner: bool = False):
    await call.message.answer(
        f"🛠 <b>Панель управления</b>\nГруппа по умолчанию: <b>{staff_group(user)}</b>",
        reply_markup=admin_panel_kb(is_owner),
    )
    await call.answer()


@router.callback_query(F.data == "adm:status")
async def cb_status(call: types.CallbackQuery):
    async with AsyncSessionLocal() as session:
        users_cnt = len((await session.execute(select(User))).scalars().all())
        m_mode = (await session.execute(select(SystemSetting).where(SystemSetting.key == "maintenance"))).scalar_one_or_none()
        att_label = await attestation_summary(session)
        last_backup = (
            await session.execute(select(SystemSetting).where(SystemSetting.key == "last_backup_at"))
        ).scalar_one_or_none()
        pending_grades = (
            await session.execute(select(func.count()).select_from(Grade).where(Grade.is_notified.is_(False)))
        ).scalar() or 0

    backup_txt = last_backup.value if last_backup and last_backup.value else "ещё не было"
    poll_txt = "ок" if BOT_TOKEN_VALID else "токен не задан"
    await call.message.answer(
        f"🟢 <b>Сервер работает в штатном режиме</b>\n\n"
        f"👥 Студентов в базе: <b>{users_cnt}</b>\n"
        f"🛠️ Техработы: <b>{'ВКЛ' if m_mode and m_mode.value == 'true' else 'ВЫКЛ'}</b>\n"
        f"⚠️ Контрольная неделя: <b>{su.esc(att_label)}</b>\n"
        f"💾 Последний бэкап: <b>{su.esc(str(backup_txt))}</b>\n"
        f"🔔 Оценок без уведомления: <b>{pending_grades}</b>\n"
        f"🤖 Telegram polling: <b>{poll_txt}</b>\n"
        f"⏰ Время МСК: <code>{su.now().strftime('%d.%m.%y %H:%M:%S')}</code>"
    )
    await call.answer()


@router.callback_query(F.data == "adm:backup")
async def cb_backup(call: types.CallbackQuery, user: User | None = None, is_owner: bool = False):
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    await call.answer("Готовлю бэкап…")
    await send_db_backup(call.message.chat.id)


@router.callback_query(F.data == "adm:pull_mb")
async def cb_pull_migratebase_ask(call: types.CallbackQuery, is_owner: bool = False):
    """Подтверждение: зарубежная MIGRATEBASE → локальная БД (перезапишет локальные данные)."""
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    from app.core.config import MIGRATEBASE_URL
    if not MIGRATEBASE_URL:
        await call.answer("MIGRATEBASE_URL не задан в env", show_alert=True)
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="⚠️ Да, перезаписать локальную БД", callback_data="adm:pull_mb:yes")],
        [types.InlineKeyboardButton(text="Отмена", callback_data="adm")],
    ])
    await call.message.answer(
        "🌍 <b>MIGRATEBASE → локально</b>\n\n"
        "Сниму <code>pg_dump</code> с зарубежной БД и полностью залью "
        "в <b>локальную</b>. Локальные данные <b>перезапишутся</b>.\n\n"
        "Только вручную — автоматом направление «зарубеж→локал» не крутится.",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data == "adm:pull_mb:yes")
async def cb_pull_migratebase_run(call: types.CallbackQuery, is_owner: bool = False):
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    await call.answer("Качаю с MIGRATEBASE…")
    await call.message.answer("⏳ Снимаю дамп с зарубежной БД и заливаю локально — подожди 1–2 минуты…")
    from app.services.scheduler import restore_from_migratebase
    try:
        ok, msg = await restore_from_migratebase()
    except Exception as e:
        await call.message.answer(f"❌ Ошибка: {su.esc(str(e)[:400])}")
        return
    if ok:
        await call.message.answer(
            f"✅ Локальная БД обновлена из MIGRATEBASE ({su.esc(msg)}).\n"
            "Нажми /start — меню подтянет данные заново."
        )
    else:
        await call.message.answer(f"❌ Не удалось загрузить: {su.esc(msg)[:500]}")


@router.callback_query(F.data == "adm:push_mb")
async def cb_push_migratebase_ask(call: types.CallbackQuery, is_owner: bool = False):
    """Подтверждение: локальная БД → зарубежная MIGRATEBASE (перезапишет cold-backup)."""
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    from app.core.config import MIGRATEBASE_URL
    if not MIGRATEBASE_URL:
        await call.answer("MIGRATEBASE_URL не задан в env", show_alert=True)
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="⚠️ Да, перезаписать зарубежную БД", callback_data="adm:push_mb:yes")],
        [types.InlineKeyboardButton(text="Отмена", callback_data="adm")],
    ])
    await call.message.answer(
        "🚀 <b>Локально → MIGRATEBASE</b>\n\n"
        "Сниму <code>pg_dump</code> с <b>локальной</b> БД и полностью залью "
        "на зарубежную (cold-backup). Данные на MIGRATEBASE <b>перезапишутся</b>.\n\n"
        "То же самое автоматом идёт каждые 6ч и в 21:00 — эта кнопка для "
        "<b>принудительного</b> обновления прямо сейчас.",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data == "adm:push_mb:yes")
async def cb_push_migratebase_run(call: types.CallbackQuery, is_owner: bool = False):
    if not is_owner:
        await call.answer("⛔ Только для создателя проекта", show_alert=True)
        return
    await call.answer("Заливаю на MIGRATEBASE…")
    await call.message.answer("⏳ Снимаю локальный дамп и заливаю на зарубежную БД — подожди 1–2 минуты…")
    from app.services.scheduler import sync_to_migratebase
    try:
        ok, msg = await sync_to_migratebase()
    except Exception as e:
        await call.message.answer(f"❌ Ошибка: {su.esc(str(e)[:400])}")
        return
    if ok:
        await call.message.answer(f"✅ Зарубежная БД обновлена из локальной ({su.esc(msg)}).")
    else:
        await call.message.answer(f"❌ Не удалось залить: {su.esc(msg)[:500]}")


@router.callback_query(F.data == "adm:codes")
async def cb_codes(call: types.CallbackQuery, user: User | None = None):
    target_group = staff_group(user)
    async with AsyncSessionLocal() as session:
        students = (await session.execute(
            select(User).where(User.group_name == target_group).order_by(User.full_name)
        )).scalars().all()

    lines = [f"🔑 <b>Коды входа — группа {target_group}:</b>\n"]
    for s in students:
        icon = "🟢" if s.tg_id else "⚪️"
        lines.append(f"{icon} <code>{s.code or '—'}</code> — {su.esc(s.full_name)}")
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:4000] + "\n…"
    await call.message.answer(text)
    await call.answer()


# --- Метка дня ------------------------------------------------------------------

@router.callback_query(F.data == "adm:notice")
async def cb_notice_menu(call: types.CallbackQuery, user: User | None = None):
    n = su.now()
    today, tomorrow = su.today_iso(n), su.iso(n.date() + timedelta(days=1))
    async with AsyncSessionLocal() as session:
        existing_today = (await session.execute(
            select(DayNotice).where(DayNotice.date_iso == today, DayNotice.group_name == staff_group(user))
        )).scalars().all()
        existing_tom = (await session.execute(
            select(DayNotice).where(DayNotice.date_iso == tomorrow, DayNotice.group_name == staff_group(user))
        )).scalars().all()

    rows = [
        [types.InlineKeyboardButton(text="📌 На сегодня", callback_data=f"adm:notice:day:{today}")],
        [types.InlineKeyboardButton(text="📌 На завтра", callback_data=f"adm:notice:day:{tomorrow}")],
    ]
    for ntc in existing_today + existing_tom:
        rows.append([types.InlineKeyboardButton(
            text=f"🗑 Удалить «{ntc.text[:24]}» ({su.fmt_dmy(ntc.date_iso)})", callback_data=f"adm:notice:del:{ntc.id}",
        )])
    rows.append([types.InlineKeyboardButton(text="◀ Панель", callback_data="adm")])
    await call.message.answer(
        "⚠️ <b>Метка дня</b> — предупреждение вверху расписания (отмена, собрание и т.п.).\nВыбери день:",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:notice:day:"))
async def cb_notice_pick_day(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    day_iso = call.data.split(":")[3]
    await state.update_data(notice_day=day_iso, notice_group=staff_group(user))
    await state.set_state(NoticeSG.text)
    await call.message.answer(
        f"✍️ Введи текст метки на <b>{su.fmt_dmy(day_iso)}</b> (до 300 символов). /cancel — отмена:"
    )
    await call.answer()


@router.message(NoticeSG.text, F.text & ~F.text.startswith("/"))
async def fsm_notice_text(message: types.Message, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    day_iso = data.get("notice_day")
    group = data.get("notice_group", staff_group(user))
    text = (message.text or "").strip()[:300]

    async with AsyncSessionLocal() as session:
        existing = (await session.execute(
            select(DayNotice).where(DayNotice.date_iso == day_iso, DayNotice.group_name == group)
        )).scalar_one_or_none()
        if existing:
            existing.text = text
        else:
            session.add(DayNotice(date_iso=day_iso, group_name=group, text=text))
        await session.commit()

    await state.clear()
    await message.answer(f"✅ Метка дня на <b>{su.fmt_dmy(day_iso)}</b> сохранена:\n«{su.esc(text)}»")


@router.callback_query(F.data.startswith("adm:notice:del:"))
async def cb_notice_del(call: types.CallbackQuery, user: User | None = None):
    try:
        notice_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        ntc = await session.get(DayNotice, notice_id)
        if ntc:
            await session.delete(ntc)
            await session.commit()
    await call.message.answer("🗑 Метка удалена.")
    await call.answer()


# --- Excel-журнал ----------------------------------------------------------------

@router.callback_query(F.data == "adm:excel")
async def cb_excel_start(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.set_state(ExcelSG.waiting_subject)
    await call.message.answer(
        "🧾 <b>Импорт журнала из Excel</b>\n\n"
        "Пришли файл <code>.xlsx</code>: колонка A — ФИО студента, в заголовках остальных колонок — "
        "даты уроков (например «08.09»), в ячейках — оценки.\n"
        f"Оценки запишутся студентам группы <b>{staff_group(user)}</b>.\n\n"
        "Файл `.db` также можно прислать для восстановления БД (только создателю проекта)."
    )
    await call.answer()


@router.message(ExcelSG.waiting_subject, F.document)
async def fsm_excel_document(message: types.Message, state: FSMContext, user: User | None = None, is_owner: bool = False):
    doc = message.document
    from app.bot.handlers.admin.homework import file_desc_from_message  # noqa: F401 (реэкспорт не используется)

    if doc.file_name.lower().endswith(".db"):
        from app.services.scheduler import restore_db_from_bytes
        if not is_owner:
            await message.answer("⛔ Восстановление базы доступно только создателю проекта.")
            return
        file_info = await message.bot.get_file(doc.file_id)
        content = (await message.bot.download_file(file_info.file_path)).read()
        ok, err = await restore_db_from_bytes(content)
        await message.answer("✅ База данных восстановлена из дампа." if ok else f"❌ Ошибка восстановления: {err}")
        await state.clear()
        return

    if not doc.file_name.lower().endswith(".xlsx"):
        await message.answer("⚠️ Жду файл `.xlsx` (оценки) или `.db` (бэкап).")
        return

    await state.update_data(excel_file_id=doc.file_id)
    async with AsyncSessionLocal() as session:
        subjects = (await session.execute(
            select(Subject).where(Subject.group_name.in_(scope_names(staff_group(user))))
            .order_by(Subject.id)
        )).scalars().all()
    if not subjects:
        await message.answer("❌ Нет предметов для группы.")
        await state.clear()
        return
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text=s.name, callback_data=f"import_subj_{s.id}")] for s in subjects
    ])
    await message.answer("📚 <b>По какому предмету загружаем оценки?</b>", reply_markup=kb)


@router.callback_query(F.data.startswith("import_subj_"))
async def cb_excel_import(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    from app.bot.handlers.admin.excel_import import run_excel_import
    try:
        subject_id = int(call.data.removeprefix("import_subj_"))
    except ValueError:
        await call.answer()
        return
    data = await state.get_data()
    file_id = data.get("excel_file_id")
    if not file_id:
        await call.message.edit_text("⚠️ Файл устарел. Пришли `.xlsx` заново.")
        await call.answer()
        return

    await call.message.edit_text("⏳ Обрабатываю таблицу…")
    file_info = await call.bot.get_file(file_id)
    content = (await call.bot.download_file(file_info.file_path)).read()

    result = await run_excel_import(content, subject_id, staff_group(user))
    await state.clear()
    await call.message.edit_text(
        f"{'✅' if result['ok'] else '❌'} <b>{su.esc(result['message'])}</b>\n"
        f"Уроков: {result['lessons']} | Оценок: {result['grades']} | Не найдено: {result['unknown']}"
    )
    await call.answer()
