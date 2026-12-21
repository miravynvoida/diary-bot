"""Тонкий клиент Bot API мессенджера MAX (platform-api2.max.ru).

Telegram этим модулем не пользуется. Токен передаётся заголовком Authorization,
не query-параметром. В один чат — не больше двух сообщений в секунду.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import ssl
from pathlib import Path

import httpx

from app.core.config import MAX_API_BASE, MAX_BOT_TOKEN, MAX_WEBHOOK_SECRET

logger = logging.getLogger(__name__)

_UPDATES = ["message_created", "bot_started", "message_callback"]
# platform-api2.max.ru подписан НУЦ Минцифры. Этого корня нет в certifi и в python:3.11-slim.
# Отпечаток с gosuslugi.ru/crt, действует до 2032-02-27. Доверяем ему только клиент MAX.
_CA_PATH = Path(__file__).resolve().parents[2] / "certs" / "russian_trusted_root_ca.pem"
_CA_SHA256 = "D26D2D0231B7C39F92CC738512BA54103519E4405D68B5BD703E9788CA8ECF31"
_SSL: ssl.SSLContext | None = None
_HTTP: httpx.AsyncClient | None = None
_HTTP_LOCK = asyncio.Lock()
# Сырой text MAX ≤ 4000. Режем по строке раньше, чтобы не рубить Markdown посередине маркера.
_TEXT_LIMIT = 4000
_CHUNK_AT = 3800
_FORMAT_HINTS = ("format", "parse", "markdown", "markup", "entity", "формат")


def tls_note() -> str:
    if _ca_ok():
        return "→ MAX TLS: сертификат Минцифры подключён"
    return "⚠️ MAX TLS: сертификат Минцифры не подключён, запросы к API отвалятся"


def _ca_ok() -> bool:
    if not _CA_PATH.is_file():
        logger.warning("MAX CA file missing: %s", _CA_PATH)
        return False
    try:
        der = ssl.PEM_cert_to_DER_cert(_CA_PATH.read_text())
    except Exception as e:  # noqa: BLE001
        logger.warning("MAX CA file is not a PEM certificate: %r", e)
        return False
    digest = hashlib.sha256(der).hexdigest().upper()
    if digest != _CA_SHA256:
        logger.warning("MAX CA fingerprint mismatch: %s", digest)
        return False
    return True


def _ssl_context() -> ssl.SSLContext:
    """Обычные корни плюс Russian Trusted Root CA. Telegram этот контекст не использует."""
    global _SSL
    if _SSL is not None:
        return _SSL
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        pass
    if _ca_ok():
        ctx.load_verify_locations(cafile=str(_CA_PATH))
    _SSL = ctx
    return _SSL


async def _http() -> httpx.AsyncClient:
    """Один клиент на процесс: TLS Минцифры и пул соединений. Таймаут — на каждый запрос."""
    global _HTTP
    if _HTTP is not None and not _HTTP.is_closed:
        return _HTTP
    async with _HTTP_LOCK:
        if _HTTP is None or _HTTP.is_closed:
            _HTTP = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0, read=90.0),
                verify=_ssl_context(),
            )
        return _HTTP


async def aclose() -> None:
    """Закрыть общий клиент. Вызывается из lifespan run.py."""
    global _HTTP
    client = _HTTP
    _HTTP = None
    if client is not None and not client.is_closed:
        await client.aclose()


def _format_error(status: int, body: str) -> bool:
    if status != 400:
        return False
    low = (body or "").lower()
    return any(hint in low for hint in _FORMAT_HINTS)


def _cut_at(text: str, limit: int) -> int:
    """Граница куска: перевод строки, не середина `**`."""
    if len(text) <= limit:
        return len(text)
    cut = text.rfind("\n", 0, limit)
    if cut < 1:
        cut = limit
    head = text[:cut]
    if head.count("**") % 2 == 1:
        mark = head.rfind("**")
        nl = head.rfind("\n", 0, mark)
        if nl > 0:
            return nl
    return cut


def split_text(text: str) -> list[str]:
    """Несколько сообщений ≤ 4000, разрез по строкам. Пустой текст — один пустой кусок."""
    rest = text or ""
    if len(rest) <= _TEXT_LIMIT:
        return [rest]
    out: list[str] = []
    while rest:
        if len(rest) <= _TEXT_LIMIT:
            out.append(rest)
            break
        cut = _cut_at(rest, _CHUNK_AT)
        piece = rest[:cut].rstrip()
        rest = rest[cut:].lstrip("\n")
        if piece:
            out.append(piece)
        elif cut <= 0:
            out.append(rest[:_TEXT_LIMIT])
            rest = rest[_TEXT_LIMIT:]
    return out or [""]


def _fit_one(text: str) -> str:
    """Одно сообщение (редактирование): хвост отрезается по строке, не по середине маркера."""
    chunks = split_text(text)
    if len(chunks) <= 1:
        return chunks[0]
    note = "\n…"
    head = chunks[0]
    if len(head) + len(note) <= _TEXT_LIMIT:
        return head + note
    return head[: _TEXT_LIMIT - len(note)] + note


def enabled() -> bool:
    return bool(MAX_BOT_TOKEN)


def _headers() -> dict[str, str]:
    return {"Authorization": MAX_BOT_TOKEN, "Content-Type": "application/json"}


async def get_me() -> dict | None:
    """GET /me — ник и id бота (для open_app.web_app)."""
    if not enabled():
        return None
    try:
        client = await _http()
        r = await client.get(f"{MAX_API_BASE}/me", headers=_headers(), timeout=15)
        if r.status_code >= 400:
            logger.info("max /me failed: %s %s", r.status_code, r.text[:200])
            return None
        data = r.json() if r.content else {}
        return data if isinstance(data, dict) else None
    except Exception as e:  # noqa: BLE001
        logger.info("max /me failed: %r", e)
        return None


async def _post_message(
    user_id: int,
    text: str,
    attachments: list | None,
    *,
    fmt: str | None,
    stage: int,
    fmt_dropped: bool,
) -> bool:
    """Один POST /messages. 400 из-за markdown → повтор без format; кнопки снимаем отдельно."""
    body: dict = {"text": (text or "")[:_TEXT_LIMIT]}
    if fmt:
        body["format"] = fmt
    if attachments:
        body["attachments"] = attachments
    client = await _http()
    r = await client.post(
        f"{MAX_API_BASE}/messages",
        params={"user_id": user_id},
        headers=_headers(),
        json=body,
        timeout=15,
    )
    if r.status_code < 400:
        return True
    err = r.text[:300]
    logger.warning("max send rejected: %s %s", r.status_code, err)
    # С кнопками сначала сбрасываем markdown: иначе 400 из-за format убивает всю клавиатуру.
    if attachments and fmt and not fmt_dropped:
        logger.warning("max send: повтор без format, клавиатуру оставляем")
        return await _post_message(
            user_id, text, attachments, fmt=None, stage=stage, fmt_dropped=True,
        )
    if fmt and not fmt_dropped and _format_error(r.status_code, r.text):
        logger.warning("max send: повтор без format (parse/markdown)")
        return await _post_message(
            user_id, text, attachments, fmt=None, stage=stage, fmt_dropped=True,
        )
    if attachments and stage == 0:
        from app.services.max_svc.buttons import strip_open_app_buttons
        stripped = strip_open_app_buttons(attachments)
        if stripped and stripped != attachments:
            logger.warning("max send: повтор без open_app, callback-кнопки оставляем")
            return await _post_message(
                user_id, text, stripped, fmt=None, stage=1, fmt_dropped=True,
            )
        return await _post_message(
            user_id, text, None, fmt=None, stage=2, fmt_dropped=True,
        )
    if attachments and stage == 1:
        logger.warning("max send: клавиатура всё ещё отклонена, отправляем текст")
        return await _post_message(
            user_id, text, None, fmt=None, stage=2, fmt_dropped=True,
        )
    return False


async def send_message(
    user_id: int,
    text: str,
    *,
    attachments: list | None = None,
    _retry_stage: int = 0,
) -> bool:
    """Личное сообщение. format=markdown; длинный текст режется по строкам, не посередине `**`.

    При 400 с намёком на parse/format — один повтор без format.
    Кнопки: сначала убираем open_app (частая ошибка без web_app), callback-ряды остаются.
    `_retry_stage` оставлен для старых вызовов; повтор теперь внутри `_post_message`.
    """
    if not enabled() or not user_id:
        return False
    pieces = split_text(text) if _retry_stage == 0 else [(text or "")[:_TEXT_LIMIT]]
    try:
        for i, piece in enumerate(pieces):
            if i:
                # Первый кусок уже прошёл троттлинг MaxService; следующие — не чаще 2 msg/s на чат.
                try:
                    from app.services.max_svc import get_max_service
                    await get_max_service().throttle.acquire(user_id)
                except Exception:  # noqa: BLE001
                    pass
            atts = attachments if i == 0 else None
            # С inline_keyboard markdown часто даёт 400 → кнопки пропадают; с кнопками — plain без **.
            if atts:
                piece = piece.replace("**", "").replace("__", "").replace("~~", "")
                fmt = None
            else:
                fmt = "markdown"
            ok = await _post_message(
                user_id, piece, atts, fmt=fmt, stage=_retry_stage, fmt_dropped=False,
            )
            if not ok:
                return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("max send failed: %r", e)
        return False


async def edit_message(
    message_id: str,
    text: str,
    *,
    attachments: list | None = None,
    fmt: str | None = "markdown",
    _fmt_dropped: bool = False,
) -> bool:
    """PUT /messages?message_id= — правка того же сообщения. attachments=None не трогает клавиатуру."""
    if not enabled() or not message_id:
        return False
    body_text = _fit_one(text)
    use_fmt = fmt
    if attachments is not None:
        # Как в send_message: markdown + keyboard часто = 400
        body_text = body_text.replace("**", "").replace("__", "").replace("~~", "")
        use_fmt = None
    body: dict = {"text": body_text}
    if use_fmt:
        body["format"] = use_fmt
    if attachments is not None:
        body["attachments"] = attachments
    try:
        client = await _http()
        r = await client.put(
            f"{MAX_API_BASE}/messages",
            params={"message_id": message_id},
            headers=_headers(),
            json=body,
            timeout=15,
        )
        if r.status_code < 400:
            return True
        err = r.text[:300]
        logger.warning("max edit rejected: %s %s", r.status_code, err)
        if use_fmt and not _fmt_dropped and (_format_error(r.status_code, r.text) or attachments is not None):
            return await edit_message(
                message_id, text, attachments=attachments, fmt=None, _fmt_dropped=True,
            )
        return False
    except Exception as e:  # noqa: BLE001
        logger.info("max edit failed: %r", e)
        return False


async def delete_message(message_id: str) -> bool:
    """DELETE /messages?message_id= — убрать сообщение бота в диалоге."""
    if not enabled() or not message_id:
        return False
    try:
        client = await _http()
        r = await client.delete(
            f"{MAX_API_BASE}/messages",
            params={"message_id": message_id},
            headers=_headers(),
            timeout=15,
        )
        if r.status_code < 400:
            return True
        logger.info("max delete rejected: %s %s", r.status_code, r.text[:200])
        return False
    except Exception as e:  # noqa: BLE001
        logger.info("max delete failed: %r", e)
        return False


async def send_text(user_id: int, text: str, *, open_app: bool = False) -> bool:
    """Личное сообщение. open_app — кнопка мини-приложения (нужен MAX_BOT_USERNAME) или link."""
    atts = None
    if open_app:
        from app.services.max_svc.buttons import _open_diary_button
        atts = [{
            "type": "inline_keyboard",
            "payload": {"buttons": [[_open_diary_button()]]},
        }]
    return await send_message(user_id, text, attachments=atts)


async def answer_callback(
    callback_id: str,
    notification: str = "",
    *,
    message: dict | None = None,
) -> bool:
    """POST /answers. message=NewMessageBody — правит исходное сообщение с кнопкой (как edit в TG)."""
    if not enabled() or not callback_id:
        return False
    body: dict = {}
    if notification is not None:
        body["notification"] = (notification or "Ок")[:200]
    if message is not None:
        body["message"] = message
    try:
        client = await _http()
        r = await client.post(
            f"{MAX_API_BASE}/answers",
            params={"callback_id": callback_id},
            headers=_headers(),
            json=body or {"notification": "Ок"},
            timeout=10,
        )
        if r.status_code >= 400:
            logger.warning("max answer failed: %s %s", r.status_code, r.text[:300])
            return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("max answer failed: %r", e)
        return False


async def get_updates(marker: int | None, timeout: int = 25) -> tuple[list, int | None]:
    """Long polling. marker=None — только ещё не отданные события. Нельзя вместе с вебхуком."""
    params: dict = {
        "timeout": timeout,
        "limit": 50,
        "types": "message_created,bot_started,message_callback",
    }
    if marker is not None:
        params["marker"] = marker
    client = await _http()
    r = await client.get(
        f"{MAX_API_BASE}/updates",
        params=params,
        headers=_headers(),
        timeout=timeout + 15,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code} {r.text[:300]}")
    data = r.json()
    updates = data.get("updates") if isinstance(data, dict) else None
    next_marker = data.get("marker") if isinstance(data, dict) else None
    return (updates or []), next_marker


async def list_subscriptions() -> list[dict]:
    """GET /subscriptions — список активных вебхуков."""
    if not enabled():
        return []
    try:
        client = await _http()
        r = await client.get(f"{MAX_API_BASE}/subscriptions", headers=_headers(), timeout=15)
        if r.status_code >= 400:
            logger.info("max subscriptions: %s %s", r.status_code, r.text[:200])
            return []
        data = r.json() if r.content else {}
        subs = data.get("subscriptions") if isinstance(data, dict) else None
        return list(subs or [])
    except Exception as e:  # noqa: BLE001
        logger.info("max list_subscriptions failed: %r", e)
        return []


async def clear_subscriptions() -> None:
    """Снимает вебхуки, иначе GET /updates молчит: MAX не отдаёт события двум способам сразу."""
    if not enabled():
        return
    try:
        client = await _http()
        for sub in await list_subscriptions():
            url = (sub or {}).get("url")
            if not url:
                continue
            d = await client.delete(
                f"{MAX_API_BASE}/subscriptions", params={"url": url}, headers=_headers(), timeout=15,
            )
            logger.info("max unsubscribe %s → %s", url, d.status_code)
    except Exception as e:  # noqa: BLE001
        logger.info("max unsubscribe failed: %r", e)


async def subscribe(webhook_url: str) -> bool:
    """Регистрирует вебхук. Пока подписка активна, long polling MAX для этого бота не работает."""
    if not enabled() or not MAX_WEBHOOK_SECRET or not webhook_url.startswith("https://"):
        return False
    body = {"url": webhook_url, "update_types": _UPDATES, "secret": MAX_WEBHOOK_SECRET}
    try:
        client = await _http()
        r = await client.post(
            f"{MAX_API_BASE}/subscriptions", headers=_headers(), json=body, timeout=15,
        )
        ok = r.status_code < 400 and "false" not in r.text[:80].lower()
        if not ok:
            logger.warning("MAX webhook не зарегистрирован: %s %s", r.status_code, r.text[:300])
        return ok
    except Exception as e:  # noqa: BLE001
        logger.warning("MAX webhook не зарегистрирован: %r", e)
        return False


# Команды меню MAX (без слэша в name). /auth должен быть в списке, иначе клиент шлёт «/auth Описание».
_DEFAULT_COMMANDS = [
    {"name": "start", "description": "Открыть дневник"},
    {"name": "auth", "description": "Код для сайта и Telegram"},
    {"name": "menu", "description": "Главное меню"},
    {"name": "schedule", "description": "Расписание"},
    {"name": "hw", "description": "Домашние задания"},
    {"name": "grades", "description": "Оценки"},
    {"name": "attendance", "description": "Опрос посещаемости"},
    {"name": "help", "description": "Помощь"},
]


async def patch_commands(commands: list[dict] | None = None) -> bool:
    """PATCH /me/commands — список slash-команд в клиенте MAX."""
    if not enabled():
        return False
    body = {"commands": commands if commands is not None else _DEFAULT_COMMANDS}
    try:
        client = await _http()
        r = await client.patch(
            f"{MAX_API_BASE}/me/commands",
            headers=_headers(),
            json=body,
            timeout=15,
        )
        if r.status_code >= 400:
            logger.warning("MAX patch commands: %s %s", r.status_code, r.text[:300])
            return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("MAX patch commands failed: %r", e)
        return False
