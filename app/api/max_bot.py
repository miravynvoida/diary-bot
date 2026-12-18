"""Бот MAX: вебхук или long polling.

Один аккаунт студента: вход через join-ссылку / ФИО+личный код / одноразовый код (/auth).
Код один на сайт, Telegram и MAX.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.core.config import MAX_WEBHOOK_SECRET
from app.core.database import AsyncSessionLocal
from app.core.identity import consume_link_code, login_limiter, max_enabled, user_by_identity
from app.models.models import UserIdentity
from app.services.max_svc import get_max_service
from app.services.max_svc.commands import (
    clean_text,
    command_token,
    is_auth_command,
    is_start_command,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/max", tags=["MAX"])

_DIGITS = re.compile(r"^\d{8}$")


def _secret_ok(header: str | None) -> bool:
    if not MAX_WEBHOOK_SECRET or not header:
        return False
    return hmac.compare_digest(header, MAX_WEBHOOK_SECRET)


def _sender(update: dict) -> tuple[int | None, str, str | None, str | None]:
    """(user_id, текст, callback_id, callback_payload).

    Для bot_started payload deep-link (`join_<token>`) кладём во второй элемент как текст
    (и дублируем в callback_payload-слоте не нужно — start_payload отдельным полем в handle).
    """
    kind = str(update.get("update_type") or "")
    if kind == "bot_started":
        user = update.get("user") or {}
        uid = user.get("user_id") or update.get("chat_id")
        # MAX: payload / start_payload / chat.payload — в зависимости от версии API
        start = (
            update.get("payload")
            or update.get("start_payload")
            or (update.get("chat") or {}).get("payload")
            or ""
        )
        text = str(start).strip() or "/start"
        return (int(uid) if uid else None), text, None, None
    if kind == "message_callback":
        cb = update.get("callback") or {}
        user = cb.get("user") or update.get("user") or {}
        uid = user.get("user_id")
        payload = cb.get("payload") or update.get("payload") or ""
        return (
            (int(uid) if uid else None),
            "",
            str(cb.get("callback_id") or "") or None,
            str(payload or ""),
        )
    msg = update.get("message") or {}
    sender = msg.get("sender") or {}
    uid = sender.get("user_id")
    body = msg.get("body") or {}
    text = body.get("text") if isinstance(body, dict) else None
    if text is None:
        text = msg.get("text") or ""
    return (int(uid) if uid else None), str(text or "").strip(), None, None


def _split_fio_code(text: str) -> tuple[str, str] | None:
    parts = text.split()
    if len(parts) < 2:
        return None
    code = parts[-1].strip()
    if not re.fullmatch(r"[0-9A-Za-zА-Яа-яЁё]{4,16}", code):
        return None
    fio = " ".join(parts[:-1]).strip()
    return (fio, code) if len(fio) >= 3 else None


async def _attach(db, user_id: int, max_id: int) -> str | None:
    """None — привязано. Иначе текст ошибки для пользователя."""
    ext = str(max_id)
    taken = (await db.execute(
        select(UserIdentity).where(UserIdentity.provider == "max", UserIdentity.external_id == ext)
    )).scalar_one_or_none()
    if taken and taken.user_id != user_id:
        return "Этот аккаунт MAX уже привязан к другому студенту."
    mine = (await db.execute(
        select(UserIdentity).where(UserIdentity.provider == "max", UserIdentity.user_id == user_id)
    )).scalar_one_or_none()
    if mine and mine.external_id != ext:
        return "К этому студенту уже привязан другой аккаунт MAX. Попросите старосту сбросить привязку."
    if not mine:
        from datetime import datetime
        db.add(UserIdentity(user_id=user_id, provider="max", external_id=ext, last_seen_at=datetime.utcnow()))
        await db.commit()
    return None


_WELCOME = (
    "Это электронный дневник ВВФ МТУСИ (тот же аккаунт, что в Telegram).\n\n"
    "Как войти:\n"
    "• ссылка-приглашение группы,\n"
    "• ФИО и личный код через пробел,\n"
    "• или 8-значный код из Telegram (/auth) — пришлите его сюда одним сообщением.\n\n"
    "После входа в MAX команда /auth выдаст код для сайта и Telegram."
)


def _is_free_text(text: str) -> bool:
    """Не считать попыткой входа: пусто, /start, помощь/меню."""
    t = clean_text(text)
    if not t:
        return True
    if is_start_command(t):
        return True
    tok = command_token(t)
    return tok in ("/help", "/menu", "help", "menu", "меню", "помощь")


_BACKGROUND: set[asyncio.Task] = set()


async def _handle_safe(update: dict) -> None:
    try:
        await _handle(update)
    except Exception:
        logger.exception("max webhook")


def _spawn(update: dict) -> None:
    task = asyncio.create_task(_handle_safe(update))
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)


async def wait_background() -> None:
    """Дождаться задач вебхука. Нужно тестам: ответ 200 уходит раньше, чем разбор update."""
    while True:
        pending = [t for t in list(_BACKGROUND) if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


def _callback_message_id(update: dict) -> str | None:
    """mid сообщения с кнопкой: message_callback.message.body.mid."""
    msg = update.get("message") if isinstance(update.get("message"), dict) else None
    if not msg:
        return None
    body = msg.get("body") if isinstance(msg.get("body"), dict) else {}
    mid = body.get("mid") or msg.get("mid") or msg.get("message_id")
    return str(mid) if mid else None


@router.post("/webhook")
async def max_webhook(
    request: Request,
    x_max_bot_api_secret: str | None = Header(default=None),
):
    if not max_enabled():
        return JSONResponse({"ok": False}, status_code=404)
    if not _secret_ok(x_max_bot_api_secret):
        return JSONResponse({"ok": False}, status_code=401)
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}
    if not isinstance(update, dict):
        return {"ok": True}

    _spawn(update)
    return {"ok": True}


async def poll_forever() -> None:
    """Слушает MAX сам, без публичного URL. Нужен, когда вебхук не зарегистрирован."""
    from app.services import max_api
    marker: int | None = None
    print("→ MAX long polling: жду сообщения (вебхук не используется)", flush=True)
    while True:
        try:
            updates, next_marker = await max_api.get_updates(marker)
            if next_marker is not None:
                marker = next_marker
            for update in updates:
                if isinstance(update, dict):
                    kind = update.get("update_type") or "?"
                    print(f"← MAX update: {kind}", flush=True)
                    await _handle_safe(update)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ MAX polling: {e}", flush=True)
            await asyncio.sleep(3)


async def _handle(update: dict) -> None:
    from app.api.auth import _is_blocked, _user_by_credentials
    from app.services.max_svc import join_flow

    svc = get_max_service()
    max_id, text, callback_id, cb_payload = _sender(update)

    if callback_id is not None:
        if max_id:
            await svc.handle_callback(max_id, cb_payload or "", callback_id, _callback_message_id(update))
        else:
            await svc.answer_callback(callback_id, "Откройте дневник")
        return

    if not max_id:
        return

    # Deep-link join_<token> (bot_started payload или текст /start join_…)
    join_token = join_flow.extract_join_token(text)
    if join_token:
        await join_flow.start_join(svc, max_id, join_token)
        return

    # Ожидание ФИО после «Меня нет в списке»
    if await join_flow.consume_typed_text(svc, max_id, text):
        return

    async with AsyncSessionLocal() as db:
        user = await user_by_identity(db, "max", str(max_id))
        if user and _is_blocked(user):
            await svc.send_message(max_id, "Аккаунт заблокирован. Напишите старосте.")
            return
        if user:
            # Тонкое меню / pending_action / команды
            handled = await svc.handle_text(max_id, text)
            if not handled:
                await svc.send_linked_welcome(max_id, user)
            return

        key = f"max:{max_id}"
        if is_auth_command(text):
            await svc.send_message(
                max_id,
                "Чтобы получить код /auth, сначала войдите в MAX "
                "(ссылка группы, «ФИО код» или 8-значный код из Telegram).\n\n" + _WELCOME,
            )
            return
        if _is_free_text(text):
            await svc.send_message(max_id, _WELCOME)
            return
        if login_limiter.blocked(key):
            await svc.send_message(max_id, "Слишком много попыток. Подождите 10 минут.")
            return

        from app.core.entry_code import check_and_consume

        linked = None
        raw = clean_text(text)
        digits = re.sub(r"\D", "", raw or "")
        attempted = False
        personal_code = None
        if _DIGITS.fullmatch(digits or "") and len(digits) == 8:
            attempted = True
            linked = await consume_link_code(db, digits)
        else:
            pair = _split_fio_code(raw)
            if pair:
                attempted = True
                linked = await _user_by_credentials(db, pair[0], pair[1])
                personal_code = pair[1]

        if not attempted:
            await svc.send_message(max_id, _WELCOME)
            return
        if linked is None:
            login_limiter.record(key)
            await svc.send_message(max_id, "Неверный код. " + _WELCOME)
            return
        if _is_blocked(linked):
            await svc.send_message(max_id, "Аккаунт заблокирован. Напишите старосте.")
            return
        if personal_code:
            cerr = check_and_consume(linked, personal_code, "max")
            if cerr == "used":
                await svc.send_message(
                    max_id,
                    "Код входа уже использован в MAX. Войдите через дневник или одноразовый код из бота (/auth).",
                )
                return
        err = await _attach(db, linked.id, max_id)
        if err:
            await svc.send_message(max_id, err)
            return
        await db.commit()
        await svc.send_message(
            max_id,
            f"Готово, {linked.full_name}. Аккаунт общий для MAX и Telegram.",
        )
        await svc.send_linked_welcome(max_id, linked)
