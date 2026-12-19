"""Админ: старт рассылки + повторный опрос посещаемости (под IsAdmin)."""
from __future__ import annotations

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from app.core.config import ADMIN_IDS
from app.core.database import AsyncSessionLocal
from app.models.models import User
from app.bot.keyboards import admin_groups_kb
from app.bot.handlers.broadcast_fsm import can_bc, prompt_text_or_template
from app.services import schedule_utils as su
from app.services.schedule_utils import get_day_lessons, lessons_dicts
from app.services.notify import notify_user, attendance_notify_buttons

router = Router(name="admin-broadcast-ask")


@router.callback_query(F.data == "adm:bc")
async def cb_bc_root(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    is_admin = (user and user.role in ("admin", "uch_otdel", "director", "founder")) or (
        call.from_user and call.from_user.id in ADMIN_IDS
    )
    if is_admin:
        await call.message.answer("📣 <b>Рассылка — кому?</b>", reply_markup=admin_groups_kb("adm:bcg:"))
        await call.answer()
        return

    if not user or not user.group_name:
        await call.answer("Ошибка: пользователь не найден в базе.", show_alert=True)
        return

    await state.update_data(bc_group=user.group_name, bc_files=[])
    await prompt_text_or_template(call.message, state)
    await call.answer()


@router.callback_query(F.data.startswith("adm:bcg:"))
async def cb_bc_group(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    group = call.data.removeprefix("adm:bcg:")
    tg_id = call.from_user.id if call.from_user else 0
    if not await can_bc(user, tg_id, group):
        await call.answer("Нет доступа к этой группе", show_alert=True)
        return
    await state.update_data(bc_group=group, bc_files=[])
    await prompt_text_or_template(call.message, state)
    await call.answer()


@router.callback_query(F.data == "adm:nopairs")
async def cb_nopairs_root(call: types.CallbackQuery, user: User | None = None):
    is_admin = (user and user.role in ("admin", "uch_otdel", "director", "founder")) or (
        call.from_user and call.from_user.id in ADMIN_IDS
    )
    if not is_admin:
        await call.answer("Нет доступа", show_alert=True)
        return
    await call.message.answer(
        "📭 <b>Завтра нет пар</b> — выберите группу:",
        reply_markup=admin_groups_kb("adm:nopg:"),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:nopg:"))
async def cb_nopairs_group(call: types.CallbackQuery, user: User | None = None):
    from datetime import timedelta

    group = call.data.removeprefix("adm:nopg:")
    tg_id = call.from_user.id if call.from_user else 0
    if not await can_bc(user, tg_id, group):
        await call.answer("Нет доступа к этой группе", show_alert=True)
        return
    tomorrow = su.iso(su.now().date() + timedelta(days=1))
    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, tomorrow, group))
        if lessons:
            await call.message.answer(
                f"У группы <b>{su.esc(group)}</b> завтра есть пары — рассылку «нет пар» не отправляю."
            )
            await call.answer()
            return
        users = (
            await session.execute(
                select(User).where(
                    User.group_name == group,
                    User.is_blocked.is_(False),
                    User.role.in_(("student", "starosta", "vip", "zam_starosta")),
                )
            )
        ).scalars().all()
    text = (
        f"📭 <b>Завтра, {su.fmt_dmy(tomorrow)}</b>\n"
        f"У группы <b>{su.esc(group)}</b> пар нет."
    )
    sent = 0
    for u in users:
        if u.is_muted:
            continue
        try:
            delivered = await notify_user(u, text)
            if delivered:
                sent += 1
        except Exception:
            pass
    await call.message.answer(f"Готово: сообщение ушло {sent} чел. из группы {su.esc(group)}.")
    await call.answer()


# --- Повторный опрос посещаемости ---------------------------------------------------

@router.callback_query(F.data == "adm:ask")
async def cb_ask_menu(call: types.CallbackQuery, user: User | None = None):
    is_admin = (user and user.role in ("admin", "uch_otdel", "director", "founder")) or (
        call.from_user and call.from_user.id in ADMIN_IDS
    )
    if is_admin:
        await call.message.answer("📋 <b>Повторный опрос — группа:</b>", reply_markup=admin_groups_kb("adm:askg:"))
        await call.answer()
        return

    if not user or not user.group_name:
        await call.answer("Ошибка: пользователь не найден в базе.", show_alert=True)
        return

    await _ask_menu(call, user.group_name)


@router.callback_query(F.data.startswith("adm:askg:"))
async def cb_ask_group(call: types.CallbackQuery, user: User | None = None):
    group = call.data.removeprefix("adm:askg:")
    await _ask_menu(call, group)


async def _ask_menu(call: types.CallbackQuery, group: str):
    day_iso = su.today_iso()
    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day_iso, group))
    if not lessons:
        await call.message.answer(f"📭 В группе {su.esc(group)} сегодня пар нет — опрос не нужен.")
        await call.answer()
        return
    rows = [
        [types.InlineKeyboardButton(text="🌐 Всем опрос заново", callback_data=f"adm:ask:day:{group}")],
    ]
    for ls in lessons:
        rows.append([types.InlineKeyboardButton(
            text=f"❓ «Будете на {ls['pair_number']} паре?» ({ls['subject_name']})",
            callback_data=f"adm:ask:p:{group}:{ls['pair_number']}",
        )])
    rows.append([types.InlineKeyboardButton(text="◀ Панель", callback_data="adm")])
    await call.message.answer(
        f"📋 <b>Повторный опрос посещаемости</b> — {su.esc(group)}, сегодня.\nКому отправить?",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:ask:day:"))
async def cb_ask_day(call: types.CallbackQuery):
    group = call.data.removeprefix("adm:ask:day:")
    day = su.today_iso()
    from app.services.jobs import _push_attendance_ask

    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day, group))
        if not lessons:
            await call.answer("Пар нет", show_alert=True)
            return
        targets = (
            await session.execute(
                select(User).where(User.group_name == group, User.is_blocked.is_(False))
            )
        ).scalars().all()
        sent = 0
        for u in targets:
            if u.is_muted:
                continue
            try:
                await _push_attendance_ask(u, day, lessons, note="📋 <i>Повторный опрос от старосты/админа.</i>")
                sent += 1
            except Exception:
                pass
    await call.message.answer(f"✅ Опрос отправлен: <b>{sent}</b> чел. ({su.esc(group)}).")
    await call.answer()


@router.callback_query(F.data.startswith("adm:ask:p:"))
async def cb_ask_pair(call: types.CallbackQuery):
    parts = call.data.split(":")
    if len(parts) < 5:
        await call.answer("Некорректные данные", show_alert=True)
        return
    group, pair_s = parts[3], parts[4]
    try:
        pair_no = int(pair_s)
    except ValueError:
        await call.answer("Некорректный номер пары", show_alert=True)
        return
    day = su.today_iso()

    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day, group))
        ls = next((x for x in lessons if int(x.get("pair_number") or 0) == pair_no), None)
        if not ls:
            await call.answer("Пара не найдена", show_alert=True)
            return
        targets = (
            await session.execute(
                select(User).where(User.group_name == group, User.is_blocked.is_(False))
            )
        ).scalars().all()
        text = (
            f"❓ <b>Будете на {pair_no} паре?</b>\n"
            f"{su.esc(ls.get('subject_name') or '')} · {ls.get('start_time')}–{ls.get('end_time')}\n"
            f"📋 Повторный опрос ({su.esc(group)})."
        )
        sent = 0
        for u in targets:
            if u.is_muted:
                continue
            try:
                ok = await notify_user(u, text, buttons=attendance_notify_buttons(day))
                if ok:
                    sent += 1
            except Exception:
                pass
    await call.message.answer(f"✅ Вопрос про {pair_no} пару: <b>{sent}</b> чел.")
    await call.answer()
