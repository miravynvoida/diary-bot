"""Вход по ссылке join_<token> в MAX без MemoryStorage.

Состояние «жду ФИО»: in-memory TTL (как login_limiter) — у заявителя ещё нет строки users,
поэтому users.pending_action недоступен. Выбор из списка — callback с токеном в payload.
"""
from __future__ import annotations

import logging
import re
import time

from app.core.database import AsyncSessionLocal
from app.core.identity import user_by_identity
from app.models.models import User
from app.services import join as joinsvc
from app.services.max_svc.buttons import render_max_keyboard
from app.services.notify import NotifyButton, html_to_max_text

logger = logging.getLogger(__name__)

JOIN_TYPED_TTL_SEC = 8 * 60
# max_id → (expires_monotonic, invite_token)
_typed_pending: dict[int, tuple[float, str]] = {}

_JOIN_START_RE = re.compile(r"(?:^|\s|/start\s+)join_([A-Za-z0-9_-]{4,40})\b", re.I)


def extract_join_token(text: str | None, payload: str | None = None) -> str | None:
    """Достаёт токен из start-payload / текста (bot_started payload или «/start join_…»)."""
    for raw in (payload, text):
        if not raw:
            continue
        s = str(raw).strip()
        if s.startswith("join_"):
            tok = s.removeprefix("join_").split()[0].strip()
            return tok or None
        m = _JOIN_START_RE.search(s)
        if m:
            return m.group(1)
    return None


def set_typed_pending(max_id: int, token: str) -> None:
    _typed_pending[max_id] = (time.monotonic() + JOIN_TYPED_TTL_SEC, token)


def pop_typed_pending(max_id: int) -> str | None:
    row = _typed_pending.pop(max_id, None)
    if not row:
        return None
    exp, token = row
    if time.monotonic() > exp:
        return None
    return token


def clear_typed_pending(max_id: int) -> None:
    _typed_pending.pop(max_id, None)


def _page_url(token: str) -> str | None:
    return joinsvc.page_invite_link(token)


def _roster_attachments(token: str, free: list[User]) -> list:
    rows: list[list[NotifyButton]] = []
    for u in free[:40]:
        # payload ≤128: max:join:p:<token>:<id>
        rows.append([NotifyButton(
            text=(u.full_name or "?")[:40],
            callback=f"max:join:p:{token}:{u.id}",
        )])
    rows.append([NotifyButton(text="🙋 Меня нет в списке", callback=f"max:join:new:{token}")])
    page = _page_url(token)
    if page:
        rows.append([NotifyButton(text="📱 Выбрать в дневнике", url=page)])
    rows.append([NotifyButton(text="✖ Отмена", callback="max:join:cancel")])
    return render_max_keyboard(rows) or []


async def start_join(svc, max_id: int, token: str, *, display_name: str = "") -> None:
    """Показ ростера или Mini App после deep-link join_<token>."""
    key = f"max:{max_id}"
    if joinsvc.bad_token_limiter.blocked(key):
        await svc.send_message(max_id, "Слишком много неверных ссылок. Попробуй позже.")
        return

    async with AsyncSessionLocal() as db:
        linked = await user_by_identity(db, "max", str(max_id))
        if linked:
            await svc.send_message(
                max_id,
                f"Ты уже в системе как {linked.full_name}. Ссылка-приглашение не нужна.",
                open_app=True,
            )
            return
        group = await joinsvc.group_by_token(db, token)
        if group is None or group.join_mode == "off":
            joinsvc.bad_token_limiter.record(key)
            await svc.send_message(max_id, "Ссылка недействительна или отключена. Попроси старосту актуальную.")
            return
        free = await joinsvc.roster(db, group.name)

    clear_typed_pending(max_id)
    text = html_to_max_text(
        f"👋 <b>Привет!</b> Кабинет <b>ВВФ МТУСИ</b>.\n"
        f"Группа: <b>{group.name}</b>\n\n"
        + ("Выбери себя в списке:" if free else "Свободных мест в списке нет — нажми «Меня нет в списке» "
           "или открой дневник.")
    )
    await svc.send_message(max_id, text, attachments=_roster_attachments(token, free))


async def handle_join_callback(svc, max_id: int, payload: str) -> bool:
    """True — это join-callback (даже если пользователь ещё не привязан)."""
    p = (payload or "").strip()
    if p.startswith("join:"):
        p = "max:" + p
    if not p.startswith("max:join:"):
        return False

    if p == "max:join:cancel":
        clear_typed_pending(max_id)
        await svc.send_message(max_id, "Отменено. Ссылка остаётся рабочей — можно открыть её снова.")
        return True

    parts = p.split(":")
    # max:join:new:<token>  |  max:join:p:<token>:<uid>
    if len(parts) >= 4 and parts[2] == "new":
        token = parts[3]
        set_typed_pending(max_id, token)
        page = _page_url(token)
        btns = [[NotifyButton(text="✖ Отмена", callback="max:join:cancel")]]
        if page:
            btns.insert(0, [NotifyButton(text="📱 Указать в дневнике", url=page)])
        await svc.send_message(
            max_id,
            f"Введи фамилию, имя и отчество полностью одним сообщением "
            f"(до {JOIN_TYPED_TTL_SEC // 60} мин) — староста подтвердит заявку.",
            attachments=render_max_keyboard(btns),
        )
        return True

    if len(parts) >= 5 and parts[2] == "p":
        token, uid_s = parts[3], parts[4]
        if not uid_s.isdigit():
            await svc.send_message(max_id, "Некорректный выбор.")
            return True
        await _finish(svc, max_id, token, user_id=int(uid_s), typed="")
        return True

    await svc.send_message(max_id, "Неизвестная кнопка вступления. Открой ссылку заново.")
    return True


async def consume_typed_text(svc, max_id: int, text: str) -> bool:
    """True — текст съеден как ФИО для join."""
    token = pop_typed_pending(max_id)
    if not token:
        return False
    typed = (text or "").strip()
    if typed.startswith("/"):
        set_typed_pending(max_id, token)  # не сжигаем на команды
        return False
    if len(typed) < 5:
        set_typed_pending(max_id, token)
        await svc.send_message(max_id, "Введи фамилию и имя полностью (минимум 5 символов).")
        return True
    await _finish(svc, max_id, token, user_id=None, typed=typed)
    return True


async def _finish(svc, max_id: int, token: str, *, user_id: int | None, typed: str) -> None:
    clear_typed_pending(max_id)
    name = f"max:{max_id}"
    async with AsyncSessionLocal() as db:
        if await user_by_identity(db, "max", str(max_id)):
            await svc.send_message(max_id, "Этот аккаунт MAX уже привязан. Открой дневник.", open_app=True)
            return
        group = await joinsvc.group_by_token(db, token)
        if group is None:
            await svc.send_message(max_id, "Группа не найдена. Попроси у старосты новую ссылку.")
            return
        try:
            kind, new_user, req = await joinsvc.submit_join(
                db, group, max_id, name, user_id, typed, provider="max",
            )
        except joinsvc.JoinError as e:
            await svc.send_message(max_id, f"⚠️ {e}")
            return

        if kind == "approved" and new_user:
            await svc.send_message(
                max_id,
                f"🎉 Готово! Ты в группе {new_user.group_name} как {new_user.full_name}.",
            )
            await svc.send_linked_welcome(max_id, new_user)
            return

        target = await db.get(User, req.user_id) if req and req.user_id else None
        who = joinsvc.request_title(req, target) if req else "?"
    await svc.send_message(
        max_id,
        "📨 Заявка отправлена старосте. Как только её подтвердят — напишем сюда.",
        open_app=True,
    )
    try:
        await joinsvc.notify_approvers(req, who)
    except Exception:  # noqa: BLE001
        logger.info("max join: notify approvers failed", exc_info=True)


async def notify_applicant(req, notice: str) -> None:
    """После approve/reject — пуш в MAX, если заявка с provider=max."""
    if getattr(req, "provider", "telegram") != "max" or not req.tg_id:
        return
    try:
        from app.services.max_svc import get_max_service
        await get_max_service().send_message(int(req.tg_id), notice, open_app=True)
    except Exception:  # noqa: BLE001
        logger.info("max join: notify applicant failed", exc_info=True)
