"""BETA-панель в боте (подключается в run.py только при BETA_TEST=on): /beta и кнопка «🧪 Beta-панель» в меню.

Доступ — админы, создатели и BETA_TESTERS (`core/beta.is_tester_tg`). Логика — в `services/beta.py` (общая с API).
Callback-префикс: `beta` (панель), `beta:clk:*` (часы), `beta:act:*` (действия), `beta:seed`, `beta:purge`."""
from aiogram import Router, types, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import BaseFilter, Command
from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup, WebAppInfo
from sqlalchemy import select

from app.core import beta as core_beta
from app.core.beta import is_tester_tg
from app.core.config import WEBAPP_URL, BETA_TEST
from app.core.database import AsyncSessionLocal
from app.core.groups import all_group_names
from app.core.identity import is_owner
from app.models.models import User
from app.services import beta as svc
from app.services import schedule_utils as su

router = Router(name="beta")
# Подсказка для админов, если BETA_TEST не включён (иначе /beta молчит и непонятно почему). Отдельный роутер:
# фильтр IsBetaTester на `router` пропустил бы только тестировщиков, а при выключенной бете их нет.
hint_router = Router(name="beta_hint")


class IsBetaTester(BaseFilter):
    async def __call__(self, event: types.TelegramObject) -> bool:
        tg_user = getattr(event, "from_user", None)
        if not tg_user:
            return False
        if is_tester_tg(tg_user.id):
            return True
        async with AsyncSessionLocal() as session:  # роль admin из БД
            u = (await session.execute(select(User).where(User.tg_id == tg_user.id))).scalar_one_or_none()
            return bool(u and is_tester_tg(tg_user.id, u.role))


router.message.filter(IsBetaTester())
router.callback_query.filter(IsBetaTester())


def _kb(tg_id: int, as_user: bool = False) -> InlineKeyboardMarkup:
    from app.bot.keyboards import diary_open_button

    rows = [
        [Btn(text="⏪ −1 ч", callback_data="beta:clk:m-60"), Btn(text="⏩ +1 ч", callback_data="beta:clk:m60"),
         Btn(text="⏩ +1 день", callback_data="beta:clk:m1440"), Btn(text="↺ Сброс", callback_data="beta:clk:reset")],
        [Btn(text="🕖 Момент рассылки опроса", callback_data="beta:clk:poll")],
        [Btn(text="🕖 Сегодня 19:00", callback_data="beta:clk:t1900"), Btn(text="🕢 Сегодня 19:30", callback_data="beta:clk:t1930")],
        [Btn(text="📣 Опрос мне", callback_data="beta:act:poll_me"), Btn(text="⏰ Пара мне", callback_data="beta:act:push_pair_me")],
        [Btn(text="📅 Завтра мне", callback_data="beta:act:push_tomorrow_me"), Btn(text="📚 ДЗ мне", callback_data="beta:act:push_hw_me")],
        [Btn(text="⚙️ Запустить тик (всем!)", callback_data="beta:act:run_tick")],
        [Btn(text="♻️ Мой опрос", callback_data="beta:act:reset_my_attendance"),
         Btn(text="♻️ Дедуп", callback_data="beta:act:reset_dedup")],
        [Btn(text="🧪 Демо-данные", callback_data="beta:seed"), Btn(text="🗑 Удалить демо", callback_data="beta:purge")],
        [Btn(text="👥 Войти как…", callback_data="beta:as")] + (
            [Btn(text="↩️ Выйти из роли", callback_data="beta:as:off")] if as_user else []),
    ]
    footer = [Btn(text="🔄 Обновить", callback_data="beta")]
    open_btn = diary_open_button(tg_id, text="📱 Mini App")
    if open_btn:
        footer.insert(0, open_btn)
    rows.append(footer)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _panel_text(session, user: User) -> str:
    st = await svc.state(session, user, user.group_name)
    c = st["clock"]
    shift = f"{c['offset_minutes']:+d} мин" if c["shifted"] else "нет"
    lessons = ", ".join(f"{l['pair']}) {su.esc(l['subject'])}" for l in st["today_lessons"]) or "нет пар"
    d = st["demo"]
    as_id = core_beta.impersonated_id(user.id)
    as_line = ""
    if as_id:
        target = await session.get(User, as_id)
        if target:
            as_line = (f"👁 Вы смотрите как: <b>{su.esc(target.full_name)}</b> "
                       f"({target.role}, {su.esc(target.group_name)})\n")
    ver = su.esc(st.get("version_label") or f"V{st.get('version', '?')} · {st.get('build', '?')}")
    return (
        "🧪 <b>BETA-панель</b>\n" + as_line +
        f"<code>{ver}</code>\n"
        f"🕒 Время (МСК): <b>{c['now']}</b>, {c['weekday']} · сдвиг: {shift}\n"
        f"📆 Неделя: {st['study_week']} · группа: {su.esc(st['group'] or '—')} · БД: {st['database']}\n"
        f"📚 Пары сегодня: {lessons}\n"
        f"✋ Мой ответ в опросе: {su.esc(st['my_attendance'] or '—')}\n"
        f"🧪 Демо: ДЗ {d['homework']} · новости {d['announcements']} · пары {d['schedule']}\n"
        "<i>Сдвиг часов влияет на рассылки тестового бота («Тик» шлёт всем, чьё время совпало).</i>"
    )


async def _show(event: types.Message | types.CallbackQuery, user: User, notice: str | None = None):
    async with AsyncSessionLocal() as session:
        db_user = await session.get(User, user.id)
        text = await _panel_text(session, db_user)
    if notice:
        text += f"\n\n▶️ {su.esc(notice)}"
    kb = _kb(user.tg_id, as_user=bool(core_beta.impersonated_id(user.id)))
    if isinstance(event, types.CallbackQuery):
        try:
            await event.message.edit_text(text, reply_markup=kb)
        except TelegramBadRequest:
            pass  # «message is not modified»
    else:
        await event.answer(text, reply_markup=kb)


async def _user(event) -> User | None:
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(User).where(User.tg_id == event.from_user.id))).scalar_one_or_none()


@router.message(Command("beta"))
async def cmd_beta(message: types.Message):
    user = await _user(message)
    if not user:
        await message.answer("Сначала /start — панель привязана к вашему аккаунту.")
        return
    await _show(message, user)


@router.callback_query(F.data == "beta")
async def cb_beta(call: types.CallbackQuery):
    user = await _user(call)
    if not user:
        await call.answer("Сначала /start", show_alert=True)
        return
    await _show(call, user)
    await call.answer()


async def _run(call: types.CallbackQuery, coro_factory):
    """Выполняет действие, показывает результат всплывашкой и обновляет панель."""
    user = await _user(call)
    if not user:
        await call.answer("Сначала /start", show_alert=True)
        return
    try:
        async with AsyncSessionLocal() as session:
            notice = await coro_factory(session, user)
    except svc.BetaError as e:
        await call.answer(str(e)[:190], show_alert=True)
        return
    await call.answer((notice or "Готово")[:190])
    await _show(call, user, notice)


@router.callback_query(F.data.startswith("beta:clk:"))
async def cb_clock(call: types.CallbackQuery):
    arg = call.data.removeprefix("beta:clk:")

    async def go(session, user):
        if arg == "reset":
            await svc.set_clock(session, reset=True)
            return "Часы сброшены на реальное время"
        if arg == "poll":
            c = await svc.clock_to_poll(session, user.group_name)
        elif arg.startswith("t"):
            c = await svc.clock_to_today_at(session, arg[1:])
        elif arg.startswith("m"):
            c = await svc.set_clock(session, shift_minutes=int(arg[1:]))
        else:
            raise svc.BetaError("Неизвестная команда")
        return f"Время теперь {c['now']}"
    await _run(call, go)


@router.callback_query(F.data.startswith("beta:act:"))
async def cb_action(call: types.CallbackQuery):
    action = call.data.removeprefix("beta:act:")
    await _run(call, lambda session, user: svc.run_action(session, user, action))


@router.callback_query(F.data == "beta:seed")
async def cb_seed(call: types.CallbackQuery):
    async def go(session, user):
        r = await svc.seed_demo(session, user, user.group_name)
        d = r["demo"]
        return f"Демо создано для {r['group']}: ДЗ {d['homework']}, новости {d['announcements']}, пары {d['schedule']}"
    await _run(call, go)


@router.callback_query(F.data == "beta:purge")
async def cb_purge(call: types.CallbackQuery):
    async def go(session, user):
        r = await svc.purge_demo(session)
        return "Демо удалено: " + ", ".join(f"{k} {v}" for k, v in r.items() if v) if any(r.values()) else "Демо-данных не было"
    await _run(call, go)


# ───────────────────────────── «Войти как» ─────────────────────────────

PAGE = 12
ROLE_ICON = {"admin": "🛡", "starosta": "⭐", "teacher": "🎓", "vip": "🌟", "student": "👤"}


async def _people(session, kind: str) -> list[User]:
    from app.models.models import UserRole
    from sqlalchemy import or_

    q = select(User).order_by(User.full_name)
    if kind.startswith("g"):
        groups = all_group_names()
        idx = int(kind[1:])
        if idx >= len(groups):
            return []
        q = q.where(
            User.group_name == groups[idx],
            User.role.notin_(("teacher", "curator")),
        )
    elif kind == "st":
        staff = ("starosta", "zam_starosta", "teacher", "curator")
        role_ids = list(
            (await session.execute(select(UserRole.user_id).where(UserRole.role.in_(staff)))).scalars().all()
        )
        q = q.where(or_(User.role.in_(staff), User.id.in_(role_ids or [-1])))
    else:  # ad
        elevated = ("admin", "uch_otdel", "director", "founder")
        role_ids = list(
            (await session.execute(select(UserRole.user_id).where(UserRole.role.in_(elevated)))).scalars().all()
        )
        q = q.where(or_(User.role.in_(elevated), User.id.in_(role_ids or [-1])))
    return list((await session.execute(q)).scalars().all())


@router.callback_query(F.data == "beta:as")
async def cb_as_menu(call: types.CallbackQuery):
    rows = [[Btn(text=f"👤 Студенты {g}", callback_data=f"beta:as:l:g{i}:0")] for i, g in enumerate(all_group_names())]
    rows.append([Btn(text="⭐ Старосты и преподаватели", callback_data="beta:as:l:st:0")])
    rows.append([Btn(text="🛡 Админы / создатель", callback_data="beta:as:l:ad:0")])
    rows.append([Btn(text="◀ Назад", callback_data="beta")])
    try:
        await call.message.edit_text(
            "👥 <b>Войти как…</b>\nВыберите, чьими глазами смотреть бота и Mini App (сразу в обоих). "
            "Любые действия будут выполняться от имени этого человека. Вернуться — «↩️ Выйти из роли».",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("beta:as:l:"))
async def cb_as_list(call: types.CallbackQuery):
    _, _, _, kind, page_s = call.data.split(":")
    page = int(page_s)
    async with AsyncSessionLocal() as session:
        people = await _people(session, kind)
    chunk = people[page * PAGE:(page + 1) * PAGE]
    rows = [[Btn(text=f"{ROLE_ICON.get(u.role, '👤')} {u.full_name}"[:48], callback_data=f"beta:as:u:{u.id}")] for u in chunk]
    nav = []
    if page > 0:
        nav.append(Btn(text="◀", callback_data=f"beta:as:l:{kind}:{page - 1}"))
    if (page + 1) * PAGE < len(people):
        nav.append(Btn(text="▶", callback_data=f"beta:as:l:{kind}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([Btn(text="◀ Назад", callback_data="beta:as")])
    try:
        await call.message.edit_text(f"Выберите человека ({len(people)}):" if people else "Никого не найдено.",
                                     reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("beta:as:u:"))
async def cb_as_pick(call: types.CallbackQuery):
    target_id = int(call.data.rsplit(":", 1)[1])
    real = await _user(call)
    if not real:
        await call.answer("Сначала /start", show_alert=True)
        return
    async with AsyncSessionLocal() as session:
        target = await session.get(User, target_id)
        if not target:
            await call.answer("Пользователь не найден", show_alert=True)
            return
        core_beta.set_impersonation(real.id, target.id)
        await call.answer(f"Теперь вы: {target.full_name}"[:190])
        from app.bot.handlers.menu import render_main_menu
        await render_main_menu(call.message, target, session)


@router.callback_query(F.data == "beta:as:off")
async def cb_as_off(call: types.CallbackQuery):
    real = await _user(call)
    if not real:
        await call.answer("Сначала /start", show_alert=True)
        return
    core_beta.set_impersonation(real.id, None)
    await call.answer("Вы снова вы")
    await _show(call, real, "Вернулись в свою роль")


@hint_router.message(Command("beta"))
async def cmd_beta_hint(message: types.Message):
    if BETA_TEST:
        return  # бета включена, но вы не тестировщик — молчим, панель не раскрываем
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
    if u and (u.role in ("admin", "uch_otdel", "director", "founder") or is_owner(u) or u.tg_id in _admin_ids()):
        await message.answer("🧪 Бета-режим выключен. Добавьте <code>BETA_TEST=on</code> в переменные окружения "
                             "ТЕСТОВОГО бота и перезапустите его.")


def _admin_ids() -> list[int]:
    from app.core.config import ADMIN_IDS
    return list(ADMIN_IDS)
