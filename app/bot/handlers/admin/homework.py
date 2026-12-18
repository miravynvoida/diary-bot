"""Админ: ДЗ — мастер создания (FSM + файлы + превью + пуш), список, карточка, архив, правка."""
import json
from datetime import timedelta

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import User, Homework, Subject
from app.bot.keyboards import admin_back_kb, admin_groups_kb, admin_scope_kb
from app.core.groups import scope_names, scope_exists, is_global_admin, default_group_for, group_exists
from app.bot.states import HwNewSG
from app.services import schedule_utils as su
from app.services.tg_files import parse_files

router = Router(name="admin-hw")


def file_desc_from_message(message: types.Message) -> dict:
    """Извлекает file_id + mime из любого типа вложения (без записи в стор)."""
    if message.document:
        return {
            "type": "document",
            "name": message.document.file_name or "файл",
            "file_id": message.document.file_id,
            "mime": message.document.mime_type or "application/octet-stream",
        }
    if message.photo:
        ph = message.photo[-1]
        return {"type": "photo", "name": "photo.jpg", "file_id": ph.file_id, "mime": "image/jpeg"}
    if message.video:
        return {
            "type": "video",
            "name": message.video.file_name or "video",
            "file_id": message.video.file_id,
            "mime": message.video.mime_type or "video/mp4",
        }
    if message.audio:
        return {
            "type": "audio",
            "name": message.audio.file_name or "audio",
            "file_id": message.audio.file_id,
            "mime": message.audio.mime_type or "audio/mpeg",
        }
    if message.animation:
        return {
            "type": "animation",
            "name": "animation.gif",
            "file_id": message.animation.file_id,
            "mime": message.animation.mime_type or "image/gif",
        }
    if message.voice:
        return {
            "type": "voice",
            "name": "voice.ogg",
            "file_id": message.voice.file_id,
            "mime": message.voice.mime_type or "audio/ogg",
        }
    if message.video_note:
        return {
            "type": "video_note",
            "name": "кружок.mp4",
            "file_id": message.video_note.file_id,
            "mime": "video/mp4",
        }
    return {"type": "document", "name": "file", "file_id": "", "mime": "application/octet-stream"}


async def store_attachment_from_message(
    message: types.Message,
    *,
    uploaded_by: int | None,
    group_name: str,
) -> dict | None:
    """Канон: скачать из TG → StoredFile; file_id оставить как кэш отправки.

    Если getFile >20 МБ или ошибка — возвращает дескриптор только с file_id
    (старый путь), чтобы мастер ДЗ не ломался.
    """
    desc = file_desc_from_message(message)
    if not desc.get("file_id"):
        return None
    try:
        from app.services.file_store import save_telegram_file

        async with AsyncSessionLocal() as session:
            att = await save_telegram_file(
                session,
                message.bot,
                desc["file_id"],
                name=desc["name"],
                mime=desc.get("mime") or "application/octet-stream",
                uploaded_by=uploaded_by,
                group_name=group_name or "all",
                ftype=desc["type"],
            )
            await session.commit()
            return att
    except Exception as e:
        # Лимит getFile 20 МБ и прочие сбои — не валим мастер, оставляем кэш file_id
        await message.answer(
            f"⚠️ Не удалось сохранить «{su.esc(desc['name'])}» в хранилище "
            f"({su.esc(str(e)[:120])}). Оставлю как Telegram-файл (скачать с сайта "
            f"после бэкфилла/ручной перезаливки)."
        )
        return {
            "type": desc["type"],
            "name": desc["name"],
            "file_id": desc["file_id"],
        }


def hw_full_html(hw: Homework, subj: Subject) -> str:
    state = "📦 <i>(в архиве)</i>" if hw.archived else "✅ активно"
    lines = [
        f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b> • {state}",
        f"🏷 <b>{su.esc(hw.title)}</b>",
        f"📝 {su.esc(hw.task_text)}",
    ]
    if hw.due_date:
        lines.append(f"📅 Срок: <b>{su.esc(hw.due_date)}</b>" + (f" ({su.esc(hw.due_type)})" if hw.due_type else ""))
    if hw.explanation:
        lines.append(f"💡 {su.esc(hw.explanation)}")
    if hw.solution_text:
        lines.append(f"👑 ГДЗ: {su.esc(hw.solution_text[:80])}…")
    files = parse_files(hw.files)
    if files:
        lines.append("📎 Файлы: " + ", ".join(su.esc(f.get("name") or "файл") for f in files))
    if hw.published_at:
        lines.append(f"🕐 Опубликовано: {su.esc(hw.published_at)}")
    lines.append(f"🏛 Группа: {su.esc(hw.group_name)}")
    return "\n".join(lines)


def hw_card_kb(hw: Homework) -> types.InlineKeyboardMarkup:
    rows = []
    if not hw.archived:
        rows.append([types.InlineKeyboardButton(text="📦 В архив", callback_data=f"adm:hw:arc2:{hw.id}")])
    else:
        rows.append([types.InlineKeyboardButton(text="♻️ Восстановить", callback_data=f"adm:hw:res:{hw.id}")])
    rows.append([
        types.InlineKeyboardButton(text="✏️ Заголовок", callback_data=f"adm:hw:f:{hw.id}:title"),
        types.InlineKeyboardButton(text="📝 Задание", callback_data=f"adm:hw:f:{hw.id}:task"),
    ])
    rows.append([
        types.InlineKeyboardButton(text="📅 Срок", callback_data=f"adm:hw:f:{hw.id}:due"),
        types.InlineKeyboardButton(text="💡 Пояснение", callback_data=f"adm:hw:f:{hw.id}:expl"),
    ])
    rows.append([
        types.InlineKeyboardButton(text="👑 ГДЗ", callback_data=f"adm:hw:f:{hw.id}:sol"),
        types.InlineKeyboardButton(text="🗑 Удалить", callback_data=f"adm:hw:delc:{hw.id}"),
    ])
    rows.append([types.InlineKeyboardButton(text="◀ К списку", callback_data=f"adm:hw:d:{hw.subject_id}")])
    return types.InlineKeyboardMarkup(inline_keyboard=rows)


# --- Меню ДЗ -------------------------------------------------------------------

@router.callback_query(F.data == "adm:hw")
async def cb_hw_root(call: types.CallbackQuery, user: User | None = None):
    await call.message.answer(
        "📚 <b>Домашние задания</b>\nЧто делаем?",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="➕ Новое ДЗ", callback_data="adm:hw:new")],
            [types.InlineKeyboardButton(text="📋 Существующие", callback_data="adm:hw:l")],
            [types.InlineKeyboardButton(text="📦 Архив", callback_data="adm:hw:arc")],
            [types.InlineKeyboardButton(text="◀ Панель", callback_data="adm")],
        ]),
    )
    await call.answer()


async def _hw_groups(session, user: User, archived: bool, subject_id: int | None = None):
    stmt = (
        select(Homework, Subject)
        .join(Subject, Homework.subject_id == Subject.id)
        .where(Homework.archived == archived)
        .order_by(Homework.id.desc())
    )
    if user.role != "admin":
        stmt = stmt.where(Homework.group_name.in_(scope_names(user.group_name)))
    return (await session.execute(stmt)).all()


@router.callback_query(F.data == "adm:hw:l")
@router.callback_query(F.data == "adm:hw:arc")
async def cb_hw_list(call: types.CallbackQuery, user: User | None = None):
    archived = call.data == "adm:hw:arc"
    async with AsyncSessionLocal() as session:
        rows = await _hw_groups(session, user, archived)
    if not rows:
        await call.message.answer("📭 Список пуст." if archived else "📭 Активных ДЗ нет.")
        await call.answer()
        return
    by_subject: dict[int, tuple[Subject, int]] = {}
    for hw, subj in rows:
        label, cnt = by_subject.get(subj.id, (subj, 0))
        by_subject[subj.id] = (subj, cnt + 1)
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text=f"{subj.emoji} {subj.name} ({cnt})", callback_data=f"adm:hw:d:{sid}")]
        for sid, (subj, cnt) in by_subject.items()
    ] + [[types.InlineKeyboardButton(text="◀ Панель", callback_data="adm")]])
    await call.message.answer("📚 <b>Выбери дисциплину:</b>" if not archived else "📦 <b>Архив по дисциплинам:</b>", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:hw:d:"))
async def cb_hw_by_subject(call: types.CallbackQuery, user: User | None = None):
    try:
        subject_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj:
            await call.answer("Не найдено", show_alert=True)
            return
        stmt = select(Homework).where(Homework.subject_id == subject_id).order_by(Homework.archived, Homework.id.desc())
        if user.role != "admin":
            stmt = stmt.where(Homework.group_name.in_(scope_names(user.group_name)))
        hws = (await session.execute(stmt)).scalars().all()
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(
            text=f"{'📦 ' if hw.archived else ''}{hw.title[:44]}{(' • ' + hw.due_date) if hw.due_date else ''}",
            callback_data=f"adm:hw:i:{hw.id}",
        )] for hw in hws
    ] + [[types.InlineKeyboardButton(text="◀ Назад", callback_data="adm:hw:l")]])
    await call.message.answer(f"{subj.emoji} <b>{su.esc(subj.name)}</b>\nВыбери задание:", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:hw:i:"))
async def cb_hw_item(call: types.CallbackQuery, user: User | None = None):
    try:
        hw_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            select(Homework, Subject).join(Subject, Homework.subject_id == Subject.id).where(Homework.id == hw_id)
        )).first()
    if not row:
        await call.answer("Не найдено", show_alert=True)
        return
    hw, subj = row
    await call.message.answer(hw_full_html(hw, subj), reply_markup=hw_card_kb(hw))
    await call.answer()


@router.callback_query(F.data.startswith("adm:hw:arc2:"))
async def cb_hw_archive(call: types.CallbackQuery):
    try:
        hw_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        hw = await session.get(Homework, hw_id)
        if hw:
            hw.archived = True
            hw.archived_at = su.now().strftime("%d.%m.%Y %H:%M")
            await session.commit()
    await call.answer("В архиве")
    await cb_hw_item(call)


@router.callback_query(F.data.startswith("adm:hw:res:"))
async def cb_hw_restore(call: types.CallbackQuery):
    try:
        hw_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        hw = await session.get(Homework, hw_id)
        if hw:
            hw.archived = False
            hw.archived_at = None
            await session.commit()
    await call.answer("Восстановлено")
    await cb_hw_item(call)


@router.callback_query(F.data.startswith("adm:hw:delc:"))
async def cb_hw_del_confirm(call: types.CallbackQuery):
    hw_id = call.data.split(":")[3]
    await call.message.answer(
        "🗑 <b>Точно удалить ДЗ?</b>Действие необратимо.",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"adm:hw:del:{hw_id}")],
            [types.InlineKeyboardButton(text="◀ Отмена", callback_data=f"adm:hw:i:{hw_id}")],
        ]),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:hw:del:"))
async def cb_hw_delete(call: types.CallbackQuery):
    try:
        hw_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        hw = await session.get(Homework, hw_id)
        if hw:
            await session.delete(hw)
            await session.commit()
    await call.message.answer("🗑 ДЗ удалено.")
    await call.answer()


# --- Правка полей существующего ДЗ ------------------------------------------------

FIELD_TITLES = {
    "title": "заголовок",
    "task": "текст задания",
    "due": "срок (ГГГГ-ММ-ДД, ДД.ММ.ГГГГ или «-» чтобы убрать)",
    "expl": "пояснение (или «-» чтобы убрать)",
    "sol": "ГДЗ/решение для VIP (или «-» чтобы убрать)",
}


@router.callback_query(F.data.startswith("adm:hw:f:"))
async def cb_hw_edit_field(call: types.CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    try:
        hw_id, field = int(parts[3]), parts[4]
    except (IndexError, ValueError):
        await call.answer()
        return
    if field not in FIELD_TITLES:
        await call.answer()
        return
    await state.update_data(edit_hw_id=hw_id, edit_field=field)
    await state.set_state(HwNewSG.input)
    await call.message.answer(f"✍️ Введи новое значение — <b>{FIELD_TITLES[field]}</b>:\n/cancel — отмена.")
    await call.answer()


@router.message(HwNewSG.input, F.text & ~F.text.startswith("/"))
async def fsm_edit_field(message: types.Message, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    hw_id, field = data.get("edit_hw_id"), data.get("edit_field")
    if not hw_id or not field:
        await state.clear()
        await message.answer("⚠️ Сессия устарела.")
        return
    text = (message.text or "").strip()

    due = None
    if field == "due":
        if text == "-":
            due = ""
        elif len(text) == 10 and text[4] == "-":
            due = text
        else:
            parsed = _parse_date_loose(text)
            if not parsed:
                await message.answer("❌ Формат даты: ГГГГ-ММ-ДД или ДД.ММ.ГГГГ. Ещё раз:")
                return
            due = parsed

    async with AsyncSessionLocal() as session:
        hw = await session.get(Homework, hw_id)
        if not hw:
            await state.clear()
            await message.answer("ДЗ не найдено.")
            return
        if field == "due":
            hw.due_date = due or None
        elif field == "title":
            hw.title = text[:150]
        elif field == "task":
            hw.task_text = text
        elif field == "expl":
            hw.explanation = None if text == "-" else text
        elif field == "sol":
            hw.solution_text = None if text == "-" else text
        await session.commit()
        subj = await session.get(Subject, hw.subject_id)
        kb = hw_card_kb(hw)
    await state.clear()
    await message.answer("✅ Поле обновлено:\n\n" + hw_full_html(hw, subj), reply_markup=kb)


def _parse_date_loose(text: str) -> str | None:
    t = text.strip().replace(".", "-")
    parts = t.split("-")
    if len(parts) != 3:
        return None
    if len(parts[0]) == 4:
        y, m, d = parts
    else:
        d, m, y = parts
    if not (y.isdigit() and m.isdigit() and d.isdigit()):
        return None
    if len(y) == 2:
        y = "20" + y
    try:
        from datetime import date
        date(int(y), int(m), int(d))
    except ValueError:
        return None
    return f"{y}-{int(m):02d}-{int(d):02d}"


# --- Мастер нового ДЗ (FSM) --------------------------------------------------------

async def _subject_kb(group: str, prefix: str = "hwd:disc:"):
    """Дисциплины только выбранной аудитории (группа / весь поток) — чужие предметы не показываем."""
    from app.core.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        stmt = select(Subject).where(Subject.group_name.in_(scope_names(group))).order_by(Subject.id)
        subjects = (await session.execute(stmt)).scalars().all()
    rows = [[types.InlineKeyboardButton(text=f"{s.emoji} {s.name}", callback_data=f"{prefix}{s.id}")] for s in subjects]
    return types.InlineKeyboardMarkup(inline_keyboard=rows + [[types.InlineKeyboardButton(text="🗑 Отмена", callback_data="hwd:cancel")]])


@router.callback_query(F.data == "adm:hw:new")
async def cb_hw_new(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.set_state(HwNewSG.subject)
    if is_global_admin(user):
        await call.message.answer(
            "➕ <b>Новое ДЗ</b>\nШаг 0/6. Кому адресовано (группа или весь поток)?",
            reply_markup=admin_scope_kb("hwd:grp:", "hwd:cancel"),
        )
        await call.answer()
        return
    group = default_group_for(user) or user.group_name
    await state.update_data(group=group)
    await call.message.answer("➕ <b>Новое ДЗ</b>\nШаг 1/6. Выбери дисциплину:", reply_markup=await _subject_kb(group))
    await call.answer()


@router.callback_query(F.data.startswith("hwd:grp:"))
async def cb_pick_scope(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    group = call.data.removeprefix("hwd:grp:")
    if not scope_exists(group) or not is_global_admin(user):
        await call.answer("Недоступно", show_alert=True)
        return
    await state.update_data(group=group)
    await state.set_state(HwNewSG.subject)
    await call.message.edit_text(
        f"🏛 Аудитория: <b>{su.esc(group)}</b>\nШаг 1/6. Выбери дисциплину:",
        reply_markup=await _subject_kb(group),
    )
    await call.answer()


@router.callback_query(F.data.startswith("hwd:disc:"))
async def cb_pick_subject(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    try:
        subject_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    data = await state.get_data()
    group = data.get("group")
    if not group or not scope_exists(group):
        await state.clear()
        await call.answer("Сначала выбери аудиторию: начни заново.", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
    if not subj or subj.group_name not in scope_names(group):
        await call.answer("Эта дисциплина не относится к выбранной аудитории", show_alert=True)
        return
    await state.update_data(subject_id=subject_id, group=group, files=[])
    await state.set_state(HwNewSG.title)
    await call.message.edit_text("Шаг 2/6. Введи <b>заголовок</b> ДЗ (например «Параграф 14, задачи 1-20»):\n/cancel — отмена.")
    await call.answer()


@router.message(HwNewSG.title, F.text & ~F.text.startswith("/"))
async def fsm_title(message: types.Message, state: FSMContext):
    await state.update_data(title=(message.text or "").strip()[:150])
    await state.set_state(HwNewSG.task)
    await message.answer("Шаг 3/6. Введи <b>текст задания</b>:\n/cancel — отмена.")


@router.message(HwNewSG.task, F.text & ~F.text.startswith("/"))
async def fsm_task(message: types.Message, state: FSMContext):
    await state.update_data(task=(message.text or "").strip())
    await state.set_state(HwNewSG.due)
    data = await state.get_data()
    n = su.now()
    tomorrow = su.iso(n.date() + timedelta(days=1))

    # Следующие пары выбранной дисциплины — срок «к паре» (только для конкретной группы: у потока сетки нет)
    options: list[dict] = []
    group = data.get("group")
    if group and group_exists(group):
        async with AsyncSessionLocal() as session:
            subj = await session.get(Subject, data.get("subject_id"))
            if subj:
                options = await su.upcoming_lessons(session, group, subj.name, limit=6)
    await state.update_data(due_options=[{"date": o["date"], "pair": o["pair_number"]} for o in options])

    rows = [[types.InlineKeyboardButton(text=f"📚 {o['label']}"[:60], callback_data=f"hwd:dp:{i}")]
            for i, o in enumerate(options)]
    rows.append([
        types.InlineKeyboardButton(text="📅 Завтра", callback_data=f"hwd:due:{tomorrow}"),
        types.InlineKeyboardButton(text="➕ Неделя", callback_data=f"hwd:due:{su.iso(n.date() + timedelta(days=7))}"),
    ])
    rows.append([types.InlineKeyboardButton(text="➖ Без срока", callback_data="hwd:due:-")])
    rows.append([types.InlineKeyboardButton(text="🗑 Отмена", callback_data="hwd:cancel")])
    hint = ("Выбери <b>следующую пару</b> по этой дисциплине или другой срок" if options else
            "Выбери срок")
    await message.answer(
        f"Шаг 4/6. <b>Срок сдачи.</b> {hint} (или введи дату ГГГГ-ММ-ДД / ДД.ММ.ГГГГ, «-» — без срока):",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("hwd:dp:"))
async def cb_due_pair(call: types.CallbackQuery, state: FSMContext):
    """Срок = конкретная будущая пара дисциплины из списка."""
    data = await state.get_data()
    options = data.get("due_options") or []
    try:
        opt = options[int(call.data.split(":")[2])]
    except (IndexError, ValueError):
        await call.answer("Список устарел, введи срок вручную", show_alert=True)
        return
    await state.update_data(due=opt["date"], due_pair=opt["pair"])
    await state.set_state(HwNewSG.expl)
    await call.message.edit_text("Шаг 5/6. <b>Пояснение</b> (подсказка студентам) или «-» — пропустить:\n/cancel — отмена.")
    await call.answer()


@router.callback_query(F.data.startswith("hwd:due:"))
async def cb_due(call: types.CallbackQuery, state: FSMContext):
    raw = call.data.split(":")[2]
    due = None if raw == "-" else raw
    await state.update_data(due=due, due_pair=None)
    await state.set_state(HwNewSG.expl)
    await call.message.edit_text("Шаг 5/6. <b>Пояснение</b> (подсказка студентам) или «-» — пропустить:\n/cancel — отмена.")
    await call.answer()


@router.message(HwNewSG.due, F.text & ~F.text.startswith("/"))
async def fsm_due_text(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    due = None if text == "-" else _parse_date_loose(text)
    if due is None and text != "-":
        await message.answer("❌ Не понял дату. Формат ГГГГ-ММ-ДД или ДД.ММ.ГГГГ (или «-» — без срока):")
        return
    await state.update_data(due=due, due_pair=None)
    await state.set_state(HwNewSG.expl)
    await message.answer("Шаг 5/6. <b>Пояснение</b> (подсказка студентам) или «-» — пропустить:\n/cancel — отмена.")


@router.message(HwNewSG.expl, F.text & ~F.text.startswith("/"))
async def fsm_expl(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    await state.update_data(expl=None if text == "-" else text)
    await state.set_state(HwNewSG.files)
    await message.answer(
        "Шаг 6/6. <b>Файлы</b> — пришли документы/фото (по одному) или нажми «Готово».\n"
        "<i>Можно прислать ссылку на ГДЗ отдельным сообщением — она попадёт в решение для VIP.</i>",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="✅ Без файлов", callback_data="hwd:nof")],
            [types.InlineKeyboardButton(text="🗑 Отмена", callback_data="hwd:cancel")],
        ]),
    )


@router.message(HwNewSG.files, F.document | F.photo | F.video | F.audio | F.animation | F.voice | F.video_note)
async def fsm_files(message: types.Message, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    group = data.get("group") or (user.group_name if user else "all")
    desc = await store_attachment_from_message(
        message,
        uploaded_by=user.id if user else None,
        group_name=group,
    )
    if not desc:
        return
    files = list(data.get("files", []))
    files.append(desc)
    await state.update_data(files=files)
    await message.answer(
        f"📎 Файл «{su.esc(desc['name'])}» добавлен ({len(files)} шт.). Ещё файл — присылай, либо:",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="✅ Готово, показать превью", callback_data="hwd:fok")],
            [types.InlineKeyboardButton(text="🗑 Отмена", callback_data="hwd:cancel")],
        ]),
    )


@router.callback_query(F.data == "hwd:nof")
async def cb_nof(call: types.CallbackQuery, state: FSMContext):
    await state.update_data(files=[])
    await show_preview(call, state)


@router.callback_query(F.data == "hwd:fok")
async def cb_fok(call: types.CallbackQuery, state: FSMContext):
    await show_preview(call, state)


async def show_preview(call_or_msg, state: FSMContext):
    data = await state.get_data()
    await state.set_state(HwNewSG.preview)
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, data.get("subject_id"))
    files = data.get("files", [])
    text = (
        "👀 <b>Превью перед публикацией:</b>\n\n"
        f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\n"
        f"🏷 <b>{su.esc(data.get('title', ''))}</b>\n"
        f"📝 {su.esc(data.get('task', ''))}\n"
        + (f"📅 Срок: <b>{su.esc(data['due'])}</b>"
           + (f" · к {data['due_pair']} паре" if data.get("due_pair") else "") + "\n" if data.get("due") else "")
        + (f"💡 {su.esc(data['expl'])}\n" if data.get("expl") else "")
        + (f"📎 Файлов: {len(files)}\n" if files else "")
        + f"🏛 Группа: <b>{su.esc(data.get('group', 'all'))}</b>"
    )
    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🚀 Опубликовать и разослать", callback_data="hwd:pub")],
        [types.InlineKeyboardButton(text="🗑 Отмена", callback_data="hwd:cancel")],
    ])
    target = call_or_msg.message if isinstance(call_or_msg, types.CallbackQuery) else call_or_msg
    await target.answer(text, reply_markup=kb)
    if isinstance(call_or_msg, types.CallbackQuery):
        await call_or_msg.answer()


@router.callback_query(F.data == "hwd:pub")
async def cb_publish(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    await state.clear()

    from app.services.scheduler import push_new_homework
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, data.get("subject_id"))
        pub_group = data.get("group")
        if not subj or not scope_exists(pub_group) or subj.group_name not in scope_names(pub_group):
            await call.message.answer("❌ Дисциплина не соответствует аудитории. Начни заново.")
            await call.answer()
            return
        hw = Homework(
            subject_id=data["subject_id"],
            group_name=pub_group,
            title=data.get("title", ""),
            task_text=data.get("task", ""),
            due_date=data.get("due"),
            due_pair=data.get("due_pair"),
            explanation=data.get("expl"),
            files=json.dumps(data.get("files", []), ensure_ascii=False),
            published_at=su.now().strftime("%d.%m.%Y %H:%M"),
            created_by=user.tg_id if user else None,
        )
        session.add(hw)
        await session.commit()
        hw_id = hw.id

    sent = await push_new_homework(hw_id)
    await call.message.answer(
        f"🚀 <b>ДЗ опубликовано</b> (#{hw_id}).Пуш получили: <b>{sent}</b> студентов группы.",
    )
    await call.answer()


@router.callback_query(F.data == "hwd:cancel")
async def cb_cancel_wizard(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("🗑 Создание ДЗ отменено.")
    await call.answer()
