"""Админ: массовое добавление преподавателей + Excel с кодами."""
from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.groups import shared_tag_for, group_exists, all_group_names
from app.core.seed_data import new_unique_code
from app.bot.states import TeachBulkSG
from app.models.models import User
from app.services import schedule_utils as su
from app.services.codes_xlsx import build_codes_xlsx

router = Router(name="admin-teachers")


@router.callback_query(F.data == "adm:teach:bulk")
async def cb_bulk_teachers(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    names = all_group_names()
    group = user.group_name if user and group_exists(user.group_name) else (names[0] if names else "")
    tag = shared_tag_for(group) if group else ""
    await state.set_state(TeachBulkSG.names)
    await state.update_data(bulk_teacher_anchor=group, bulk_teacher_tag=tag)
    await call.message.answer(
        "👨‍🏫 <b>Массовое добавление преподавателей</b>\n"
        f"Поток: <code>{su.esc(tag or '—')}</code>\n"
        "Пришлите список ФИО — <b>по одному на строку</b>.\n"
        "После создания пришлю Excel: ФИО | Логин | Код.\n/cancel — отмена."
    )
    await call.answer()


@router.message(TeachBulkSG.names, F.text & ~F.text.startswith("/"))
async def fsm_bulk_teachers(message: types.Message, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    tag = data.get("bulk_teacher_tag") or ""
    anchor = data.get("bulk_teacher_anchor") or ""
    if not tag and anchor:
        tag = shared_tag_for(anchor) or ""
    if not tag:
        await state.clear()
        await message.answer("❌ Не удалось определить поток. Выберите группу в панели и повторите.")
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
    from app.core.roles import fetch_roles, set_roles, normalize_role

    async with AsyncSessionLocal() as session:
        for fio in names:
            fio_norm = fio.lower().replace("ё", "е")
            dup = (await session.execute(
                select(User.id).where(User.group_name == tag, User.fio_norm == fio_norm)
            )).scalars().first()
            if dup:
                skipped.append(fio)
                continue
            code = await new_unique_code(session)
            u = User(
                full_name=fio,
                fio_norm=fio_norm,
                code=code,
                group_name=tag,
                role="teacher",
            )
            session.add(u)
            await session.flush()
            roles = await fetch_roles(session, u.id)
            roles.add("teacher")
            if u.role:
                roles.add(normalize_role(u.role))
            await set_roles(session, u, roles)
            login = await ensure_user_login(session, u)
            created.append({"full_name": fio, "login": login, "code": code})
        await session.commit()

    await state.clear()
    summary = (
        f"✅ Преподавателей создано: <b>{len(created)}</b>"
        + (f", пропущено: {len(skipped)}" if skipped else "")
        + f"\nПоток: {su.esc(tag)}"
    )
    await message.answer(summary)
    if created:
        content, fname = build_codes_xlsx(created, sheet_title="Преподаватели", filename="teachers")
        await message.answer_document(
            BufferedInputFile(content, filename=fname),
            caption="📎 Excel: ФИО | Логин | Код входа",
        )
