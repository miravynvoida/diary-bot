"""Админ: расписание — просмотр дня по группе, навигация, ссылки на Mini App конструктор."""
from datetime import timedelta

import io
import logging

from aiogram import Router, types, F
from aiogram.fsm.context import FSMContext
from aiogram.types import WebAppInfo, InlineKeyboardButton, InlineKeyboardMarkup

from aiogram import Bot
from app.core.config import WEBAPP_URL, ADMIN_IDS
from app.core.database import AsyncSessionLocal
from app.core.groups import can_access_scope, group_exists
from app.models.models import User
from app.bot.keyboards import admin_groups_kb, day_nav_kb
from app.bot.states import SchImpSG
from app.services import schedule_import as imp
from app.services import schedule_utils as su
from app.services.schedule_utils import get_day_lessons, lessons_dicts, day_view_html

router = Router(name="admin-schedule")
logger = logging.getLogger(__name__)


@router.callback_query(F.data == "adm:sch")
async def cb_sch_root(call: types.CallbackQuery, user: User | None = None):
    is_admin = (user and user.role in ("admin", "uch_otdel", "director", "founder")) or (call.from_user.id in ADMIN_IDS)
    if is_admin:
        await call.message.answer("📅 <b>Расписание — группа:</b>", reply_markup=admin_groups_kb("adm:schg:"))
        await call.answer()
        return
    if not user:
        await call.answer("Ошибка: пользователь не найден в базе.", show_alert=True)
        return
    group = user.group_name

    await _show_day(call, group, su.today_iso())


@router.callback_query(F.data.startswith("adm:schg:"))
async def cb_sch_group(call: types.CallbackQuery):
    group = call.data.removeprefix("adm:schg:")
    await _show_day(call, group, su.today_iso())


async def _show_day(call: types.CallbackQuery, group: str, day_iso: str):
    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day_iso, group))
    text = day_view_html(day_iso, lessons, su.now(), group, with_statuses=True)
    d = su.parse_iso(day_iso)
    kb = day_nav_kb(day_iso, su.iso(d - timedelta(days=1)), su.iso(d + timedelta(days=1)))
    from app.bot.keyboards import webapp_https
    from app.bot.ui import show

    if webapp_https():
        kb.inline_keyboard.insert(-1, [types.InlineKeyboardButton(
            text="🛠 Редактировать сетку недели",
            web_app=WebAppInfo(url=f"{WEBAPP_URL}/admin?tab=schedule&group={group}"),
        )])
    kb.inline_keyboard.insert(-1, [InlineKeyboardButton(
        text="📥 Импорт расписания (фото / JSON)", callback_data=f"adm:schi:{group}")])
    await show(call, text, reply_markup=kb)


@router.callback_query(F.data.startswith("adm:schd:"))
async def cb_sch_day(call: types.CallbackQuery, user: User | None = None):
    """adm:schd:{group}:{iso} — навигация по дням из day_nav_kb (префикс sch: заменён)."""
    parts = call.data.split(":")
    if len(parts) != 3:
        # это студенческая навигация sch:d: — не наша
        await call.answer()
        return
    _, group, day_iso = parts
    await _show_day(call, group, day_iso)


# --- Импорт расписания группы из фото / JSON -------------------------------------------------------------

_DAY_ORDER = imp.DAYS
_PARITY_MARK = {"odd": " [нечёт.]", "even": " [чёт.]", "both": ""}


def _cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✖ Отмена", callback_data="schi:cancel")]])


def _preview_html(group: str, result: imp.ImportResult) -> str:
    lines = [f"📥 <b>Расписание для группы {su.esc(group)}</b> (только эта группа)\n"]
    for day in _DAY_ORDER:
        items = [p for p in result.pairs if p["day"] == day]
        if not items:
            continue
        lines.append(f"<b>{day}</b>")
        for p in items:
            warn = " ⚠️" if p.get("uncertain") or not p.get("known_subject") else ""
            extra = ", ".join(x for x in (p["lesson_type"], p["room"]) if x)
            lines.append(f"  {p['pair_number']}. {su.esc(p['subject_name'])}"
                         f"{' (' + su.esc(extra) + ')' if extra else ''}{_PARITY_MARK[p['week_parity']]}{warn}")
    if result.unknown_subjects:
        lines.append("\n⚠️ Нет в списке дисциплин группы: " + su.esc(", ".join(result.unknown_subjects)))
    if result.warnings:
        lines.append("\n" + "\n".join("• " + su.esc(w) for w in result.warnings[:8]))
    text = "\n".join(lines)
    return text[:3600] + ("…" if len(text) > 3600 else "")


@router.callback_query(F.data.startswith("adm:schi:"))
async def cb_import_start(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    group = call.data.removeprefix("adm:schi:")
    allowed = group_exists(group) and (call.from_user.id in ADMIN_IDS or (user is not None and can_access_scope(user, group)))
    if not allowed:
        await call.answer("Нет доступа к этой группе", show_alert=True)
        return
    await state.clear()
    await state.set_state(SchImpSG.wait)
    await state.update_data(group=group)
    ai = "Пришлите <b>фото</b> расписания — распознаю и покажу разбор." if imp.ai_available() else \
        "Распознавание фото сейчас не настроено — пришлите <b>JSON</b>."
    await call.message.answer(
        f"📥 <b>Импорт расписания — {su.esc(group)}</b>\n\n{ai}\n"
        "Можно прислать готовый JSON текстом или файлом (<code>{\"pairs\": [{\"day\": \"ПН\", \"pair_number\": 1, "
        "\"subject_name\": \"Математика\", \"lesson_type\": \"пр.\", \"room\": \"415\", \"teacher\": \"\", "
        "\"week_parity\": \"both\"}]}</code>).\n"
        "Расписание запишется только в эту группу; другие группы и поток не затрагиваются.",
        reply_markup=_cancel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "schi:cancel")
async def cb_import_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer("Импорт отменён.")
    await call.answer()


async def _download(bot: Bot, file_id: str, limit: int = 15 * 1024 * 1024) -> bytes:
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf)
    data = buf.getvalue()
    if len(data) > limit:
        raise ValueError("Файл слишком большой")
    return data


@router.message(SchImpSG.wait)
async def msg_import_source(message: types.Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    group = data.get("group")
    if not group or not group_exists(group):
        await state.clear()
        await message.answer("Группа не выбрана, начните заново.")
        return
    if message.text and message.text.strip().lower() in ("/cancel", "отмена"):
        await state.clear()
        await message.answer("Импорт отменён.")
        return

    source: object | None = None
    image: tuple[bytes, str | None] | None = None
    try:
        if message.photo:
            image = (await _download(bot, message.photo[-1].file_id), "image/jpeg")
        elif message.document:
            doc = message.document
            raw = await _download(bot, doc.file_id)
            if (doc.mime_type or "").startswith("image/"):
                image = (raw, doc.mime_type)
            else:
                source = raw.decode("utf-8-sig")
        elif message.text:
            source = message.text
        else:
            await message.answer("Пришлите фото или JSON.", reply_markup=_cancel_kb())
            return
    except (ValueError, UnicodeDecodeError):
        await message.answer("Не удалось прочитать файл: нужен JPG/PNG или текстовый JSON до 15 МБ.", reply_markup=_cancel_kb())
        return
    except Exception:
        logger.exception("schedule import: download failed")
        await message.answer("Не получилось скачать файл, попробуйте ещё раз.", reply_markup=_cancel_kb())
        return

    wait_msg = await message.answer("⏳ Распознаю…") if image else None
    try:
        async with AsyncSessionLocal() as session:
            if image:
                result, _model = await imp.scan_photo(session, group, image[0], image[1])
            else:
                known, teachers = await imp.group_subject_info(session, group)
                result = imp.normalize_import(source, known, teachers)
    except imp.ImportUnavailable as e:
        await message.answer(f"⚠️ {su.esc(str(e))}", reply_markup=_cancel_kb())
        return
    except (ValueError, TypeError) as e:
        await message.answer(f"⚠️ Не удалось разобрать расписание: {su.esc(str(e))}\nИсправьте и пришлите ещё раз.",
                             reply_markup=_cancel_kb())
        return
    except Exception:
        logger.exception("schedule import failed")
        await message.answer("⚠️ Ошибка распознавания, попробуйте позже или пришлите JSON.", reply_markup=_cancel_kb())
        return
    finally:
        if wait_msg:
            try:
                await wait_msg.delete()
            except Exception:
                pass

    await state.set_state(SchImpSG.confirm)
    await state.update_data(pairs=result.pairs)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Заменить расписание (все недели)", callback_data="schi:ok:replace")],
        [InlineKeyboardButton(text="➕ Добавить к существующему", callback_data="schi:ok:merge")],
        [InlineKeyboardButton(text="✖ Отмена", callback_data="schi:cancel")],
    ])
    await message.answer(_preview_html(group, result) + "\n\n<i>Проверьте и подтвердите. Точечные замены на даты не затрагиваются.</i>",
                         reply_markup=kb)


@router.callback_query(SchImpSG.confirm, F.data.startswith("schi:ok:"))
async def cb_import_confirm(call: types.CallbackQuery, state: FSMContext, user: User | None = None):
    data = await state.get_data()
    group, pairs = data.get("group"), data.get("pairs")
    if not group or not pairs or not group_exists(group):
        await state.clear()
        await call.answer("Сессия истекла, начните заново", show_alert=True)
        return
    if user is not None and not can_access_scope(user, group) and call.from_user.id not in ADMIN_IDS:
        await state.clear()
        await call.answer("Нет доступа к этой группе", show_alert=True)
        return
    replace = call.data.endswith(":replace")
    try:
        async with AsyncSessionLocal() as session:
            known, teachers = await imp.group_subject_info(session, group)
            result = imp.normalize_import(pairs, known, teachers)
            outcome = await imp.apply_import(session, group, result.pairs, "all", replace)
    except Exception:
        logger.exception("schedule import commit failed")
        await call.answer("Не удалось записать расписание", show_alert=True)
        return
    await state.clear()
    await call.message.answer(
        f"✅ Расписание группы <b>{su.esc(group)}</b> обновлено: {outcome['created']} занятий"
        f"{', пропущено занятых: ' + str(outcome['skipped']) if outcome['skipped'] else ''}.")
    await call.answer()
