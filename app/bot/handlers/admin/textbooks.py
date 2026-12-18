"""Управление учебниками/материалами (админ)."""
import json

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func

from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, SubjectMaterial
from app.bot.keyboards import admin_back_kb
from app.bot.states import TbEdSG, TbNewSG
from app.services import schedule_utils as su
from app.services.tg_files import parse_files

router = Router(name="admin-textbooks")


def _material_html(mat: SubjectMaterial, subj: Subject) -> str:
    files = parse_files(mat.files)
    lines = [f"📖 {subj.emoji} <b>{su.esc(subj.name)}</b>", "", f"🏷 <b>{su.esc(mat.title)}</b>"]
    if mat.description:
        lines.append(f"📝 {su.esc(mat.description)}")
    if mat.url:
        lines.append(f"🔗 {su.esc(mat.url)}")
    lines.append(f"📎 Файлов: {len(files)}")
    if mat.is_vip_only:
        lines.append("👑 Только для VIP")
    return "\n".join(lines)


def _material_kb(mat: SubjectMaterial, subject_id: int) -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="✏️ Название", callback_data=f"adm:tb:f:{mat.id}:title"),
            types.InlineKeyboardButton(text="📝 Описание", callback_data=f"adm:tb:f:{mat.id}:desc"),
        ],
        [
            types.InlineKeyboardButton(text="🔗 Ссылка", callback_data=f"adm:tb:f:{mat.id}:url"),
            types.InlineKeyboardButton(text="👑 VIP", callback_data=f"adm:tb:f:{mat.id}:vip"),
        ],
        [
            types.InlineKeyboardButton(text="📎 Файлы", callback_data=f"adm:tb:fl:{mat.id}"),
            types.InlineKeyboardButton(text="🗑 Удалить", callback_data=f"adm:tb:delc:{mat.id}"),
        ],
        [types.InlineKeyboardButton(text="◀ К списку", callback_data=f"adm:tbd:{subject_id}")],
    ])


@router.callback_query(F.data == "adm:tb")
async def cb_tb_menu(call: types.CallbackQuery, user: User | None = None):
    async with AsyncSessionLocal() as session:
        subjects = (await session.execute(
            select(Subject).order_by(Subject.name)
        )).scalars().all()
        
        rows = []
        for s in subjects:
            mats_cnt = (await session.execute(
                select(func.count(SubjectMaterial.id)).where(SubjectMaterial.subject_id == s.id)
            )).scalar() or 0
            icon = "✅" if mats_cnt else "⬜"
            rows.append([types.InlineKeyboardButton(text=f"{icon} {s.emoji} {s.name}", callback_data=f"adm:tbd:{s.id}")])
    
    rows.append([types.InlineKeyboardButton(text="◀ Админ-панель", callback_data="adm")])
    await call.message.answer("📖 <b>Управление материалами</b>\n✅ есть материалы • ⬜ пусто", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:tbd:"))
async def cb_tb_disc_items(call: types.CallbackQuery):
    try:
        subject_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        mats = (await session.execute(
            select(SubjectMaterial).where(SubjectMaterial.subject_id == subject_id)
        )).scalars().all()
    
    rows = [[types.InlineKeyboardButton(text=m.title, callback_data=f"adm:tbi:{m.id}")] for m in mats]
    rows.append([types.InlineKeyboardButton(text="➕ Добавить материал", callback_data=f"adm:tb:new:{subject_id}")])
    rows.append([types.InlineKeyboardButton(text="◀ К дисциплинам", callback_data="adm:tb")])
    
    await call.message.answer(f"📖 Материалы: {subj.emoji} {subj.name}", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:tbi:"))
async def cb_tb_item(call: types.CallbackQuery):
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
        await call.answer("Не найден", show_alert=True)
        return
    
    mat, subj = row
    await call.message.answer(_material_html(mat, subj), reply_markup=_material_kb(mat, subj.id))
    await call.answer()


# --- Добавление материала --------------------------------------------------------

@router.callback_query(F.data.startswith("adm:tb:new:"))
async def cb_tb_new_start(call: types.CallbackQuery, state: FSMContext):
    try:
        subject_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    await state.set_state(TbNewSG.title)
    await state.update_data(subject_id=subject_id, files=[])
    await call.message.edit_text("➕ 1/5 Введите название материала:")
    await call.answer()


@router.message(TbNewSG.title, F.text & ~F.text.startswith("/"))
async def fsm_tb_new_title(message: types.Message, state: FSMContext):
    await state.update_data(title=(message.text or "").strip())
    await state.set_state(TbNewSG.desc)
    await message.answer("2/5 Введите описание или «-»:")


@router.message(TbNewSG.desc, F.text)
async def fsm_tb_new_desc(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    await state.update_data(desc=None if text in ("-", "—") else text)
    await state.set_state(TbNewSG.url)
    await message.answer("3/5 Введите ссылку или «-»:")


@router.message(TbNewSG.url, F.text)
async def fsm_tb_new_url(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    await state.update_data(url=None if text in ("-", "—") else text)
    await state.set_state(TbNewSG.vip)
    await message.answer("4/5 Материал только для VIP? (да/нет):")


@router.message(TbNewSG.vip, F.text)
async def fsm_tb_new_vip(message: types.Message, state: FSMContext):
    text = (message.text or "").strip().lower()
    is_vip = text in ("да", "yes", "y", "+", "1")
    await state.update_data(is_vip=is_vip)
    await state.set_state(TbNewSG.files)
    await message.answer(
        "5/5 📎 Прикрепите файлы по одному сообщению или «✅ Без файлов»:",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="✅ Без файлов", callback_data="atb:nof")],
            [types.InlineKeyboardButton(text="❌ Отмена", callback_data="hwd:cancel")],
        ]),
    )


@router.message(TbNewSG.files, F.document | F.photo | F.video | F.audio | F.animation | F.voice | F.video_note)
async def fsm_tb_new_file(message: types.Message, state: FSMContext, user: User | None = None):
    from app.bot.handlers.admin.homework import store_attachment_from_message
    from app.core.groups import shared_tag_for, DEFAULT_SHARED_TAG

    data = await state.get_data()
    scope = shared_tag_for(user.group_name) if user else DEFAULT_SHARED_TAG
    desc = await store_attachment_from_message(
        message,
        uploaded_by=user.id if user else None,
        group_name=scope or DEFAULT_SHARED_TAG,
    )
    if not desc:
        return

    files = data.get("files") or []
    files.append(desc)
    await state.update_data(files=files)

    await message.answer(
        f"📎 Файл «{su.esc(desc['name'])}» добавлен. Всего: <b>{len(files)}</b>.",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="✅ Готово", callback_data="atb:done")],
            [types.InlineKeyboardButton(text="❌ Отмена", callback_data="hwd:cancel")],
        ]),
    )


@router.callback_query(F.data == "atb:nof")
async def cb_tb_new_finish_none(call: types.CallbackQuery, state: FSMContext):
    await state.update_data(files=[])
    await cb_tb_new_finish(call, state)


@router.callback_query(F.data == "atb:done")
async def cb_tb_new_finish(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    subject_id = data.get("subject_id")
    
    if not subject_id:
        await state.clear()
        await call.answer("Сессия устарела", show_alert=True)
        return
    
    async with AsyncSessionLocal() as session:
        from app.core.groups import shared_tag_for, DEFAULT_SHARED_TAG
        # Библиотека потока: материал виден всем группам (как «весь поток» в Mini App)
        tag = shared_tag_for(user.group_name) if user else None
        session.add(SubjectMaterial(
            subject_id=subject_id,
            title=data.get("title") or "—",
            description=data.get("desc"),
            url=data.get("url"),
            files=json.dumps(data.get("files") or [], ensure_ascii=False),
            is_vip_only=data.get("is_vip", False),
            group_name=tag or DEFAULT_SHARED_TAG,
            uploaded_by=user.id if user else None,
        ))
        await session.commit()
        
        mats = (await session.execute(
            select(SubjectMaterial).where(SubjectMaterial.subject_id == subject_id)
        )).scalars().all()
    
    await state.clear()
    await call.answer("Материал добавлен")
    await cb_tb_disc_items(call)


# --- Редактирование ------------------------------------------------------------

@router.callback_query(F.data.startswith("adm:tb:f:"))
async def cb_tb_edit_field(call: types.CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    try:
        mat_id, field = int(parts[3]), parts[4]
    except (IndexError, ValueError):
        await call.answer()
        return
    
    await state.set_state(TbEdSG.input)
    await state.update_data(mat_id=mat_id, field=field)
    
    prompts = {
        "title": "✏️ Введите новое название:",
        "desc": "✏️ Введите описание (или «-»):",
        "url": "✏️ Введите ссылку (или «-»):",
        "vip": "👑 Только для VIP? (да/нет):",
    }
    await call.message.edit_text(prompts[field])
    await call.answer()


@router.message(TbEdSG.input, F.text & ~F.text.startswith("/"))
async def fsm_tb_edit_input(message: types.Message, state: FSMContext):
    data = await state.get_data()
    mat_id, field = data.get("mat_id"), data.get("field")
    
    async with AsyncSessionLocal() as session:
        mat = await session.get(SubjectMaterial, mat_id)
        if not mat:
            await state.clear()
            await message.answer("⚠️ Не найден.")
            return
        
        text = (message.text or "").strip()
        
        if field == "title":
            mat.title = text
        elif field == "desc":
            mat.description = None if text in ("-", "—") else text
        elif field == "url":
            mat.url = None if text in ("-", "—") else text
        elif field == "vip":
            mat.is_vip_only = text.lower() in ("да", "yes", "y", "+", "1")
        
        await session.commit()
        
        row = (await session.execute(
            select(SubjectMaterial, Subject).join(Subject, SubjectMaterial.subject_id == Subject.id).where(SubjectMaterial.id == mat_id)
        )).first()
    
    await state.clear()
    mat, subj = row
    await message.answer("✅ Сохранено.\n\n" + _material_html(mat, subj), reply_markup=_material_kb(mat, subj.id))


# --- Управление файлами --------------------------------------------------------

@router.callback_query(F.data.startswith("adm:tb:fl:"))
async def cb_tb_files_menu(call: types.CallbackQuery, state: FSMContext):
    try:
        mat_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        mat = await session.get(SubjectMaterial, mat_id)
        if not mat:
            await call.answer("Не найден", show_alert=True)
            return
        
        files = parse_files(mat.files)
    
    await state.set_state(TbEdSG.files)
    await state.update_data(mat_id=mat_id, files=files, fdel=[])
    
    rows = []
    for i, f in enumerate(files):
        rows.append([types.InlineKeyboardButton(text=f"🗑 {f.get('name', 'файл')}", callback_data=f"atbd:{i}")])
    rows.append([types.InlineKeyboardButton(text="➕ Добавить файл", callback_data=f"atbfa:{mat_id}")])
    rows.append([types.InlineKeyboardButton(text="✅ Готово", callback_data=f"atbfw:{mat_id}")])
    rows.append([types.InlineKeyboardButton(text="◀ Отмена", callback_data=f"adm:tbi:{mat_id}")])
    
    await call.message.edit_text("📎 Управление файлами (нажмите для удаления):", reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("atbd:"))
async def cb_tb_file_toggle(call: types.CallbackQuery, state: FSMContext):
    try:
        i = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    data = await state.get_data()
    files = data.get("files") or []
    marked = set(data.get("fdel") or [])
    
    if i >= len(files):
        await call.answer()
        return
    
    if i in marked:
        marked.remove(i)
    else:
        marked.add(i)
    
    await state.update_data(fdel=sorted(marked))
    await call.answer("🗑 Помечен" if i in marked else "↩️ Оставлен")


@router.callback_query(F.data.startswith("atbfa:"))
async def cb_tb_files_add(call: types.CallbackQuery, state: FSMContext):
    try:
        mat_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    await state.set_state(TbEdSG.files)
    await call.message.edit_text("➕ Прикрепите файлы сообщениями, затем «✅ Готово»:")
    await call.answer()


@router.message(TbEdSG.files, F.document | F.photo | F.video | F.audio | F.animation | F.voice | F.video_note)
async def fsm_tb_files_attach(message: types.Message, state: FSMContext, user: User | None = None):
    from app.bot.handlers.admin.homework import store_attachment_from_message
    from app.core.groups import shared_tag_for, DEFAULT_SHARED_TAG

    data = await state.get_data()
    scope = shared_tag_for(user.group_name) if user else DEFAULT_SHARED_TAG
    desc = await store_attachment_from_message(
        message,
        uploaded_by=user.id if user else None,
        group_name=scope or DEFAULT_SHARED_TAG,
    )
    if not desc:
        return

    files = data.get("files") or []
    files.append(desc)
    await state.update_data(files=files)

    await message.answer(f"📎 Файл «{su.esc(desc['name'])}» добавлен. Всего: <b>{len(files)}</b>.")


@router.callback_query(F.data.startswith("atbfw:"))
async def cb_tb_files_apply(call: types.CallbackQuery, state: FSMContext):
    try:
        mat_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    data = await state.get_data()
    files = data.get("files") or []
    marked = set(data.get("fdel") or [])
    files = [f for i, f in enumerate(files) if i not in marked]
    
    async with AsyncSessionLocal() as session:
        mat = await session.get(SubjectMaterial, mat_id)
        if mat:
            mat.files = json.dumps(files, ensure_ascii=False)
            await session.commit()
    
    await state.clear()
    await call.answer("Файлы обновлены")
    await cb_tb_item(call)


# --- Удаление -------------------------------------------------------------------

@router.callback_query(F.data.startswith("adm:tb:delc:"))
async def cb_tb_del_confirm(call: types.CallbackQuery):
    try:
        mat_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    await call.message.edit_text(
        "🗑 Удалить материал?",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"adm:tb:del:{mat_id}")],
            [types.InlineKeyboardButton(text="◀ Отмена", callback_data=f"adm:tbi:{mat_id}")],
        ]),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:tb:del:"))
async def cb_tb_delete(call: types.CallbackQuery):
    try:
        mat_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await call.answer()
        return
    
    async with AsyncSessionLocal() as session:
        mat = await session.get(SubjectMaterial, mat_id)
        if mat:
            await session.delete(mat)
            await session.commit()
    
    await call.answer("Удалён")
    await cb_tb_menu(call)
