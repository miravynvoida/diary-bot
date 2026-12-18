import json

from aiogram import Router, types, F
from aiogram.filters import Command
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, SubjectMaterial
from app.bot.keyboards import tb_menu_kb, tb_list_kb, tb_detail_kb
from app.bot.ui import show
from app.services import schedule_utils as su
from app.services.tg_files import send_files, parse_files

router = Router()


@router.callback_query(F.data == "tb")
@router.message(Command("materials", "textbooks"))
async def cb_tb_menu(event: types.Message | types.CallbackQuery, user: User | None = None):
    """Меню материалов по предметам (единый каталог для всех)."""
    is_call = isinstance(event, types.CallbackQuery)
    if user is None:
        if is_call:
            await event.answer("Сначала /start", show_alert=True)
        else:
            await event.answer("Сначала введи /start для авторизации.")
        return

    async with AsyncSessionLocal() as session:
        mats = (await session.execute(
            select(SubjectMaterial, Subject)
            .join(Subject, SubjectMaterial.subject_id == Subject.id)
            .order_by(Subject.name)
        )).all()

    by_subject: dict[int, tuple[str, list]] = {}
    for mat, subj in mats:
        by_subject.setdefault(subj.id, (f"{su.esc(subj.emoji)} {su.esc(subj.name)}", []))[1].append(mat)

    subjects = [(sid, label) for sid, (label, _) in by_subject.items()]
    if not subjects:
        text = "📚 В электронной библиотеке пока нет учебников."
        kb = tb_menu_kb([])
    else:
        text = "📖 <b>Электронная библиотека</b>\nВыбери предмет:"
        kb = tb_menu_kb(subjects)

    await show(event, text, reply_markup=kb)


@router.callback_query(F.data.startswith("tb:send:"))
async def cb_tb_send(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        mat_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        mat = await session.get(SubjectMaterial, mat_id)
    if not mat:
        await call.answer("Файлы не приложены", show_alert=True)
        return
    files_json = mat.files
    if not parse_files(files_json):
        if mat.storage_file_id:
            files_json = json.dumps([{
                "type": "document",
                "name": mat.title,
                "storage_id": mat.storage_file_id,
                "file_id": mat.file_id,
            }], ensure_ascii=False)
        elif mat.file_id:
            files_json = json.dumps([{
                "type": "document",
                "name": mat.title,
                "file_id": mat.file_id,
            }], ensure_ascii=False)
        else:
            await call.answer("Файлы не приложены", show_alert=True)
            return
    sent = await send_files(call.bot, call.message.chat.id, files_json)
    await call.answer("Отправляю…" if sent else "Файл недоступен", show_alert=not sent)


@router.callback_query(F.data.startswith("tb:v:"))
async def cb_tb_view(call: types.CallbackQuery, user: User | None = None):
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        mat_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            select(SubjectMaterial, Subject).join(Subject, SubjectMaterial.subject_id == Subject.id).where(SubjectMaterial.id == mat_id)
        )).first()
    if not row:
        await call.answer("Не найдено", show_alert=True)
        return
    mat, subj = row
    lines = [f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>", f"📘 <b>{su.esc(mat.title)}</b>"]
    author = (getattr(mat, "author_name", None) or "").strip()
    if author:
        lines.append(f"✍️ {su.esc(author)}")
    if mat.description:
        lines.append(su.esc(mat.description))
    if mat.url:
        lines.append(f"🔗 {mat.url}")
    has_files = bool(mat.file_id or mat.storage_file_id or parse_files(mat.files))
    if has_files:
        lines.append("📎 Файл приложен — кнопка ниже отправит его в чат.")
    kb = tb_detail_kb(subj.id, has_files, mat.id)
    await show(call, "\n".join(lines), reply_markup=kb)


@router.callback_query(F.data.startswith("tb:"))
async def cb_tb_subject(call: types.CallbackQuery, user: User | None = None):
    """Generic: список материалов предмета — ПОСЛЕ точных tb:v:/tb:send:."""
    if user is None:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        subject_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer()
        return
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        mats = (await session.execute(
            select(SubjectMaterial).where(SubjectMaterial.subject_id == subject_id)
        )).scalars().all()
    if not subj:
        await call.answer("Не найдено", show_alert=True)
        return
    if not mats:
        await show(call, f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nМатериалов пока нет.")
        return
    items = [(m.id, m.title[:50]) for m in mats]
    await show(
        call,
        f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nВыбери материал:",
        reply_markup=tb_list_kb(subject_id, items),
    )
