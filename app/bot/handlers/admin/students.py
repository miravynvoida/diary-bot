"""Админ: студенты — список, карточка, regen code, unlink, mute, добавить, массово + Excel."""
import secrets

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.groups import group_exists, all_group_names
from app.models.models import User
from app.core.seed_data import new_unique_code
from app.bot.keyboards import admin_groups_kb
from app.bot.states import StudNewSG, StudBulkSG
from app.services import schedule_utils as su
from app.services.codes_xlsx import build_codes_xlsx

router = Router(name="admin-students")

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gen_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


def _list_kb(students, group: str = "") -> types.InlineKeyboardMarkup:
    add_cb = f"adm:stu:add:{group}" if group else "adm:stu:add"
    bulk_cb = f"adm:stu:bulk:{group}" if group else "adm:stu:bulk"
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(
            text=f"{'🟢' if s.tg_id else '⚪️'} {s.full_name}", callback_data=f"adm:stu:{s.id}",
        )] for s in students
    ] + [
        [types.InlineKeyboardButton(text="➕ Добавить студента", callback_data=add_cb)],
        [types.InlineKeyboardButton(text="📋 Массово + Excel", callback_data=bulk_cb)],
        [types.InlineKeyboardButton(text="◀ Панель", callback_data="adm")],
    ])


@router.callback_query(F.data == "adm:stu")
async def cb_students_root(call: types.CallbackQuery, user: User | None = None):
    if user.role in ("admin", "uch_otdel", "director", "founder"):
        await call.message.answer("👥 <b>Студенты — выбери группу:</b>", reply_markup=admin_groups_kb("adm:stug:"))
    else:
        await _show_group(call, user.group_name)
    await call.answer()


@router.callback_query(F.data.startswith("adm:stug:"))
async def cb_students_group(call: types.CallbackQuery):
    group = call.data.removeprefix("adm:stug:")
    await _show_group(call, group)


async def _show_group(call: types.CallbackQuery, group: str):
    async with AsyncSessionLocal() as session:
        students = (await session.execute(
            select(User).where(User.group_name == group).order_by(User.full_name)
        )).scalars().all()
    linked = sum(1 for s in students if s.tg_id)
    await call.message.answer(
        f"👥 <b>Группа {su.esc(group)}</b> — {len(students)} чел. (привязано к TG: {linked}):",
        reply_markup=_list_kb(students, group),
    )
    if isinstance(call, types.CallbackQuery):
        await call.answer()


@router.callback_query(F.data == "adm:stu:add")
async def cb_add_student(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    await state.set_state(StudNewSG.fio)
    names = all_group_names()
    group = user.group_name if group_exists(user.group_name) else (names[0] if names else "")
    await state.update_data(new_student_group=group)
    await call.message.answer(f"✍️ Введи ФИО нового студента (группа {group}):\n/cancel — отмена.")
    await call.answer()


@router.callback_query(F.data.startswith("adm:stu:add:"))
async def cb_add_student_to_group(call: types.CallbackQuery, state: FSMContext):
    group = call.data.removeprefix("adm:stu:add:")
    if not group_exists(group):
        await call.answer("Группа не найдена", show_alert=True)
        return
    await state.set_state(StudNewSG.fio)
    await state.update_data(new_student_group=group)
    await call.message.answer(f"✍️ Введи ФИО нового студента (группа {group}):\n/cancel — отмена.")
    await call.answer()


@router.callback_query(F.data == "adm:stu:bulk")
async def cb_bulk_students(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    names = all_group_names()
    group = user.group_name if user and group_exists(user.group_name) else (names[0] if names else "")
    await state.set_state(StudBulkSG.names)
    await state.update_data(bulk_student_group=group)
    await call.message.answer(
        f"📋 <b>Массовое добавление</b> (группа {su.esc(group)})\n"
        "Пришлите список ФИО — <b>по одному на строку</b>.\n"
        "После создания пришлю Excel: ФИО | Логин | Код.\n/cancel — отмена."
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:stu:bulk:"))
async def cb_bulk_students_group(call: types.CallbackQuery, state: FSMContext):
    group = call.data.removeprefix("adm:stu:bulk:")
    if not group_exists(group):
        await call.answer("Группа не найдена", show_alert=True)
        return
    await state.set_state(StudBulkSG.names)
    await state.update_data(bulk_student_group=group)
    await call.message.answer(
        f"📋 <b>Массовое добавление</b> (группа {su.esc(group)})\n"
        "Пришлите список ФИО — <b>по одному на строку</b>.\n"
        "После создания пришлю Excel: ФИО | Логин | Код.\n/cancel — отмена."
    )
    await call.answer()


@router.message(StudNewSG.fio, F.text & ~F.text.startswith("/"))
async def fsm_new_student(message: types.Message, state: FSMContext, user: User | None = None):
    fio = " ".join((message.text or "").split())
    if len(fio.split()) < 2:
        await message.answer("❌ Нужны минимум Фамилия и Имя. Ещё раз:")
        return
    data = await state.get_data()
    group = data.get("new_student_group")
    if not group_exists(group):
        await state.clear()
        await message.answer("❌ Группа не выбрана. Открой список студентов группы и нажми «Добавить».")
        return
    fio_norm = fio.lower().replace("ё", "е")

    async with AsyncSessionLocal() as session:
        dup = (await session.execute(
            select(User.id).where(User.group_name == group, User.fio_norm == fio_norm)
        )).scalars().first()
        if dup:
            await state.clear()
            await message.answer(f"❌ В группе {su.esc(group)} уже есть студент с таким ФИО.")
            return
        from app.core.login_gen import ensure_user_login
        code = await new_unique_code(session)
        u = User(full_name=fio, fio_norm=fio.lower().replace("ё", "е"), code=code, group_name=group)
        session.add(u)
        await session.flush()
        login = await ensure_user_login(session, u)
        await session.commit()
    await state.clear()
    await message.answer(
        f"✅ <b>Студент добавлен:</b> {su.esc(fio)} ({group})\n"
        f"👤 Логин: <code>{su.esc(login)}</code>\n🔑 Код входа: <code>{code}</code>"
    )


@router.message(StudBulkSG.names, F.text & ~F.text.startswith("/"))
async def fsm_bulk_students(message: types.Message, state: FSMContext):
    data = await state.get_data()
    group = data.get("bulk_student_group")
    if not group_exists(group):
        await state.clear()
        await message.answer("❌ Группа не выбрана.")
        return

    names = []
    seen = set()
    for line in (message.text or "").splitlines():
        fio = " ".join(line.split())
        if len(fio.split()) < 2:
            continue
        key = fio.lower().replace("ё", "е")
        if key in seen:
            continue
        seen.add(key)
        names.append(fio)
    if not names:
        await message.answer("❌ Не нашёл ни одного ФИО (нужны Фамилия и Имя, по одному на строку).")
        return

    created: list[dict] = []
    skipped: list[str] = []
    from app.core.login_gen import ensure_user_login

    async with AsyncSessionLocal() as session:
        for fio in names:
            fio_norm = fio.lower().replace("ё", "е")
            dup = (await session.execute(
                select(User.id).where(User.group_name == group, User.fio_norm == fio_norm)
            )).scalars().first()
            if dup:
                skipped.append(fio)
                continue
            code = await new_unique_code(session)
            u = User(full_name=fio, fio_norm=fio_norm, code=code, group_name=group)
            session.add(u)
            await session.flush()
            login = await ensure_user_login(session, u)
            created.append({"full_name": fio, "login": login, "code": code})
        await session.commit()

    await state.clear()
    summary = (
        f"✅ Создано: <b>{len(created)}</b>"
        + (f", пропущено (уже есть): {len(skipped)}" if skipped else "")
        + f"\nГруппа: {su.esc(group)}"
    )
    await message.answer(summary)
    if created:
        content, fname = build_codes_xlsx(created, sheet_title=group, filename=group)
        await message.answer_document(
            BufferedInputFile(content, filename=fname),
            caption="📎 Excel: ФИО | Логин | Код входа",
        )


@router.callback_query(F.data.startswith("adm:stu:"))
async def cb_student_card(call: types.CallbackQuery, user: User | None = None):
    raw = call.data.removeprefix("adm:stu:")
    if raw == "add" or raw.startswith("add:") or raw == "bulk" or raw.startswith("bulk:"):
        await call.answer()
        return
    parts = raw.split(":")
    action = parts[0] if len(parts) > 1 else None
    student_id = int(parts[-1])

    async with AsyncSessionLocal() as session:
        s = await session.get(User, student_id)
        if not s:
            await call.answer("Не найден", show_alert=True)
            return

        if action == "code":
            from app.core.entry_code import reset_entry_code_usage
            for _ in range(20):
                code = gen_code()
                clash = (await session.execute(select(User.id).where(User.code == code))).scalar_one_or_none()
                if not clash:
                    break
            s.code = code
            reset_entry_code_usage(s)
            await session.commit()
            await call.answer(f"Новый код: {code}", show_alert=True)
            return
        if action == "unl":
            s.tg_id = None
            await session.commit()
        elif action == "mut":
            s.is_muted = True
            await session.commit()
        elif action == "unmut":
            s.is_muted = False
            await session.commit()
        elif action == "blk":
            s.is_blocked = True
            await session.commit()
        elif action == "unblk":
            s.is_blocked = False
            await session.commit()
        elif action == "delc":
            await call.message.answer(
                f"🗑 Точно удалить <b>{su.esc(s.full_name)}</b> из базы?Вместе с оценками. Необратимо.",
                reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
                    [types.InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"adm:stu:del:{s.id}")],
                    [types.InlineKeyboardButton(text="◀ Отмена", callback_data=f"adm:stu:{s.id}")],
                ]),
            )
            await call.answer()
            return
        elif action == "del":
            name = s.full_name
            await session.delete(s)
            await session.commit()
            await call.message.answer(f"🗑 {su.esc(name)} удалён.")
            await call.answer()
            return

        await session.refresh(s)
        status = "🟢 привязан" if s.tg_id else "⚪️ не привязан"
        flags = []
        if s.is_muted:
            flags.append("🔇 mute")
        if s.is_blocked:
            flags.append("⛔ блок")
        if s.is_vip:
            flags.append("👑 VIP")
        if s.role != "student":
            flags.append(f"роль: {s.role}")
        text = (
            f"👤 <b>{su.esc(s.full_name)}</b> ({s.group_name})\n"
            f"• TG: {status}" + (f" <code>{s.tg_id}</code>" if s.tg_id else "") + "\n"
            f"🔑 Код входа: <code>{s.code or '—'}</code>\n"
            + (f"• {' • '.join(flags)}\n" if flags else "")
        )
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [
                types.InlineKeyboardButton(text="🔑 Новый код", callback_data=f"adm:stu:code:{s.id}"),
                types.InlineKeyboardButton(text="🔌 Отвязать TG", callback_data=f"adm:stu:unl:{s.id}"),
            ],
            [
                types.InlineKeyboardButton(
                    text="🔇 Снять mute" if s.is_muted else "🔇 Заглушить",
                    callback_data=f"adm:stu:{'unmut' if s.is_muted else 'mut'}:{s.id}",
                ),
                types.InlineKeyboardButton(
                    text="⛔ Разблокировать" if s.is_blocked else "⛔ Заблокировать",
                    callback_data=f"adm:stu:{'unblk' if s.is_blocked else 'blk'}:{s.id}",
                ),
            ],
            [types.InlineKeyboardButton(text="🗑 Удалить", callback_data=f"adm:stu:delc:{s.id}")],
            [types.InlineKeyboardButton(text="◀ К списку", callback_data="adm:stu")],
        ])
        await call.message.answer(text, reply_markup=kb)
        await call.answer()
