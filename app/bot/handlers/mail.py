"""Написать письмо из Telegram-бота (/mail, mail)."""
from __future__ import annotations

from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.core.groups import group_exists, default_group_for
from app.models.models import User
from app.bot.states import MailSG
from app.services import mail_subjects as mail_subj
from app.services import mail_compose as mc
from app.services import schedule_utils as su

router = Router(name="mail")

CHANNELS = [
    ("starosta", "Староста"),
    ("admin", "Администрация"),
    ("teacher", "Преподаватель"),
    ("tech", "Техподдержка"),
]


def _channel_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=lab, callback_data=f"mail:ch:{cid}")] for cid, lab in CHANNELS]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mail:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _subject_kb(channel: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=p["label"][:40], callback_data=f"mail:sub:{p['id']}")]
        for p in mail_subj.presets_for(channel)
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mail:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _files_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить", callback_data="mail:send")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mail:cancel")],
    ])


async def _tickets_on(user: User) -> bool:
    group = user.group_name if group_exists(user.group_name) else default_group_for(user)
    async with AsyncSessionLocal() as db:
        return await feature_enabled(db, "tickets", group or "all")


@router.message(Command("mail"))
@router.message(F.text.func(lambda t: (t or "").strip().lower() in ("почта", "письмо", "/почта")))
@router.callback_query(F.data == "mail")
async def mail_start(event: types.Message | types.CallbackQuery, state: FSMContext, user: User | None = None):
    msg = event.message if isinstance(event, types.CallbackQuery) else event
    if not user:
        if isinstance(event, types.CallbackQuery):
            await event.answer("Сначала /start", show_alert=True)
        else:
            await msg.answer("Сначала /start")
        return
    if not await _tickets_on(user):
        text = "Почта выключена для вашей группы."
        if isinstance(event, types.CallbackQuery):
            await event.answer(text, show_alert=True)
        else:
            await msg.answer(text)
        return
    await state.clear()
    await state.set_state(MailSG.channel)
    await msg.answer("✉️ <b>Новое письмо</b>\nКому отправить?", reply_markup=_channel_kb())
    if isinstance(event, types.CallbackQuery):
        await event.answer()


@router.callback_query(F.data == "mail:cancel")
async def mail_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer("Письмо отменено.")
    await call.answer()


@router.callback_query(MailSG.channel, F.data.startswith("mail:ch:"))
async def mail_channel(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    ch = call.data.removeprefix("mail:ch:")
    await state.update_data(mail_channel=ch, mail_files=[], mail_teacher_ids=[])
    if ch in ("teacher", "admin"):
        await state.set_state(MailSG.recipients)
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            if ch == "teacher":
                rows = (await db.execute(
                    select(User).where(User.role == "teacher").order_by(User.full_name).limit(30)
                )).scalars().all()
            else:
                rows = (await db.execute(
                    select(User).where(User.role.in_(("admin", "uch_otdel", "director"))).order_by(User.full_name).limit(20)
                )).scalars().all()
        if not rows:
            await call.message.answer("Список адресатов пуст. Используйте Mini App.")
            await state.clear()
            await call.answer()
            return
        kb_rows = []
        for u in rows:
            short = " ".join((u.full_name or "").split()[:2]) or f"#{u.id}"
            kb_rows.append([InlineKeyboardButton(text=short[:40], callback_data=f"mail:to:{u.id}")])
        if ch == "teacher":
            kb_rows.append([InlineKeyboardButton(text="✅ Готово", callback_data="mail:to:done")])
        kb_rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mail:cancel")])
        await call.message.answer(
            "Выберите адресата:" + (" (можно несколько, затем «Готово»)" if ch == "teacher" else ""),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
        )
        await call.answer()
        return

    await state.set_state(MailSG.subject)
    await call.message.answer("Тема вопроса:", reply_markup=_subject_kb(ch))
    await call.answer()


@router.callback_query(MailSG.recipients, F.data.startswith("mail:to:"))
async def mail_pick_to(call: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    ch = data.get("mail_channel")
    raw = call.data.removeprefix("mail:to:")
    ids = list(data.get("mail_teacher_ids") or [])
    if raw == "done":
        if not ids:
            await call.answer("Выберите хотя бы одного", show_alert=True)
            return
        await state.set_state(MailSG.subject)
        await call.message.answer("Тема вопроса:", reply_markup=_subject_kb(ch))
        await call.answer()
        return
    try:
        uid = int(raw)
    except ValueError:
        await call.answer()
        return
    if ch == "admin":
        await state.update_data(mail_teacher_ids=[uid])
        await state.set_state(MailSG.subject)
        await call.message.answer("Тема вопроса:", reply_markup=_subject_kb(ch))
        await call.answer()
        return
    if uid in ids:
        ids = [x for x in ids if x != uid]
    else:
        ids.append(uid)
    await state.update_data(mail_teacher_ids=ids)
    await call.answer(f"Выбрано: {len(ids)}")


@router.callback_query(MailSG.subject, F.data.startswith("mail:sub:"))
async def mail_subject(call: types.CallbackQuery, state: FSMContext):
    sid = call.data.removeprefix("mail:sub:")
    await state.update_data(mail_subject_id=sid)
    if sid == "other":
        await state.set_state(MailSG.subject_custom)
        await call.message.answer("Введите свою тему текстом:")
        await call.answer()
        return
    await state.set_state(MailSG.body)
    await call.message.answer("Напишите текст письма:")
    await call.answer()


@router.message(MailSG.subject_custom, F.text & ~F.text.startswith("/"))
async def mail_subject_custom(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()[:150]
    if not text:
        await message.answer("Пустая тема — ещё раз:")
        return
    await state.update_data(mail_subject=text, mail_subject_id="other")
    await state.set_state(MailSG.body)
    await message.answer("Напишите текст письма:")


@router.message(MailSG.body, F.text & ~F.text.startswith("/"))
async def mail_body(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пустой текст — ещё раз:")
        return
    await state.update_data(mail_body=text, mail_files=[])
    await state.set_state(MailSG.files)
    await message.answer(
        "📎 Пришлите файлы (по одному) или нажмите «Отправить».",
        reply_markup=_files_kb(),
    )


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
    await message.answer(f"Добавлено ({len(files)}). Ещё файл или «Отправить».", reply_markup=_files_kb())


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
            )
        except (PermissionError, ValueError, RuntimeError) as e:
            await call.answer(str(e), show_alert=True)
            return
    await state.clear()
    await call.message.answer(
        f"✅ Письмо №{result['number']} отправлено "
        f"({su.esc(result['subject'])})."
    )
    await call.answer()
