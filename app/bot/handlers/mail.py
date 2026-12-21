"""Почта в Telegram-боте: мастер в одном сообщении, ящик, история, ответ."""
from __future__ import annotations

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.loader import bot
from app.bot.states import MailSG
from app.bot.ui import show
from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.core.groups import default_group_for, group_exists
from app.models.models import User
from app.services import mail_bot as mb
from app.services import mail_compose as mc
from app.services import mail_subjects as mail_subj
from app.services import schedule_utils as su

router = Router(name="mail")

CHANNELS = [
    ("starosta", "Староста"),
    ("admin", "Администрация"),
    ("teacher", "Преподаватель"),
    ("tech", "Техподдержка"),
]


def _home_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✉️ Новое письмо", callback_data="mail:new")],
        [InlineKeyboardButton(text="📂 Мои письма", callback_data="mail:in")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def _channel_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=lab, callback_data=f"mail:ch:{cid}")] for cid, lab in CHANNELS]
    rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _subject_kb(channel: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=p["label"][:40], callback_data=f"mail:sub:{p['id']}")]
        for p in mail_subj.presets_for(channel)
    ]
    rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _files_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить", callback_data="mail:send")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mail:cancel")],
    ])


def _thread_kb(ticket_id: int, *, closed: bool) -> InlineKeyboardMarkup:
    rows = []
    if not closed:
        rows.append([InlineKeyboardButton(text="↩️ Ответить", callback_data=f"mail:r:{ticket_id}")])
    rows.append([InlineKeyboardButton(text="◀ Мои письма", callback_data="mail:in")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _tickets_on(user: User) -> bool:
    group = user.group_name if group_exists(user.group_name) else default_group_for(user)
    async with AsyncSessionLocal() as db:
        return await feature_enabled(db, "tickets", group or "all")


async def _remember_prompt(state: FSMContext, sent) -> None:
    msg = sent if isinstance(sent, types.Message) else None
    if msg is None:
        return
    await state.update_data(mail_chat_id=msg.chat.id, mail_msg_id=msg.message_id)


async def _edit_prompt(state: FSMContext, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    data = await state.get_data()
    chat_id = data.get("mail_chat_id")
    mid = data.get("mail_msg_id")
    if chat_id and mid:
        try:
            await bot.edit_message_text(
                text,
                chat_id=chat_id,
                message_id=mid,
                reply_markup=kb,
                parse_mode="HTML",
            )
            return
        except Exception:
            pass
    sent = await bot.send_message(chat_id or 0, text, reply_markup=kb, parse_mode="HTML") if chat_id else None
    if sent:
        await _remember_prompt(state, sent)


async def _drop_user_message(message: types.Message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


async def _finish_action(chat_id: int, message_id: int | None, text: str, kb: InlineKeyboardMarkup) -> None:
    if message_id:
        try:
            await bot.delete_message(chat_id, message_id)
        except Exception:
            pass
    await bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")


async def _guard(event: types.Message | types.CallbackQuery, user: User | None) -> bool:
    msg = event.message if isinstance(event, types.CallbackQuery) else event
    if not user:
        if isinstance(event, types.CallbackQuery):
            await event.answer("Сначала /start", show_alert=True)
        elif msg:
            await msg.answer("Сначала /start")
        return False
    if not await _tickets_on(user):
        text = "Почта выключена для вашей группы."
        if isinstance(event, types.CallbackQuery):
            await event.answer(text, show_alert=True)
        elif msg:
            await msg.answer(text)
        return False
    return True


@router.message(Command("mail"))
@router.message(F.text.func(lambda t: (t or "").strip().lower() in ("почта", "письмо", "/почта")))
@router.callback_query(F.data == "mail")
async def mail_home(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _guard(event, user):
        return
    await state.clear()
    sent = await show(event, "✉️ <b>Почта</b>\nНовое письмо или история переписки.", reply_markup=_home_kb())
    if isinstance(event, types.CallbackQuery):
        await event.answer()
    return sent


@router.callback_query(F.data == "mail:new")
async def mail_new(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _guard(call, user):
        return
    await state.clear()
    await state.set_state(MailSG.channel)
    sent = await show(call, "✉️ <b>Новое письмо</b>\nКому отправить?", reply_markup=_channel_kb())
    await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
    await call.answer()


@router.callback_query(F.data == "mail:cancel")
async def mail_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await show(call, "Письмо отменено.", reply_markup=_home_kb())
    await call.answer()


async def _ask_subject(event, state: FSMContext, channel: str):
    await state.set_state(MailSG.subject)
    sent = await show(event, "Тема вопроса:", reply_markup=_subject_kb(channel))
    await _remember_prompt(state, sent if isinstance(sent, types.Message) else getattr(event, "message", None))


@router.callback_query(MailSG.channel, F.data.startswith("mail:ch:"))
async def mail_channel(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    ch = call.data.removeprefix("mail:ch:")
    await state.update_data(mail_channel=ch, mail_files=[], mail_teacher_ids=[], mail_group=None)
    if ch == "starosta" and user and mb.needs_starosta_group_pick(user):
        groups = mb.starosta_groups_for(user)
        if not groups:
            await show(call, "Нет групп, старосте которых можно написать.", reply_markup=_home_kb())
            await state.clear()
            await call.answer()
            return
        if len(groups) == 1:
            await state.update_data(mail_group=groups[0])
            await _ask_subject(call, state, ch)
            await call.answer()
            return
        await state.set_state(MailSG.group)
        rows = [
            [InlineKeyboardButton(text=name, callback_data=f"mail:g:{idx}")]
            for idx, name in enumerate(groups[:40])
        ]
        rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
        sent = await show(call, "Какой группе старосте написать?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
        await call.answer()
        return
    if ch in ("teacher", "admin"):
        await state.set_state(MailSG.recipients)
        async with AsyncSessionLocal() as db:
            if ch == "teacher":
                rows_u = await mb.list_mail_teachers(db, user)
            else:
                rows_u = await mb.list_mail_admins(db, user)
        if not rows_u:
            await show(call, "Список адресатов пуст. Используйте Mini App.", reply_markup=_home_kb())
            await state.clear()
            await call.answer()
            return
        kb_rows = []
        for u in rows_u:
            short = " ".join((u.full_name or "").split()[:2]) or f"#{u.id}"
            kb_rows.append([InlineKeyboardButton(text=short[:40], callback_data=f"mail:to:{u.id}")])
        if ch == "teacher":
            kb_rows.append([InlineKeyboardButton(text="✅ Готово", callback_data="mail:to:done")])
        kb_rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
        sent = await show(
            call,
            "Выберите адресата:" + (" (можно несколько, затем «Готово»)" if ch == "teacher" else ""),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
        )
        await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
        await call.answer()
        return

    await _ask_subject(call, state, ch)
    await call.answer()


@router.callback_query(MailSG.group, F.data.startswith("mail:g:"))
async def mail_pick_group(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not user:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        idx = int(call.data.removeprefix("mail:g:"))
        group = mb.starosta_groups_for(user)[idx]
    except (ValueError, IndexError):
        await call.answer("Группа не найдена", show_alert=True)
        return
    await state.update_data(mail_group=group)
    data = await state.get_data()
    await _ask_subject(call, state, data.get("mail_channel") or "starosta")
    await call.answer()


@router.callback_query(MailSG.recipients, F.data.startswith("mail:to:"))
async def mail_pick_to(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    ch = data.get("mail_channel")
    raw = call.data.removeprefix("mail:to:")
    ids = list(data.get("mail_teacher_ids") or [])
    if raw == "done":
        if not ids:
            await call.answer("Выберите хотя бы одного", show_alert=True)
            return
        await _ask_subject(call, state, ch)
        await call.answer()
        return
    try:
        uid = int(raw)
    except ValueError:
        await call.answer()
        return
    if ch == "admin":
        await state.update_data(mail_teacher_ids=[uid])
        await _ask_subject(call, state, ch)
        await call.answer()
        return
    if uid in ids:
        ids = [x for x in ids if x != uid]
    else:
        ids.append(uid)
    await state.update_data(mail_teacher_ids=ids)
    async with AsyncSessionLocal() as db:
        rows_u = await mb.list_mail_teachers(db, user) if user else []
    kb_rows = []
    for u in rows_u:
        short = " ".join((u.full_name or "").split()[:2]) or f"#{u.id}"
        mark = "✓ " if u.id in ids else ""
        kb_rows.append([InlineKeyboardButton(text=(mark + short)[:40], callback_data=f"mail:to:{u.id}")])
    kb_rows.append([InlineKeyboardButton(text="✅ Готово", callback_data="mail:to:done")])
    kb_rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
    sent = await show(
        call,
        f"Выбрано: {len(ids)}. Можно отметить ещё или нажать «Готово».",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
    )
    await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
    await call.answer(f"Выбрано: {len(ids)}")


@router.callback_query(MailSG.subject, F.data.startswith("mail:sub:"))
async def mail_subject(call: types.CallbackQuery, state: FSMContext):
    sid = call.data.removeprefix("mail:sub:")
    await state.update_data(mail_subject_id=sid)
    if sid == "other":
        await state.set_state(MailSG.subject_custom)
        sent = await show(call, "Введите свою тему текстом:")
        await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
        await call.answer()
        return
    await state.set_state(MailSG.body)
    sent = await show(call, "Напишите текст письма:")
    await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
    await call.answer()


@router.message(MailSG.subject_custom, F.text & ~F.text.startswith("/"))
async def mail_subject_custom(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()[:150]
    await _drop_user_message(message)
    if not text:
        await _edit_prompt(state, "Пустая тема — ещё раз:")
        return
    await state.update_data(mail_subject=text, mail_subject_id="other")
    await state.set_state(MailSG.body)
    await _edit_prompt(state, "Напишите текст письма:")


@router.message(MailSG.body, F.text & ~F.text.startswith("/"))
async def mail_body(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    await _drop_user_message(message)
    if not text:
        await _edit_prompt(state, "Пустой текст — ещё раз:")
        return
    await state.update_data(mail_body=text, mail_files=[])
    await state.set_state(MailSG.files)
    await _edit_prompt(state, "📎 Пришлите файлы (по одному) или нажмите «Отправить».", _files_kb())


@router.message(MailSG.files, F.photo | F.document)
async def mail_files(message: types.Message, state: FSMContext):
    data = await state.get_data()
    files = list(data.get("mail_files") or [])
    if message.photo:
        ph = message.photo[-1]
        files.append({"type": "photo", "file_id": ph.file_id, "name": "photo.jpg"})
    elif message.document:
        d = message.document
        files.append({
            "type": "document",
            "file_id": d.file_id,
            "name": d.file_name or "file",
            "mime": d.mime_type,
        })
    await state.update_data(mail_files=files)
    await _drop_user_message(message)
    await _edit_prompt(state, f"Добавлено файлов: {len(files)}. Ещё файл или «Отправить».", _files_kb())


@router.callback_query(F.data == "mail:send")
async def mail_send(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not user:
        await call.answer("Сначала /start", show_alert=True)
        return
    data = await state.get_data()
    ch = data.get("mail_channel") or "starosta"
    body = (data.get("mail_body") or "").strip()
    if not body:
        await call.answer("Нет текста", show_alert=True)
        return
    async with AsyncSessionLocal() as db:
        try:
            result = await mc.create_mail(
                db,
                user=user,
                channel=ch,
                message=body,
                subject=data.get("mail_subject") or "",
                subject_id=data.get("mail_subject_id"),
                teacher_ids=data.get("mail_teacher_ids") or [],
                files=data.get("mail_files") or None,
                target_group=data.get("mail_group"),
            )
        except (PermissionError, ValueError, RuntimeError) as e:
            await call.answer(str(e), show_alert=True)
            return
    chat_id = call.message.chat.id if call.message else (data.get("mail_chat_id") or call.from_user.id)
    mid = call.message.message_id if call.message else data.get("mail_msg_id")
    await state.clear()
    await _finish_action(
        chat_id,
        mid,
        f"✅ Письмо №{result['number']} отправлено ({su.esc(result['subject'])}).",
        _thread_kb(result["id"], closed=False),
    )
    await call.answer()


async def _inbox_view(user: User, page: int) -> tuple[str, InlineKeyboardMarkup]:
    offset = max(0, page) * mb.INBOX_PAGE
    async with AsyncSessionLocal() as db:
        items, total = await mb.list_inbox(db, user, offset=offset)
    if not items:
        return "Писем пока нет.", _home_kb()
    rows = [
        [InlineKeyboardButton(text=mb.inbox_line(t)[:60], callback_data=f"mail:t:{t.id}")]
        for t in items
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀", callback_data=f"mail:in:{page - 1}"))
    if offset + len(items) < total:
        nav.append(InlineKeyboardButton(text="▶", callback_data=f"mail:in:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="◀ Почта", callback_data="mail")])
    return f"📂 <b>Мои письма</b> · {total}", InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "mail:in")
@router.callback_query(F.data.startswith("mail:in:"))
async def mail_inbox(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _guard(call, user):
        return
    await state.clear()
    page = 0
    if call.data.startswith("mail:in:"):
        try:
            page = max(0, int(call.data.removeprefix("mail:in:")))
        except ValueError:
            page = 0
    text, kb = await _inbox_view(user, page)
    await show(call, text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("mail:t:"))
async def mail_thread(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _guard(call, user):
        return
    try:
        tid = int(call.data.removeprefix("mail:t:"))
    except ValueError:
        await call.answer("Письмо не найдено", show_alert=True)
        return
    await state.clear()
    async with AsyncSessionLocal() as db:
        ticket = await mb.load_ticket(db, user, tid)
        if not ticket:
            await call.answer("Нет доступа к письму", show_alert=True)
            return
        text = mb.thread_html(ticket)
        closed = (ticket.status or "") == "closed"
    await show(call, text, reply_markup=_thread_kb(tid, closed=closed))
    await call.answer()


@router.callback_query(F.data.startswith("mail:r:"))
async def mail_reply_start(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not await _guard(call, user):
        return
    try:
        tid = int(call.data.removeprefix("mail:r:"))
    except ValueError:
        await call.answer("Письмо не найдено", show_alert=True)
        return
    async with AsyncSessionLocal() as db:
        ticket = await mb.load_ticket(db, user, tid)
        if not ticket:
            await call.answer("Нет доступа к письму", show_alert=True)
            return
        if (ticket.status or "") == "closed":
            await call.answer("Письмо закрыто", show_alert=True)
            return
    await state.clear()
    await state.set_state(MailSG.reply)
    await state.update_data(mail_reply_id=tid)
    sent = await show(call, f"↩️ Ответ на письмо №{ticket.number or tid}. Напишите текст:")
    await _remember_prompt(state, sent if isinstance(sent, types.Message) else call.message)
    await call.answer()


@router.message(MailSG.reply, F.text & ~F.text.startswith("/"))
async def mail_reply_body(message: types.Message, state: FSMContext, user: User | None = None):
    if not user:
        return
    data = await state.get_data()
    tid = int(data.get("mail_reply_id") or 0)
    body = (message.text or "").strip()
    await _drop_user_message(message)
    if not body:
        await _edit_prompt(state, "Пустой ответ — напишите ещё раз:")
        return
    async with AsyncSessionLocal() as db:
        try:
            result = await mc.reply_mail(db, user=user, ticket_id=tid, text=body)
        except (PermissionError, ValueError) as e:
            await _edit_prompt(state, su.esc(str(e)), _thread_kb(tid, closed=False))
            await state.clear()
            return
    chat_id = data.get("mail_chat_id") or message.chat.id
    mid = data.get("mail_msg_id")
    await state.clear()
    await _finish_action(
        chat_id,
        mid,
        f"✅ Ответ на письмо №{result['number']} отправлен.",
        _thread_kb(tid, closed=False),
    )
