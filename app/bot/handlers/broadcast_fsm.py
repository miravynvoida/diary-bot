"""FSM рассылки (текст/файлы/шаблоны) — без IsAdmin; проверка прав внутри."""
from __future__ import annotations

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select

from app.core.config import ADMIN_IDS
from app.core.groups import group_exists
from app.core.database import AsyncSessionLocal
from app.models.models import User
from app.bot.states import BcSG
from app.services import schedule_utils as su
from app.services import broadcast as bc_svc

router = Router(name="broadcast-fsm")


def bc_files_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить", callback_data="adm:bc:send")],
        [InlineKeyboardButton(text="💾 Сохранить как шаблон", callback_data="adm:bc:savetpl")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="adm:bc:cancel")],
    ])


def templates_kb(items: list[dict]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"📄 {it.get('title') or it.get('id')}"[:40], callback_data=f"adm:bc:tpl:{it['id']}")]
        for it in items[:12]
        if it.get("id")
    ]
    rows.append([InlineKeyboardButton(text="✍️ Свой текст", callback_data="adm:bc:custom")])
    rows.append([InlineKeyboardButton(text="« Назад", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def can_bc(user: User | None, tg_id: int, group: str) -> bool:
    if not group_exists(group):
        return False
    if tg_id in ADMIN_IDS:
        return True
    if not user:
        return False
    async with AsyncSessionLocal() as session:
        return await bc_svc.can_broadcast_to(session, user, group)


async def prompt_text_or_template(message: types.Message, state: FSMContext):
    async with AsyncSessionLocal() as session:
        templates = [t for t in await bc_svc.load_templates(session) if t.get("kind") != "poll"]
    data = await state.get_data()
    group = data.get("bc_group") or "?"
    await state.set_state(BcSG.text)
    if templates:
        await message.answer(
            f"📣 Группа <b>{su.esc(group)}</b>\nВыбери шаблон или введи свой текст:",
            reply_markup=templates_kb(templates),
        )
    else:
        await message.answer(
            f"✍️ Текст рассылки для <b>{su.esc(group)}</b> (HTML):\n"
            f"После текста можно прислать файлы.\n/cancel — отмена."
        )


@router.callback_query(F.data.startswith("adm:bc:tpl:"))
async def cb_bc_tpl(call: types.CallbackQuery, state: FSMContext):
    tid = call.data.removeprefix("adm:bc:tpl:")
    async with AsyncSessionLocal() as session:
        items = await bc_svc.load_templates(session)
    row = next((t for t in items if t.get("id") == tid), None)
    if not row:
        await call.answer("Шаблон не найден", show_alert=True)
        return
    await state.update_data(bc_text=row.get("body") or "")
    await state.set_state(BcSG.files)
    await call.message.answer(
        f"📄 Шаблон «{su.esc(row.get('title') or '')}»:\n\n{row.get('body') or ''}\n\n"
        f"Пришли фото/документы или нажми «Отправить».",
        reply_markup=bc_files_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "adm:bc:custom")
async def cb_bc_custom(call: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    group = data.get("bc_group") or "?"
    await state.set_state(BcSG.text)
    await call.message.answer(
        f"✍️ Текст рассылки для <b>{su.esc(group)}</b> (HTML):\n/cancel — отмена."
    )
    await call.answer()


@router.message(BcSG.text, F.text & ~F.text.startswith("/"))
async def fsm_bc_text(message: types.Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пустой текст — пришли ещё раз или /cancel.")
        return
    await state.update_data(bc_text=text, bc_files=[])
    await state.set_state(BcSG.files)
    await message.answer(
        "📎 Пришли фото или документы (по одному), затем «Отправить».\n"
        "Или сразу отправь без файлов.",
        reply_markup=bc_files_kb(),
    )


@router.message(BcSG.files, F.photo | F.document | F.video | F.audio | F.animation)
async def fsm_bc_media(message: types.Message, state: FSMContext):
    data = await state.get_data()
    files = list(data.get("bc_files") or [])
    item = None
    if message.photo:
        ph = message.photo[-1]
        item = {"type": "photo", "file_id": ph.file_id, "name": "photo.jpg"}
    elif message.document:
        d = message.document
        item = {"type": "document", "file_id": d.file_id, "name": d.file_name or "file", "mime": d.mime_type}
    elif message.video:
        v = message.video
        item = {"type": "video", "file_id": v.file_id, "name": v.file_name or "video.mp4"}
    elif message.audio:
        a = message.audio
        item = {"type": "audio", "file_id": a.file_id, "name": a.file_name or "audio"}
    elif message.animation:
        a = message.animation
        item = {"type": "animation", "file_id": a.file_id, "name": a.file_name or "gif"}
    if not item:
        return
    files.append(item)
    await state.update_data(bc_files=files)
    await message.answer(f"Добавлено ({len(files)}). Ещё файл или «Отправить».", reply_markup=bc_files_kb())


@router.callback_query(F.data == "adm:bc:savetpl")
async def cb_bc_save_tpl(call: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    text = (data.get("bc_text") or "").strip()
    if not text:
        await call.answer("Нет текста", show_alert=True)
        return
    title = text[:40].replace("\n", " ")
    async with AsyncSessionLocal() as session:
        await bc_svc.upsert_template(session, title=title, body=text, kind="broadcast")
        await session.commit()
    await call.answer("Шаблон сохранён", show_alert=True)


@router.callback_query(F.data == "adm:bc:cancel")
async def cb_bc_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer("Рассылка отменена.")
    await call.answer()


@router.callback_query(F.data == "adm:bc:send")
async def cb_bc_send(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    group = data.get("bc_group")
    text = (data.get("bc_text") or "").strip()
    files = data.get("bc_files") or []
    tg_id = call.from_user.id if call.from_user else 0
    if not group or not await can_bc(user, tg_id, group):
        await call.answer("Нет доступа", show_alert=True)
        await state.clear()
        return
    if not text and not files:
        await call.answer("Пустая рассылка", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        actor = user
        if not actor and tg_id in ADMIN_IDS:
            actor = (await session.execute(select(User).where(User.tg_id == tg_id))).scalar_one_or_none()
        if not actor:
            await call.answer("Пользователь не найден", show_alert=True)
            return
        try:
            result = await bc_svc.send_group_broadcast(
                session, actor=actor, group=group, text=text, files=files or None,
            )
        except (PermissionError, ValueError) as e:
            await call.answer(str(e), show_alert=True)
            return

    await state.clear()
    await call.message.answer(
        f"📣 Готово. Отправлено: <b>{result['sent']}</b> из {result['total']} "
        f"(группа {su.esc(result['group'])})."
    )
    await call.answer()
