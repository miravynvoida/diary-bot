import logging
import re

from aiogram import Router, types, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, or_

from app.core.config import ADMIN_IDS, OWNER_IDS
from app.core.database import AsyncSessionLocal
from app.models.models import User
from app.bot.handlers.menu import render_main_menu
from app.bot.states import AuthSG, JoinSG
from app.bot.welcome_copy import (
    already_linked_html,
    auth_success_html,
    not_found_html,
    start_unlinked_html,
)
from app.core.groups import can_access_scope
from app.services import join as joinsvc
from app.services import schedule_utils as su

router = Router()
logger = logging.getLogger(__name__)


async def find_user_by_fio(session, query: str):
    """SQL-поиск по ФИО среди всех групп (нормализованное совпадение подстрокой/фамилией)."""
    q = query.strip().lower().replace("ё", "е")
    res = await session.execute(
        select(User).where(
            or_(
                User.fio_norm.ilike(f"%{q}%"),
                User.full_name.ilike(f"%{q}%"),
            )
        ).order_by(User.id)
    )
    candidates = [u for u in res.scalars().all()]
    # точное совпадение фамилии приоритетнее подстроки
    exact = [u for u in candidates if u.full_name.split()[0].lower().replace("ё", "е") == q]
    return (exact or candidates)[:10]


@router.message(CommandStart(deep_link=True, magic=F.args.startswith("join_")))
async def cmd_start_join(message: types.Message, command: CommandObject, state: FSMContext, user: User | None = None):
    """Вход по ссылке-приглашению группы: /start join_<токен>."""
    await state.clear()
    if user is not None:
        async with AsyncSessionLocal() as session:
            await message.answer("✅ Ты уже в системе — ссылка-приглашение не нужна.")
            await render_main_menu(message, user, session)
        return
    key = f"tg:{message.from_user.id}"
    if joinsvc.bad_token_limiter.blocked(key):
        await message.answer("Слишком много неверных ссылок. Попробуй позже.")
        return
    async with AsyncSessionLocal() as session:
        group = await joinsvc.group_by_token(session, (command.args or "").removeprefix("join_"))
        if group is None or group.join_mode == "off":
            joinsvc.bad_token_limiter.record(key)
            await message.answer("❌ Ссылка недействительна или отключена. Попроси старосту актуальную.")
            return
        free = await joinsvc.roster(session, group.name)
    await state.set_state(JoinSG.pick)
    await state.update_data(group=group.name)
    rows = [[types.InlineKeyboardButton(text=u.full_name[:60], callback_data=f"join:p:{u.id}")] for u in free]
    rows.append([types.InlineKeyboardButton(text="🙋 Меня нет в списке", callback_data="join:new")])
    rows.append([types.InlineKeyboardButton(text="✖ Отмена", callback_data="join:cancel")])
    await message.answer(
        f"👋 <b>Привет!</b> Это кабинет <b>ВВФ МТУСИ</b>.\n"
        f"Группа: <b>{su.esc(group.name)}</b>\n\n"
        + ("Выбери себя в списке:" if free else "Свободных мест в списке нет — нажми «Меня нет в списке»."),
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext, user: User | None = None):
    await state.clear()
    tg_id = message.from_user.id

    if user is None:
        async with AsyncSessionLocal() as session:
            user = (await session.execute(select(User).where(User.tg_id == tg_id))).scalar_one_or_none()

            # Авто-привязка супер-админов из ADMIN_IDS
            if user is None and tg_id in ADMIN_IDS:
                creator_role = "student" if tg_id in OWNER_IDS else "uch_otdel"
                from app.core.groups import all_group_names
                home = (all_group_names() or ["all"])[0]
                user = User(
                    tg_id=tg_id,
                    full_name="Создатель" if tg_id in OWNER_IDS else f"Администратор {tg_id}",
                    role=creator_role,
                    is_vip=False,
                    group_name=home,
                )
                session.add(user)
                await session.commit()

    if user:
        async with AsyncSessionLocal() as session:
            await render_main_menu(message, user, session)
        return

    # Онбординг: ФИО → код (студент / преподаватель / администрация); либо код из MAX
    await message.answer(start_unlinked_html())
    await state.set_state(AuthSG.fio)


async def _attach_tg_via_link_code(message: types.Message, state: FSMContext | None, raw: str) -> bool:
    """True — обработали 8-значный код (успех или явная ошибка кода)."""
    if not re.fullmatch(r"\d{8}", (raw or "").strip()):
        return False
    from app.core import identity
    async with AsyncSessionLocal() as session:
        linked = await identity.consume_link_code(session, raw.strip())
        if linked is None:
            await message.answer("❌ Код неверный или устарел. Запросите новый в MAX (/auth) или введите фамилию:")
            return True
        if linked.tg_id and linked.tg_id != message.from_user.id:
            await message.answer(
                "⚠️ Этот аккаунт уже привязан к другому Telegram. Обратитесь к старосте для сброса."
            )
            if state is not None:
                await state.clear()
            return True
        linked.tg_id = message.from_user.id
        await session.commit()
        if state is not None:
            await state.clear()
        await message.answer(
            f"🎉 Telegram привязан к <b>{linked.full_name}</b> (группа {linked.group_name}).\n"
            f"Тот же дневник, что в MAX."
        )
        await render_main_menu(message, linked, session)
    return True


@router.message(AuthSG.fio, F.text & ~F.text.startswith("/"))
async def process_fio_lookup(message: types.Message, state: FSMContext):
    query = (message.text or "").strip()
    # Одноразовый код из MAX/сайта (/auth) — привязка Telegram без повторного ФИО
    if await _attach_tg_via_link_code(message, state, query):
        return

    if len(query) < 3:
        await message.answer("✍️ Введи минимум 3 буквы фамилии (лучше ФИО полностью):")
        return
    async with AsyncSessionLocal() as session:
        matched = await find_user_by_fio(session, query)

        if not matched:
            await message.answer(not_found_html())
            return

        if len(matched) > 1:
            if len({u.fio_norm for u in matched}) == 1:
                # Тёзки в разных группах/потоках: группы чужим не показываем, различаем по личному коду
                free = [u for u in matched if not u.tg_id or u.tg_id == message.from_user.id]
                if not free:
                    await message.answer(
                        "⚠️ Все профили с таким ФИО уже привязаны к Telegram. "
                        "Обратись к старосте или в учебный отдел для сброса."
                    )
                    await state.clear()
                    return
                await state.update_data(target_user_ids=[u.id for u in free], target_user_id=None)
                await state.set_state(AuthSG.code)
                await message.answer(
                    "✅ Найдено несколько людей с таким ФИО.\n"
                    "🔑 Введи свой индивидуальный <b>6-значный код входа</b> — по нему я определю, кто ты:"
                )
                return
            # Имена чужих людей не показываем (бот может быть открыт всему колледжу): просто просим уточнить
            await message.answer("Найдено несколько совпадений. Введи фамилию, имя и отчество полностью:")
            return

        found = matched[0]
        if found.tg_id and found.tg_id != message.from_user.id:
            await message.answer(already_linked_html(found.full_name))
            await state.clear()
            return

        await state.update_data(target_user_id=found.id, target_user_ids=[found.id])
        await state.set_state(AuthSG.code)
        role = (found.role or "student").lower()
        place = (
            f"Поток / кабинет: <b>{found.group_name}</b>"
            if role in ("teacher", "curator", "uch_otdel", "director", "founder", "admin")
            else f"Группа: <b>{found.group_name}</b>"
        )
        code_hint = (
            "код выдаёт учебный отдел или староста"
            if role in ("teacher", "curator", "uch_otdel", "director", "founder", "admin")
            else "код выдаётся старостой группы"
        )
        await message.answer(
            f"✅ Найдено: <b>{found.full_name}</b>\n"
            f"🏛 {place}\n\n"
            f"🔑 Теперь введи свой индивидуальный <b>6-значный код входа</b>\n"
            f"<i>({code_hint})</i>:"
        )


@router.message(AuthSG.code, F.text & ~F.text.startswith("/"))
async def process_code_verify(message: types.Message, state: FSMContext, user: User | None = None):
    if user is not None:
        await state.clear()
        async with AsyncSessionLocal() as session:
            await render_main_menu(message, user, session)
        return

    data = await state.get_data()
    target_ids = data.get("target_user_ids") or ([data["target_user_id"]] if data.get("target_user_id") else [])
    if not target_ids:
        await state.clear()
        await message.answer("⚠️ Сессия устарела. Нажми /start.")
        return

    code_entered = (message.text or "").strip().upper()

    async with AsyncSessionLocal() as session:
        candidates = (await session.execute(select(User).where(User.id.in_(target_ids)))).scalars().all()
        if not candidates:
            await state.clear()
            await message.answer("Профиль не найден. Нажми /start.")
            return

        from app.core.entry_code import check_and_consume, code_already_used, code_matches

        # Пустой код = вход закрыт до выдачи кода (никаких «любой код подойдёт»)
        matches = [
            u for u in candidates
            if u.code and code_matches(u, code_entered) and (not u.tg_id or u.tg_id == message.from_user.id)
        ]
        if len(matches) != 1:
            await message.answer("❌ <b>Неверный код доступа.</b> Попробуй ещё раз:")
            return
        found = matches[0]
        if code_already_used(found, "telegram") and found.tg_id != message.from_user.id:
            await message.answer(
                "❌ Код уже использован в Telegram. Попросите старосту выдать новый код или войдите через сайт."
            )
            return
        if not found.tg_id:
            cerr = check_and_consume(found, code_entered, "telegram")
            if cerr == "used":
                await message.answer(
                    "❌ Код уже использован в Telegram. Попросите старосту выдать новый код."
                )
                return

        found.tg_id = message.from_user.id
        await session.commit()
        await state.clear()

        await message.answer(auth_success_html(found))

        if (found.role or "") == "teacher":
            from app.bot.handlers.teacher_onboard import start_teacher_avtomat
            await message.answer(
                "Можно сразу задать критерии <b>автомата</b> (необязательно — можно пропустить)."
            )
            await start_teacher_avtomat(message, state, found)
            return

        await render_main_menu(message, found, session)


# --- Вход по ссылке-приглашению: выбор себя, заявка, подтверждение ------------------------------------------

async def _notify_approvers(bot, req, who: str):
    await joinsvc.notify_approvers(req, who)


async def _finish_join(message: types.Message, tg: types.User, state: FSMContext, group_name: str,
                       user_id: int | None, typed: str):
    """message — куда отвечать; tg — кто подаёт заявку (в callback message.from_user — это бот)."""
    name = " ".join(x for x in (tg.full_name, f"@{tg.username}" if tg.username else "") if x)
    async with AsyncSessionLocal() as session:
        group = (await session.execute(select(joinsvc.Group).where(joinsvc.Group.name == group_name))).scalar_one_or_none()
        if group is None:
            await state.clear()
            await message.answer("Группа не найдена. Попроси у старосты новую ссылку.")
            return
        try:
            kind, new_user, req = await joinsvc.submit_join(session, group, tg.id, name, user_id, typed)
        except joinsvc.JoinError as e:
            await message.answer(f"⚠️ {su.esc(str(e))}")
            return
        await state.clear()
        if kind == "approved":
            await message.answer(f"🎉 <b>Готово!</b> Ты в группе <b>{su.esc(new_user.group_name)}</b> как <b>{su.esc(new_user.full_name)}</b>.")
            await render_main_menu(message, new_user, session)
            return
        target = await session.get(User, req.user_id) if req.user_id else None
        who = joinsvc.request_title(req, target)
    await message.answer("📨 <b>Заявка отправлена старосте.</b> Как только её подтвердят, я напишу тебе.")
    await _notify_approvers(message.bot, req, who)


@router.callback_query(JoinSG.pick, F.data.startswith("join:p:"))
async def cb_join_pick(call: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    try:
        uid = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    if not data.get("group"):
        await state.clear()
        await call.answer("Сессия устарела, открой ссылку заново", show_alert=True)
        return
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    await _finish_join(call.message, call.from_user, state, data["group"], uid, "")


@router.callback_query(JoinSG.pick, F.data == "join:new")
async def cb_join_new(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(JoinSG.typed)
    await call.message.answer("Введи свои <b>фамилию, имя и отчество</b> полностью — староста подтвердит заявку:")
    await call.answer()


@router.message(JoinSG.typed, F.text & ~F.text.startswith("/"))
async def msg_join_typed(message: types.Message, state: FSMContext):
    data = await state.get_data()
    if not data.get("group"):
        await state.clear()
        await message.answer("Сессия устарела, открой ссылку заново.")
        return
    await _finish_join(message, message.from_user, state, data["group"], None, message.text or "")


@router.callback_query(F.data == "join:cancel")
async def cb_join_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer("Отменено. Ссылка остаётся рабочей — можно открыть её снова.")
    await call.answer()


@router.callback_query(F.data.startswith("jr:"))
async def cb_join_decide(call: types.CallbackQuery, user: User | None = None):
    """jr:ok:<id> / jr:no:<id> — староста/админ решает по заявке прямо в боте."""
    parts = call.data.split(":")
    if user is None or len(parts) != 3 or not parts[2].isdigit():
        await call.answer("Недоступно", show_alert=True)
        return
    req_id = int(parts[2])
    try:
        async with AsyncSessionLocal() as session:
            if parts[1] == "ok":
                req, student = await joinsvc.approve_request(session, req_id, user)
                if getattr(req, "provider", "telegram") == "max":
                    hint = "Открой дневник кнопкой в MAX."
                else:
                    hint = "Нажми /start."
                verdict, notice = "✅ Принято", f"✅ Староста подтвердил заявку: ты в группе <b>{su.esc(req.group_name)}</b>. {hint}"
                label = student.full_name
            else:
                req = await joinsvc.reject_request(session, req_id, user)
                verdict, notice, label = "✖ Отклонено", "😔 Заявку на вход отклонили. Уточни у старосты.", req.typed_name or "заявка"
    except joinsvc.JoinError as e:
        await call.answer(str(e), show_alert=True)
        return
    try:
        await call.message.edit_text(f"{call.message.html_text}\n\n<b>{verdict}</b> — {su.esc(label)}")
    except Exception:
        pass
    await joinsvc.notify_applicant(req, notice)
    await call.answer(verdict)


@router.message(Command("invite"))
async def cmd_invite(message: types.Message, user: User | None = None):
    """Ссылка-приглашение своей группы (староста / админ)."""
    if user is None or user.role not in ("admin", "starosta"):
        await message.answer("Команда только для старост и админов.")
        return
    from app.core.groups import group_exists
    if not group_exists(user.group_name):
        await message.answer("Ссылки по группам админ создаёт в веб-панели: «Студенты» → «Вход по ссылке».")
        return
    async with AsyncSessionLocal() as session:
        group = await joinsvc.ensure_invite(session, user.group_name)
        page = joinsvc.page_invite_link(group.invite_token)
        tg_link = await joinsvc.telegram_invite_link(group.invite_token)
    modes = {"off": "выключен", "approve": "с подтверждением", "auto": "автоматически"}
    lines = [
        f"🔗 <b>Ссылка для группы {su.esc(group.name)}</b>",
        su.esc(page) if page else "Задайте WEBAPP_URL на сервере.",
        "",
        f"Режим входа: <b>{modes.get(group.join_mode, group.join_mode)}</b>. "
        "Кинь ссылку в чат — студент откроет страницу и выберет Telegram / MAX / сайт.",
    ]
    if tg_link:
        lines.append(f"\nЗапасной вход только в Telegram:\n{su.esc(tg_link)}")
    lines.append("\nРежим и перевыпуск — в веб-панели («Студенты»).")
    await message.answer("\n".join(lines))


@router.message(F.text.regexp(r"^\d{8}$"))
async def link_code_plain(message: types.Message, state: FSMContext, user: User | None = None):
    """Код из MAX (/auth) без предварительного /start — если ещё не привязан Telegram."""
    if user is not None:
        return
    await _attach_tg_via_link_code(message, state, (message.text or "").strip())
