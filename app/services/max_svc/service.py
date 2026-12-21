"""MaxService: единая точка отправки, кэш upload-токенов, re-subscribe вебхука, тонкое меню."""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Sequence

from app.core.config import MAX_WEBHOOK_SECRET, WEBAPP_URL
from app.services import max_api
from app.services.max_svc.buttons import ensure_open_app_button, menu_keyboard, render_max_keyboard
from app.services.max_svc.throttle import MaxThrottle

if TYPE_CHECKING:
    from app.models.models import User
    from app.services.notify import NotifyButton

logger = logging.getLogger(__name__)

_SVC: MaxService | None = None


class MaxService:
    def __init__(self) -> None:
        self.throttle = MaxThrottle(global_rps=28.0, per_chat_rps=2.0)
        # token → (expires_monotonic, meta); MAX upload tokens живут ограниченно
        self._upload_cache: dict[str, tuple[float, dict]] = {}
        self._hook_url: str | None = None

    def enabled(self) -> bool:
        return max_api.enabled()

    def set_webhook_url(self, url: str | None) -> None:
        self._hook_url = url

    async def resolve_bot_username(self) -> str | None:
        """Подставить MAX_BOT_USERNAME из GET /me, если в ENV пусто/плейсхолдер."""
        from app.core import config as cfg
        from app.services.max_svc.buttons import _resolved_max_bot_username

        if _resolved_max_bot_username():
            return cfg.MAX_BOT_USERNAME
        me = await max_api.get_me()
        if not me:
            return None
        # username — публичный ник; name — отображаемое имя (не подходит для open_app.web_app).
        # В ответе /me поле может быть на верхнем уровне или внутри user/bot.
        username = ""
        for src in (me, me.get("user") if isinstance(me.get("user"), dict) else None,
                    me.get("bot") if isinstance(me.get("bot"), dict) else None):
            if not src:
                continue
            username = (src.get("username") or "").strip().lstrip("@")
            if username:
                break
        if not username:
            logger.info("MAX /me без username (%s) — open_app останется link", list(me.keys())[:12])
            return None
        cfg.MAX_BOT_USERNAME = username
        logger.info("MAX_BOT_USERNAME из /me → %s", username)
        return username

    def cache_upload_token(self, token: str, meta: dict | None = None, *, ttl_sec: float = 3500) -> None:
        if not token:
            return
        self._upload_cache[token] = (time.monotonic() + ttl_sec, meta or {})

    def get_upload_token(self, token: str) -> dict | None:
        row = self._upload_cache.get(token)
        if not row:
            return None
        exp, meta = row
        if time.monotonic() > exp:
            self._upload_cache.pop(token, None)
            return None
        return meta

    def purge_upload_cache(self) -> None:
        now = time.monotonic()
        dead = [k for k, (exp, _) in self._upload_cache.items() if now > exp]
        for k in dead:
            self._upload_cache.pop(k, None)

    def _compose_attachments(
        self,
        buttons: Sequence[Sequence["NotifyButton"]] | None,
        open_app: bool,
        attachments: list | None,
    ) -> list | None:
        atts = list(attachments or [])
        kb = render_max_keyboard(buttons) if buttons else None
        if kb:
            atts.extend(kb)
        if open_app:
            ensure_open_app_button(atts)
        return atts or None

    async def send_message(
        self,
        user_id: int,
        text: str,
        *,
        buttons: Sequence[Sequence["NotifyButton"]] | None = None,
        open_app: bool = False,
        attachments: list | None = None,
        message_id: str | None = None,
        edit: bool = False,
    ) -> bool:
        if not self.enabled() or not user_id:
            return False
        await self.throttle.acquire(user_id)
        atts = self._compose_attachments(buttons, open_app, attachments)
        if edit and message_id:
            if await max_api.edit_message(message_id, text, attachments=atts):
                return True
        return await max_api.send_message(user_id, text, attachments=atts)

    async def show(
        self,
        user_id: int,
        text: str,
        *,
        attachments: list | None = None,
        message_id: str | None = None,
        callback_id: str | None = None,
        notification: str = "",
        open_app: bool = False,
    ) -> bool:
        """Как bot/ui.show: при callback — правим то же сообщение, иначе шлём новое."""
        if not self.enabled() or not user_id:
            return False
        atts = self._compose_attachments(None, open_app, attachments)
        body_text = (text or "")[:4000]
        # С клавиатурой markdown часто 400 — как в send_message
        if atts:
            plain = body_text.replace("**", "").replace("__", "").replace("~~", "")
            msg_body: dict = {"text": plain, "attachments": atts}
        else:
            msg_body = {"text": body_text, "format": "markdown"}

        if callback_id:
            await self.throttle.acquire(None)
            # Предпочтительный путь MAX: edit через POST /answers.message
            ok = await max_api.answer_callback(
                callback_id,
                notification or "Ок",
                message=msg_body,
            )
            if ok:
                return True
            # Fallback: toast + PUT /messages
            await max_api.answer_callback(callback_id, notification or "Ок")
            if message_id:
                await self.throttle.acquire(user_id)
                if await max_api.edit_message(message_id, text, attachments=atts):
                    return True
            await self.throttle.acquire(user_id)
            return await max_api.send_message(user_id, text, attachments=atts)

        if message_id:
            await self.throttle.acquire(user_id)
            if await max_api.edit_message(message_id, text, attachments=atts):
                return True
        await self.throttle.acquire(user_id)
        return await max_api.send_message(user_id, text, attachments=atts)

    async def answer_callback(self, callback_id: str, notification: str = "Ок") -> None:
        await self.throttle.acquire(None)
        await max_api.answer_callback(callback_id, notification)

    async def ensure_webhook(self) -> bool:
        """GET /subscriptions + re-subscribe при потере (MAX auto-unsub ~8ч)."""
        if not self.enabled() or not MAX_WEBHOOK_SECRET:
            return False
        public = WEBAPP_URL if str(WEBAPP_URL).startswith("https://") else ""
        url = self._hook_url or (f"{public}/api/max/webhook" if public else "")
        if not url.startswith("https://"):
            return False
        self._hook_url = url
        try:
            subs = await max_api.list_subscriptions()
            if any((s or {}).get("url") == url for s in subs):
                return True
            logger.info("MAX webhook missing — re-subscribe %s", url)
            return await max_api.subscribe(url)
        except Exception as e:  # noqa: BLE001
            logger.info("MAX ensure_webhook: %r", e)
            return False

    async def hourly_maintenance(self) -> None:
        self.purge_upload_cache()
        if self._hook_url or (str(WEBAPP_URL).startswith("https://") and MAX_WEBHOOK_SECRET):
            ok = await self.ensure_webhook()
            if ok:
                logger.info("MAX webhook OK")
            else:
                logger.info("MAX webhook re-subscribe failed or skipped")

    async def linked_welcome_text(self, user: "User") -> str:
        """Паритет с Telegram: шапка кабинета + роль (студент / преподаватель / администрация)."""
        from sqlalchemy import select

        from app.bot.handlers.menu import grade_stats, role_str
        from app.bot.welcome_copy import menu_blurb, role_bucket
        from app.core.database import AsyncSessionLocal
        from app.models.models import Grade
        from app.services.notify import html_to_max_text
        from app.services.schedule_utils import esc, get_day_lessons, lessons_dicts, main_status_html
        from app.services import schedule_utils as su

        try:
            from app.services.campus_schedule import is_teacher_bot, teacher_week_schedule
            from app.core.config import WEEKDAYS_RU

            async with AsyncSessionLocal() as session:
                if is_teacher_bot(user):
                    week = await su.get_current_academic_week(session)
                    data = await teacher_week_schedule(session, user, week)
                    today_code = WEEKDAYS_RU[su.now().weekday()]
                    pairs = (data.get("days") or {}).get(today_code) or []
                    status = (
                        f"Сегодня пар: <b>{len(pairs)}</b>"
                        if pairs
                        else "Сегодня пар нет"
                    )
                else:
                    lessons = lessons_dicts(await get_day_lessons(session, su.today_iso(), user.group_name))
                    status = main_status_html(lessons)
            place = esc(user.group_name or "—")
            header = (
                f"👋 Привет, <b>{esc(user.full_name)}</b>!\n"
                f"🏛 <b>Кабинет ВВФ МТУСИ</b> · <b>{place}</b> | {role_str(user)}\n\n"
                f"📍 {status}\n\n"
            )
            bucket = role_bucket(user)
            if bucket in (
                "teacher", "curator", "uch_otdel", "director", "founder",
                "starosta", "zam_starosta", "admin",
            ):
                body = menu_blurb(user)
            else:
                async with AsyncSessionLocal() as session:
                    grades = (await session.execute(
                        select(Grade).where(Grade.student_id == user.id)
                    )).scalars().all()
                avg, debts = grade_stats(grades)
                avg_str = f"{avg:.2f}" if avg is not None else "—"
                body = (
                    f"📊 Средний балл: <b>{avg_str}</b> | Долгов (Н): <b>{debts}</b>\n\n"
                    + menu_blurb(user)
                )
            html = (
                header
                + body
                + "\n\nМеню ниже. Код для сайта / Telegram — кнопка «Код» или /auth."
            )
            return html_to_max_text(html)
        except Exception:  # noqa: BLE001
            logger.info("max welcome stats failed", exc_info=True)
            return (
                f"Кабинет на месте, {user.full_name}.\n"
                "Меню ниже. Код для сайта / Telegram — кнопка «Код» или /auth."
            )

    async def send_linked_welcome(
        self,
        max_id: int,
        user: "User",
        *,
        message_id: str | None = None,
        callback_id: str | None = None,
    ) -> None:
        text = await self.linked_welcome_text(user)
        await self.show(
            max_id, text,
            attachments=menu_keyboard(user),
            message_id=message_id,
            callback_id=callback_id,
        )

    async def send_tg_link_code(
        self,
        max_id: int,
        user: "User",
        *,
        message_id: str | None = None,
        callback_id: str | None = None,
    ) -> None:
        """Одноразовый код: вставить в Telegram / на сайт."""
        from app.core import identity
        from app.core.config import BOT_USERNAME
        from app.core.database import AsyncSessionLocal
        from app.models.models import User
        from app.services.max_svc.buttons import back_home_keyboard

        user_id = getattr(user, "id", None)
        if not user_id:
            await self.send_message(max_id, "Аккаунт не найден. Войдите заново.")
            return
        try:
            async with AsyncSessionLocal() as db:
                row = await db.get(User, int(user_id))
                if not row:
                    await self.send_message(max_id, "Аккаунт не найден. Войдите заново.")
                    return
                code = await identity.create_link_code(db, row)
        except Exception:  # noqa: BLE001
            logger.exception("MAX /auth: не удалось создать код для user_id=%s", user_id)
            await self.send_message(max_id, "Не удалось выдать код. Попробуйте ещё раз через минуту.")
            return

        bot = (BOT_USERNAME or "").lstrip("@")
        tip = f"https://t.me/{bot}" if bot else "Telegram-боте дневника"
        text = (
            f"🔑 Код /auth: {code}\n"
            f"Действует {identity.LINK_CODE_TTL_MIN} мин, один раз. Подойдёт для Telegram и сайта.\n\n"
            f"Откройте {tip} и пришлите этот код одним сообщением "
            f"(или после /start, если ещё не входили)."
        )
        ok = await self.show(
            max_id, text,
            attachments=back_home_keyboard(),
            message_id=message_id,
            callback_id=callback_id,
        )
        if not ok:
            # Клавиатура могла отвалиться — код всё равно доставляем простым текстом
            await self.send_message(max_id, text)

    async def handle_callback(
        self,
        max_id: int,
        payload: str,
        callback_id: str | None,
        message_id: str | None = None,
    ) -> None:
        from app.core.identity import user_by_identity
        from app.core.database import AsyncSessionLocal
        from app.api.auth import _is_blocked
        from app.services.max_svc import attendance as att
        from app.services.max_svc import join_flow
        from app.services.max_svc import menu as menu_mod
        from app.services.campus_schedule import is_teacher_bot
        from app.services.max_svc.buttons import back_home_keyboard, menu_keyboard as main_kb

        p = (payload or "").strip()
        if p in ("max:noop", "noop"):
            if callback_id:
                await self.answer_callback(callback_id, "")
            return

        # Join работает и без привязки.
        if p.startswith("max:join:") or p.startswith("join:"):
            if callback_id:
                await self.answer_callback(callback_id, "Ок")
            await join_flow.handle_join_callback(self, max_id, p)
            return

        async with AsyncSessionLocal() as db:
            user = await user_by_identity(db, "max", str(max_id))
            if not user:
                if callback_id:
                    await self.answer_callback(callback_id, "Сначала войдите")
                await self.send_message(
                    max_id,
                    "Сначала войдите: ссылка-приглашение, ФИО+личный код, или код из бота (/auth).",
                )
                return
            if _is_blocked(user):
                if callback_id:
                    await self.answer_callback(callback_id, "Нет доступа")
                await self.send_message(max_id, "Аккаунт заблокирован. Напишите старосте.")
                return

        async def _show(text: str, attachments: list | None, *, open_app: bool = False, note: str = "Ок"):
            await self.show(
                max_id, text,
                attachments=attachments,
                message_id=message_id,
                callback_id=callback_id,
                notification=note,
                open_app=open_app,
            )

        # Алиасы старого меню
        if p.startswith("max:menu:"):
            p = "max:" + p.removeprefix("max:menu:")
        if p == "mail" or p.startswith("mail:"):
            p = "max:" + p

        if p in ("max:home", "max:menu"):
            await self.send_linked_welcome(max_id, user, message_id=message_id, callback_id=callback_id)
            return

        if p in ("max:tgcode",):
            await self.send_tg_link_code(max_id, user, message_id=message_id, callback_id=callback_id)
            return

        if p in ("max:diary",):
            await _show("Откройте дневник кнопкой ниже.", main_kb(user), open_app=True)
            return

        if is_teacher_bot(user) and (
            p in ("max:hw", "max:grades", "max:att")
            or p.startswith(("max:hw", "max:att", "att:"))
        ):
            await _show("Этот раздел доступен студентам. Откройте кабинет преподавателя.", main_kb(user), open_app=True)
            return

        # ——— Расписание ———
        if p in ("max:sch",):
            text, board = await menu_mod.screen_sch_menu(user)
            await _show(text, board)
            return
        if p in ("max:sch:week",) or p.startswith("max:sch:w:"):
            if not is_teacher_bot(user):
                await _show("Неделя преподавателя недоступна.", main_kb(user))
                return
            week = None
            if p.startswith("max:sch:w:"):
                try:
                    week = int(p.removeprefix("max:sch:w:"))
                except ValueError:
                    week = None
            text, board = await menu_mod.screen_teacher_week(user, week)
            await _show(text, board)
            return
        if p.startswith("max:sch:d:"):
            day = p.removeprefix("max:sch:d:")
            try:
                from app.services import schedule_utils as su
                su.parse_iso(day)
            except Exception:
                if callback_id:
                    await self.answer_callback(callback_id, "Некорректная дата")
                return
            text, board = await menu_mod.screen_sch_day(user, day)
            await _show(text, board)
            return
        if p == "max:sch:cal" or p.startswith("max:sch:cal:"):
            from app.services import schedule_utils as su
            arg = p.removeprefix("max:sch:cal").lstrip(":")
            n = su.now()
            if arg:
                try:
                    y, m = [int(x) for x in arg.split("-")]
                except ValueError:
                    y, m = n.year, n.month
            else:
                y, m = n.year, n.month
            text, board = await menu_mod.screen_sch_calendar(user, y, m)
            await _show(text, board)
            return

        # ——— ДЗ ———
        if p in ("max:hw",):
            text, board = await menu_mod.screen_hw_menu(user)
            await _show(text, board)
            return
        if p == "max:hw:dl":
            text, board = await menu_mod.screen_hw_done_list(user)
            await _show(text, board)
            return
        if p.startswith("max:hw:v:"):
            hw_id = int(p.removeprefix("max:hw:v:") or 0)
            pack = await menu_mod.screen_hw_detail(user, hw_id)
            if not pack:
                await _show("Задание не найдено.", back_home_keyboard(back_callback="max:hw"))
                return
            await _show(pack[0], pack[1])
            return
        if p.startswith("max:hw:done:"):
            hw_id = int(p.removeprefix("max:hw:done:") or 0)
            pack = await menu_mod.toggle_hw_done(user, hw_id)
            if not pack:
                await _show("Не удалось обновить.", back_home_keyboard(back_callback="max:hw"))
                return
            await _show(pack[0], pack[1], note="Готово")
            return
        if p.startswith("max:hw:"):
            sid = int(p.removeprefix("max:hw:") or 0)
            pack = await menu_mod.screen_hw_subject(user, sid)
            if not pack:
                await _show("Предмет не найден.", back_home_keyboard(back_callback="max:hw"))
                return
            await _show(pack[0], pack[1])
            return

        # ——— Оценки ———
        if p in ("max:grades",):
            text, board = await menu_mod.screen_grades(user)
            await _show(text, board)
            return

        # ——— Опрос ———
        if p in ("max:att",) or p.startswith("max:att:") or p.startswith("att:"):
            raw = p.removeprefix("max:")
            parts = raw.split(":")
            if parts and parts[0] == "att2":
                await _show(
                    "Ответ по конкретной паре удобнее в дневнике.",
                    back_home_keyboard(back_callback="max:att"),
                    open_app=True,
                )
                return
            if len(parts) >= 3 and parts[0] == "att" and parts[1] in ("full", "none", "sick"):
                msg = await att.apply_quick_status(user, parts[1], parts[2])
                await _show(msg, back_home_keyboard(), note="Сохранено")
                return
            if len(parts) >= 3 and parts[0] == "att":
                await _show(
                    "Для «опоздаю / частично» откройте дневник — там выбор пар.",
                    back_home_keyboard(back_callback="max:att"),
                    open_app=True,
                )
                return
            pack = await att.ask_text_and_keyboard(user)
            if not pack:
                await _show(
                    "Сегодня опроса нет (нет пар или выключен).",
                    back_home_keyboard(),
                )
                return
            await _show(pack[0], pack[1])
            return

        # ——— Кампус преподавателя ———
        if p in ("max:camp",) or p.startswith("max:camp:"):
            if not is_teacher_bot(user) and (user.role or "") not in (
                "admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta",
            ):
                await _show("Кампус доступен преподавателям и сотрудникам.", main_kb(user))
                return
            if p == "max:camp":
                from app.services.max_svc.buttons import campus_menu_keyboard
                await _show(
                    "🚪 Кампус\nСвободные аудитории, поиск по кабинету, парам преподавателя и расписанию группы.",
                    campus_menu_keyboard(),
                )
                return
            if p == "max:camp:free":
                from app.services.max_svc.buttons import campus_free_pair_keyboard
                await _show("🚪 Свободная аудитория\nВыберите номер пары:", campus_free_pair_keyboard())
                return
            if p.startswith("max:camp:fp:"):
                from datetime import timedelta
                from app.services import schedule_utils as su
                from app.services.max_svc.buttons import campus_free_date_keyboard
                try:
                    pair = int(p.removeprefix("max:camp:fp:"))
                except ValueError:
                    pair = 1
                today = su.today_iso()
                tomorrow = su.iso(su.parse_iso(today) + timedelta(days=1))
                await _show(
                    f"Пара {pair}. Какая дата? Можно также прислать дату в формате ДД.ММ.ГГ или ГГГГ-ММ-ДД.",
                    campus_free_date_keyboard(pair, today, tomorrow),
                )
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        import json
                        expires = (su.now() + timedelta(minutes=15)).isoformat()
                        row.pending_action = json.dumps(
                            {"kind": "camp_free_date", "pair": pair, "expires": expires},
                            ensure_ascii=False,
                        )[:500]
                        await db.commit()
                return
            if p.startswith("max:camp:fd:"):
                parts = p.split(":")
                # max:camp:fd:{pair}:{yyyy-mm-dd}
                try:
                    pair = int(parts[3])
                    day = parts[4]
                except (IndexError, ValueError):
                    await _show("Некорректная дата.", back_home_keyboard(back_callback="max:camp", back_text="◀ Кампус"))
                    return
                try:
                    text = await menu_mod.screen_free_rooms(user, day, pair)
                except Exception as e:
                    text = f"Не удалось посчитать: {e}"
                from app.services.max_svc.buttons import campus_menu_keyboard
                await _show(text, campus_menu_keyboard())
                return
            if p == "max:camp:room":
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        from datetime import timedelta
                        from app.services import schedule_utils as su
                        expires = (su.now() + timedelta(minutes=15)).isoformat()
                        row.pending_action = '{"kind":"camp_room","expires":"%s"}' % expires
                        await db.commit()
                await _show(
                    "🔎 Введите номер или фрагмент аудитории (например 415):",
                    back_home_keyboard(back_callback="max:camp", back_text="◀ Кампус"),
                )
                return
            if p == "max:camp:grp":
                from app.services import campus_schedule as campus
                from app.services.max_svc.buttons import campus_group_pick_keyboard
                try:
                    groups = campus.campus_group_names(user)
                except Exception:
                    groups = []
                if not groups:
                    await _show("Нет доступных групп потока.", campus_menu_keyboard())
                    return
                await _show("📅 Выберите группу:", campus_group_pick_keyboard(groups))
                return
            if p.startswith("max:camp:gi:"):
                from app.services import campus_schedule as campus
                try:
                    idx = int(p.removeprefix("max:camp:gi:"))
                    groups = campus.campus_group_names(user)
                    group = groups[idx]
                except Exception:
                    await _show("Группа не найдена.", back_home_keyboard(back_callback="max:camp:grp", back_text="◀ Группы"))
                    return
                async with AsyncSessionLocal() as db:
                    from app.services import schedule_utils as su
                    week = await su.get_current_academic_week(db)
                text, board = await menu_mod.screen_group_week(user, group, week)
                await _show(text, board)
                return
            if p.startswith("max:camp:gw:"):
                from app.services import campus_schedule as campus
                parts = p.split(":")
                try:
                    idx = int(parts[3])
                    week = max(1, int(parts[4]))
                    groups = campus.campus_group_names(user)
                    group = groups[idx]
                except Exception:
                    await _show("Некорректный запрос.", back_home_keyboard(back_callback="max:camp:grp", back_text="◀ Группы"))
                    return
                text, board = await menu_mod.screen_group_week(user, group, week)
                await _show(text, board)
                return
            if p == "max:camp:teacher":
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        from datetime import timedelta
                        from app.services import schedule_utils as su
                        expires = (su.now() + timedelta(minutes=15)).isoformat()
                        row.pending_action = '{"kind":"camp_teacher","expires":"%s"}' % expires
                        await db.commit()
                await _show("👩‍🏫 Введите фамилию или ФИО преподавателя:", back_home_keyboard(back_callback="max:camp", back_text="◀ Кампус"))
                return
            if p.startswith("max:camp:tw:"):
                try:
                    week = int(p.removeprefix("max:camp:tw:"))
                except ValueError:
                    week = 1
                query = ""
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    raw = (row.pending_action if row else None) or ""
                    try:
                        import json
                        data = json.loads(raw) if raw else {}
                    except Exception:
                        data = {}
                    query = str(data.get("q") or "").strip()
                if len(query) < 2:
                    await _show("Сначала найдите преподавателя.", back_home_keyboard(back_callback="max:camp", back_text="◀ Кампус"))
                    return
                text, board = await menu_mod.screen_search_teacher_week(user, query, max(1, week))
                await _show(text, board)
                return

        # ——— Почта ———
        if p in ("max:mail",) or p.startswith("max:mail:"):
            from app.services.max_svc import mail_flow
            if p == "max:mail":
                text, board = await mail_flow.start_mail(user)
                await _show(text, board)
                return
            if p == "max:mail:new":
                text, board = await mail_flow.start_new(user)
                await _show(text, board)
                return
            if p == "max:mail:in" or p.startswith("max:mail:in:"):
                page = 0
                if p.startswith("max:mail:in:"):
                    try:
                        page = max(0, int(p.removeprefix("max:mail:in:")))
                    except ValueError:
                        page = 0
                text, board = await mail_flow.inbox_screen(user, page)
                await _show(text, board)
                return
            if p.startswith("max:mail:t:"):
                try:
                    tid = int(p.removeprefix("max:mail:t:"))
                except ValueError:
                    await _show("Письмо не найдено.", main_kb(user))
                    return
                text, board = await mail_flow.thread_screen(user, tid)
                await _show(text, board)
                return
            if p.startswith("max:mail:r:"):
                try:
                    tid = int(p.removeprefix("max:mail:r:"))
                except ValueError:
                    await _show("Письмо не найдено.", main_kb(user))
                    return
                text, board = await mail_flow.reply_start(user, tid, mid=message_id)
                await _show(text, board)
                return
            if p.startswith("max:mail:ch:"):
                ch = p.removeprefix("max:mail:ch:")
                text, board = await mail_flow.pick_channel(user, ch)
                await _show(text, board)
                return
            if p.startswith("max:mail:g:"):
                try:
                    idx = int(p.removeprefix("max:mail:g:"))
                except ValueError:
                    idx = -1
                text, board = await mail_flow.pick_group(user, idx)
                await _show(text, board)
                return
            if p.startswith("max:mail:to:"):
                text, board = await mail_flow.pick_recipient(user, p.removeprefix("max:mail:to:"))
                await _show(text, board)
                return
            if p.startswith("max:mail:sub:"):
                rest = p.removeprefix("max:mail:sub:")
                parts = rest.split(":", 1)
                if len(parts) == 2:
                    text, board = await mail_flow.pick_subject(user, parts[0], parts[1], mid=message_id)
                    await _show(text, board)
                    return
            await _show("Не удалось открыть почту.", mail_flow._home_kb())
            return

        await _show("Откройте дневник кнопкой ниже.", main_kb(user), open_app=True)

    async def handle_text(self, max_id: int, text: str) -> bool:
        """Обработка текста для уже привязанного пользователя. True — ответили."""
        from app.core.identity import user_by_identity
        from app.core.database import AsyncSessionLocal
        from app.api.auth import _is_blocked
        from app.services.max_svc import attendance as att
        from app.services.max_svc import menu as menu_mod
        from app.services.campus_schedule import is_teacher_bot
        from app.services.max_svc.buttons import back_home_keyboard, menu_keyboard as main_kb
        from app.services.max_svc.commands import (
            clean_text,
            command_token,
            is_auth_command,
            is_menu_command,
            is_start_command,
        )

        async with AsyncSessionLocal() as db:
            user = await user_by_identity(db, "max", str(max_id))
            if not user or _is_blocked(user):
                return False

        low = clean_text(text).lower()
        tok = command_token(text)

        if is_menu_command(text):
            await self.send_linked_welcome(max_id, user)
            return True
        if is_auth_command(text):
            await self.send_tg_link_code(max_id, user)
            return True
        if tok in ("/schedule",) or low in ("расписание", "пары"):
            if is_teacher_bot(user):
                t, board = await menu_mod.screen_teacher_week(user)
            else:
                t, board = await menu_mod.screen_sch_menu(user)
            await self.show(max_id, t, attachments=board)
            return True
        if tok in ("/hw", "/homework") or low in ("дз", "домашка"):
            if is_teacher_bot(user):
                await self.show(max_id, "Домашние задания доступны студентам.", attachments=main_kb(user))
                return True
            t, board = await menu_mod.screen_hw_menu(user)
            await self.show(max_id, t, attachments=board)
            return True
        if tok in ("/grades",) or low in ("оценки",):
            if is_teacher_bot(user):
                await self.show(max_id, "Оценки доступны студентам.", attachments=main_kb(user))
                return True
            t, board = await menu_mod.screen_grades(user)
            await self.show(max_id, t, attachments=board)
            return True
        if tok in ("/attendance",) or low in ("опрос", "посещаемость"):
            if is_teacher_bot(user):
                await self.show(max_id, "Опрос посещаемости доступен студентам.", attachments=main_kb(user))
                return True
            pack = await att.ask_text_and_keyboard(user)
            if pack:
                await self.show(max_id, pack[0], attachments=pack[1])
            else:
                await self.show(max_id, "Сегодня опроса нет.", attachments=back_home_keyboard())
            return True
        if tok in ("/mail",) or low in ("почта", "письмо"):
            from app.services.max_svc import mail_flow
            t, board = await mail_flow.start_mail(user)
            await self.show(max_id, t, attachments=board)
            return True

        from app.services.max_svc import mail_flow
        mail_reply = await mail_flow.consume_pending_text(user, text)
        if mail_reply is not None:
            board = mail_reply.get("board")
            if board is None:
                board = back_home_keyboard(back_callback="max:mail", back_text="◀ Почта")
            mid = mail_reply.get("mid")
            body = mail_reply.get("text") or ""
            if mail_reply.get("done"):
                if mid:
                    await max_api.delete_message(mid)
                await self.show(max_id, body, attachments=board)
                return True
            if mid and await max_api.edit_message(mid, body, attachments=board):
                return True
            await self.show(max_id, body, attachments=board)
            return True

        pending_reply = await att.consume_pending_text(user, text)
        if pending_reply is not None:
            await self.show(max_id, pending_reply, attachments=main_kb(user))
            return True

        # Поиск преподавателя в кампусе
        async with AsyncSessionLocal() as db:
            from app.models.models import User as UserModel
            row = await db.get(UserModel, user.id)
            raw = (row.pending_action if row else None) or ""
        if raw:
            try:
                import json
                data = json.loads(raw)
            except Exception:
                data = {}
            if data.get("kind") == "camp_room":
                q = (text or "").strip()
                if not q:
                    await self.show(max_id, "Введите номер аудитории.", attachments=main_kb(user))
                    return True
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        row.pending_action = None
                        await db.commit()
                try:
                    reply = await menu_mod.screen_room_search(user, q)
                except Exception as e:
                    reply = f"Ошибка поиска: {e}"
                from app.services.max_svc.buttons import campus_menu_keyboard
                await self.show(max_id, reply, attachments=campus_menu_keyboard())
                return True
            if data.get("kind") == "camp_free_date":
                from datetime import datetime
                from app.services import schedule_utils as su
                raw_day = (text or "").strip()
                day = ""
                for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
                    try:
                        day = datetime.strptime(raw_day, fmt).date().isoformat()
                        break
                    except ValueError:
                        continue
                if not day:
                    await self.show(max_id, "Нужна дата вида 21.12.26 или 2026-12-21.", attachments=main_kb(user))
                    return True
                pair = int(data.get("pair") or 1)
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        row.pending_action = None
                        await db.commit()
                try:
                    reply = await menu_mod.screen_free_rooms(user, day, pair)
                except Exception as e:
                    reply = f"Не удалось посчитать: {e}"
                from app.services.max_svc.buttons import campus_menu_keyboard
                await self.show(max_id, reply, attachments=campus_menu_keyboard())
                return True
            if data.get("kind") == "camp_teacher":
                q = (text or "").strip()
                if len(q) < 2:
                    await self.show(max_id, "Нужно минимум 2 символа.", attachments=main_kb(user))
                    return True
                async with AsyncSessionLocal() as db:
                    from app.models.models import User as UserModel
                    row = await db.get(UserModel, user.id)
                    if row:
                        from datetime import timedelta
                        from app.services import schedule_utils as su
                        expires = (su.now() + timedelta(minutes=15)).isoformat()
                        row.pending_action = json.dumps(
                            {"kind": "camp_teacher", "q": q, "expires": expires},
                            ensure_ascii=False,
                        )[:500]
                        await db.commit()
                    week = await su.get_current_academic_week(db)
                t, board = await menu_mod.screen_search_teacher_week(user, q, week)
                await self.show(max_id, t, attachments=board)
                return True

        if is_start_command(text):
            await self.send_linked_welcome(max_id, user)
            return True
        return False


def get_max_service() -> MaxService:
    global _SVC
    if _SVC is None:
        _SVC = MaxService()
    return _SVC
