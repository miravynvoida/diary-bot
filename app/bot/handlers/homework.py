from aiogram import Router, types, F
from aiogram.filters import Command
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.features import vip_access, vip_enabled_for
from app.core.groups import scope_names, can_access_scope
from app.models.models import User, Homework, Subject, HomeworkDone, HomeworkViewed
from app.bot.keyboards import hw_menu_kb, hw_list_kb, hw_detail_kb
from app.bot.ui import show
from app.services import campus_schedule as campus
from app.services import schedule_utils as su
from app.services.tg_files import send_files, parse_files

router = Router()


async def _unviewed_ids(session, user_id: int) -> set[int]:
    res = await session.execute(
        select(HomeworkViewed.homework_id).where(HomeworkViewed.student_id == user_id)
    )
    viewed = set(res.scalars().all())
    active = (await session.execute(
        select(Homework.id).where(Homework.archived == False)  # noqa: E712
    )).scalars().all()
    return {hid for hid in active if hid not in viewed}


async def mark_viewed(session, user_id: int, hw_id: int):
    exists_q = await session.execute(
        select(HomeworkViewed.id).where(
            HomeworkViewed.student_id == user_id, HomeworkViewed.homework_id == hw_id
        )
    )
    if not exists_q.scalar_one_or_none():
        session.add(HomeworkViewed(student_id=user_id, homework_id=hw_id))
        await session.commit()


def hw_card_html(hw: Homework, subj: Subject, is_done: bool, is_vip: bool, vip_on: bool = True) -> str:
    lines = [f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>", f"🏷 <b>{su.esc(hw.title)}</b>"]
    if hw.task_text:
        lines.append(f"📝 {su.esc(hw.task_text)}")
    if hw.due_date:
        due = f"📅 Сдать до: <b>{su.fmt_dmy(hw.due_date)}</b>" if len(hw.due_date) == 10 else f"📅 Срок: <b>{su.esc(hw.due_date)}</b>"
        if getattr(hw, "due_pair", None):
            due += f" · к {hw.due_pair} паре"
        elif hw.due_type:
            due += f" ({su.esc(hw.due_type)})"
        lines.append(due)
    if hw.published_at:
        lines.append(f"🕐 Опубликовано: {su.esc(hw.published_at)}")
    if hw.explanation:
        lines.append(f"💡 {su.esc(hw.explanation)}")
    files = parse_files(hw.files)
    if files:
        names = ", ".join(f.get("name") or "файл" for f in files)
        lines.append(f"📎 Материалов: {len(files)} ({su.esc(names)})")
    if hw.solution_text and vip_on:
        if is_vip:
            lines.append(f"\n👑 <b>ГДЗ / решение:</b>\n{su.esc(hw.solution_text)}")
        else:
            lines.append("\n🔒 <i>Решение доступно VIP-студентам</i>")
    if is_done:
        lines.append("✅ <i>Отмечено как выполненное</i>")
    return "\n".join(lines)


async def open_homework(
    event: types.Message | types.CallbackQuery,
    user: User,
    hw_id: int,
) -> bool:
    """Показ карточки ДЗ с файлами. True — успех. Файлы всегда отдельными сообщениями."""
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            select(Homework, Subject).join(Subject, Homework.subject_id == Subject.id).where(Homework.id == hw_id)
        )).first()
        if not row:
            return False
        hw, subj = row
        if not can_access_scope(user, hw.group_name):
            return False

        is_vip = await vip_access(session, user)
        vip_on = await vip_enabled_for(session, user)
        done_q = (await session.execute(
            select(HomeworkDone.id).where(HomeworkDone.student_id == user.id, HomeworkDone.homework_id == hw_id)
        )).scalar_one_or_none()

        await mark_viewed(session, user.id, hw_id)
        files_json = hw.files

    msg = event.message if isinstance(event, types.CallbackQuery) else event
    bot = event.bot if isinstance(event, types.CallbackQuery) else msg.bot
    chat_id = msg.chat.id
    n = await send_files(bot, chat_id, files_json)
    has_files = bool(parse_files(files_json))
    await show(
        event,
        hw_card_html(hw, subj, is_done=bool(done_q), is_vip=is_vip, vip_on=vip_on)
        + (f"\n\n📎 Вложений отправлено: <b>{n}</b>" if has_files else ""),
        reply_markup=hw_detail_kb(hw.id, hw.subject_id, is_done=bool(done_q), has_files=has_files),
    )
    return True


@router.callback_query(F.data == "hw")
@router.message(Command("hw", "homework"))
async def cb_hw_menu(event: types.Message | types.CallbackQuery, user: User | None = None):
    if user is None:
        if isinstance(event, types.CallbackQuery):
            await event.answer("Сначала /start", show_alert=True)
        else:
            await event.answer("Сначала введи /start для авторизации.")
        return
    if campus.is_teacher_bot(user):
        if isinstance(event, types.CallbackQuery):
            await event.answer("Домашние задания — раздел студентов", show_alert=True)
        else:
            await event.answer("Домашние задания доступны студентам.")
        return

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,  # noqa: E712
                Homework.group_name.in_(scope_names(user.group_name)),
            )
        )).all()
        unviewed = await _unviewed_ids(session, user.id)

    by_subject: dict[int, list] = {}
    for hw, subj in rows:
        by_subject.setdefault(subj.id, []).append((hw, subj))

    subjects = []
    for sid, items in by_subject.items():
        subj = items[0][1]
        fresh = any(hw.id in unviewed for hw, _ in items)
        subjects.append((sid, f"{su.esc(subj.emoji)} {su.esc(subj.name)}", fresh))

    text = f"📚 <b>Домашние задания ({user.group_name})</b>\nВыбери предмет:"
    if not subjects:
        text = f"🎉 Для группы <b>{user.group_name}</b> нет актуальных домашних заданий."
        kb = hw_menu_kb([])
    else:
        kb = hw_menu_kb(subjects)

    await show(event, text, reply_markup=kb)


@router.callback_query(F.data.startswith("hw:dl"))
async def cb_hw_done_list(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(HomeworkDone.homework_id).where(HomeworkDone.student_id == user.id)
        )).scalars().all()
        if not rows:
            await show(call, "📥 Пока нет выполненных заданий.")
            return
        items = (await session.execute(
            select(Homework, Subject).join(Subject, Homework.subject_id == Subject.id).where(
                Homework.id.in_(rows), Homework.group_name.in_(scope_names(user.group_name))
            )
        )).all()

    lines = ["📥 <b>Выполненные ДЗ:</b>\n"]
    kb_items = []
    for hw, subj in items:
        label = f"{su.esc(subj.emoji)} {su.esc(subj.name)} — «{su.esc(hw.title)}»"
        lines.append(f"• {label}" + (" 📦" if hw.archived else ""))
        kb_items.append((hw.id, label[:60]))
    kb = hw_list_kb(0, kb_items)
    await show(call, "\n".join(lines), reply_markup=kb)


@router.callback_query(F.data.startswith("hw:v:"))
async def cb_hw_view(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        hw_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    ok = await open_homework(call, user, hw_id)
    if not ok:
        await call.answer("Не найдено", show_alert=True)


@router.callback_query(F.data.startswith("hw:files:"))
async def cb_hw_resend_files(call: types.CallbackQuery, user: User | None = None):
    """Повторно прислать вложения ДЗ (file_id + storage_id)."""
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        hw_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        hw = (await session.execute(select(Homework).where(Homework.id == hw_id))).scalar_one_or_none()
        if not hw or not can_access_scope(user, hw.group_name):
            await call.answer("Не найдено", show_alert=True)
            return
        files_json = hw.files
    if not parse_files(files_json):
        await call.answer("Нет вложений", show_alert=True)
        return
    n = await send_files(call.bot, call.message.chat.id, files_json)
    await call.answer(f"Отправлено: {n}" if n else "Не удалось отправить", show_alert=n == 0)


@router.callback_query(F.data.startswith("hw:done:"))
async def cb_hw_done_toggle(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        hw_id = int(call.data.split(":")[2])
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
        if not can_access_scope(user, hw.group_name):
            await call.answer("Не найдено", show_alert=True)
            return
        existing = (await session.execute(
            select(HomeworkDone).where(HomeworkDone.student_id == user.id, HomeworkDone.homework_id == hw_id)
        )).scalar_one_or_none()
        if existing:
            await session.delete(existing)
            is_done = False
        else:
            session.add(HomeworkDone(student_id=user.id, homework_id=hw_id))
            is_done = True
        await session.commit()
        is_vip = await vip_access(session, user)
        vip_on = await vip_enabled_for(session, user)

    try:
        await call.message.edit_text(
            hw_card_html(hw, subj, is_done=is_done, is_vip=is_vip, vip_on=vip_on),
            reply_markup=hw_detail_kb(
                hw.id, hw.subject_id, is_done=is_done, has_files=bool(parse_files(hw.files)),
            ),
        )
    except Exception:
        pass
    await call.answer("✅ Выполнено" if is_done else "↩️ Снята отметка")


@router.callback_query(F.data.startswith("hw:"))
async def cb_hw_subject(call: types.CallbackQuery, user: User | None = None):
    """Generic-хендлер списка ДЗ по предмету — регистрируется ПОСЛЕ точных hw:v:/hw:done:/hw:dl."""
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        subject_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer()
        return

    async with AsyncSessionLocal() as session:
        subj = (await session.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
        if not subj or not can_access_scope(user, subj.group_name):
            await call.answer("Предмет не найден", show_alert=True)
            return
        hws = (await session.execute(
            select(Homework).where(
                Homework.subject_id == subject_id,
                Homework.group_name.in_(scope_names(user.group_name)),
            ).order_by(Homework.archived.desc(), Homework.id.desc())
        )).scalars().all()
        done_ids = set((await session.execute(
            select(HomeworkDone.homework_id).where(HomeworkDone.student_id == user.id)
        )).scalars().all())

    items = []
    for hw in hws:
        badge = "📦 " if hw.archived else ("✅ " if hw.id in done_ids else "")
        due = su.fmt_dmy(hw.due_date) if hw.due_date and len(hw.due_date) == 10 else ""
        label = f"{badge}{due + ' • ' if due else ''}{hw.title[:40]} 📎" if parse_files(hw.files) else f"{badge}{due + ' • ' if due else ''}{hw.title[:44]}"
        items.append((hw.id, label))

    if not items:
        await show(call, f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nЗаданий пока нет.")
    else:
        await show(
            call,
            f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nВыбери задание:",
            reply_markup=hw_list_kb(subject_id, items),
        )
