"""Рассылка для преподавателя вне IsAdmin (tch:bc → группа → BcSG)."""
from __future__ import annotations

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.core.groups import teacher_group_names, visible_groups, group_exists
from app.models.models import User
from app.bot.handlers.broadcast_fsm import can_bc, prompt_text_or_template

router = Router(name="teacher-broadcast")


def _teacher_groups_kb(groups: list[str]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=g, callback_data=f"tch:bcg:{g}")] for g in groups[:40]]
    rows.append([InlineKeyboardButton(text="« Меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _teacher_groups(user: User) -> list[str]:
    groups = list(dict.fromkeys([*(teacher_group_names(user) or []), *(visible_groups(user) or [])]))
    groups = [g for g in groups if group_exists(g)]
    if not groups and user.group_name and group_exists(user.group_name):
        groups = [user.group_name]
    return groups


@router.callback_query(F.data == "tch:bc")
async def tch_bc_root(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    if not user or (user.role or "") not in (
        "teacher", "curator", "admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta",
    ):
        await call.answer("Недостаточно прав", show_alert=True)
        return
    groups = _teacher_groups(user)
    if not groups:
        await call.answer("Нет доступных групп", show_alert=True)
        return
    if len(groups) == 1:
        await state.update_data(bc_group=groups[0], bc_files=[])
        await prompt_text_or_template(call.message, state)
        await call.answer()
        return
    await call.message.answer(
        "📣 <b>Рассылка — группа:</b>",
        reply_markup=_teacher_groups_kb(groups),
    )
    await call.answer()


@router.callback_query(F.data.startswith("tch:bcg:"))
async def tch_bc_group(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    group = call.data.removeprefix("tch:bcg:")
    tg_id = call.from_user.id if call.from_user else 0
    if not await can_bc(user, tg_id, group):
        await call.answer("Нет доступа к этой группе", show_alert=True)
        return
    await state.update_data(bc_group=group, bc_files=[])
    await prompt_text_or_template(call.message, state)
    await call.answer()
