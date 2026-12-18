"""Каналы доставки уведомлений (Telegram / MAX).

Все пользовательские пуши (тик, дайджест, ДЗ, объявления, тикеты, опрос, рассылка)
идут через `notify_user`: один логический пуш → доставка во все привязанные каналы.
Дедуп (`notif_once`) остаётся снаружи — один раз на событие, потом `notify_user`.

Текст обычно HTML (как в aiogram ParseMode.HTML). Telegram получает HTML как есть;
MaxChannel конвертирует HTML → упрощённый Markdown/plain. Кнопки — опциональный
универсальный payload (`NotifyButton`), каждый канал рендерит сам.
"""
from __future__ import annotations

import html as html_lib
import logging
import re
from dataclasses import dataclass
from typing import Protocol, Sequence

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.models import User, UserIdentity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NotifyButton:
    """Универсальная кнопка. Ровно одно из: callback / url / open_app."""
    text: str
    callback: str | None = None
    url: str | None = None
    open_app: bool = False


ButtonRows = Sequence[Sequence[NotifyButton]]


class Channel(Protocol):
    name: str

    async def send(
        self, external_id: str, text: str, buttons: ButtonRows | None = None,
    ) -> bool: ...


_TAG_RE = re.compile(r"</?(?:b|strong|i|em|u|s|strike|del|code|pre|tg-spoiler)(?:\s[^>]*)?>", re.I)
_A_RE = re.compile(r'<a\s+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.I | re.S)
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_BLOCK_RE = re.compile(r"</?(?:p|div|li|ul|ol|h[1-6])(?:\s[^>]*)?>", re.I)
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_HTMLISH_RE = re.compile(r"</?[a-zA-Z]")
# В Markdown MAX нет экранирования. В пользовательском тексте (имена, предметы) глушим маркеры,
# сами теги <b>/<i> превращаем в **/* уже после этого. Готовый markdown без HTML не трогаем.
_MD_PLAIN = str.maketrans({"*": "∗", "_": "‗", "`": "'", "~": "∼", "[": "［", "]": "］"})


def _neutralize_md(text: str) -> str:
    return text.translate(_MD_PLAIN)


def html_to_max_text(text: str) -> str:
    """HTML (Telegram) → Markdown MAX: **bold**, *italic*, `code`, [ссылка](url).

    Уже готовый markdown (без тегов) не переписываем. Длину здесь не режем:
    лимит 4000 и разрез по строкам — в max_api.split_text, списки меню — отдельно.
    """
    if not text:
        return ""
    s = text.replace("\r\n", "\n")
    s = _BR_RE.sub("\n", s)
    s = _BLOCK_RE.sub("\n", s)
    has_html = bool(_HTMLISH_RE.search(s))
    if has_html:
        parts = re.split(r"(<[^>]+>)", s)
        s = "".join(
            p if p.startswith("<") and p.endswith(">") else _neutralize_md(p)
            for p in parts
        )

        def _link(m: re.Match) -> str:
            url, label = m.group(1), m.group(2)
            label_plain = _neutralize_md(_ANY_TAG_RE.sub("", label).strip() or url)
            safe_url = url.replace(" ", "%20").replace(")", "%29")
            return f"[{label_plain}]({safe_url})"

        s = _A_RE.sub(_link, s)
        s = re.sub(r"</?(?:b|strong)(?:\s[^>]*)?>", "**", s, flags=re.I)
        s = re.sub(r"</?(?:i|em)(?:\s[^>]*)?>", "*", s, flags=re.I)
        s = re.sub(r"</?(?:s|strike|del)(?:\s[^>]*)?>", "~~", s, flags=re.I)
        s = re.sub(r"</?(?:code|pre)(?:\s[^>]*)?>", "`", s, flags=re.I)
        s = _TAG_RE.sub("", s)
        s = _ANY_TAG_RE.sub("", s)
    s = html_lib.unescape(s)
    lines = [ln.rstrip() for ln in s.split("\n")]
    out: list[str] = []
    blank = 0
    for ln in lines:
        if not ln.strip():
            blank += 1
            if blank <= 1:
                out.append("")
        else:
            blank = 0
            out.append(ln)
    return "\n".join(out).strip()


def _tg_inline_keyboard(buttons: ButtonRows):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    rows = []
    for row in buttons:
        cells = []
        for b in row:
            if b.open_app:
                # В Telegram open_app нет — пропускаем или url на WEBAPP
                from app.core.config import WEBAPP_URL
                if WEBAPP_URL:
                    cells.append(InlineKeyboardButton(text=b.text[:64], url=WEBAPP_URL))
                continue
            if b.url:
                cells.append(InlineKeyboardButton(text=b.text[:64], url=b.url))
            elif b.callback:
                cells.append(InlineKeyboardButton(text=b.text[:64], callback_data=b.callback[:64]))
        if cells:
            rows.append(cells)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


class TelegramChannel:
    name = "telegram"

    async def send(
        self, external_id: str, text: str, buttons: ButtonRows | None = None,
    ) -> bool:
        from app.bot.loader import bot
        try:
            kb = _tg_inline_keyboard(buttons) if buttons else None
            await bot.send_message(chat_id=int(external_id), text=text, reply_markup=kb)
            return True
        except Exception as e:  # noqa: BLE001
            logger.info("telegram send failed: %r", e)
            return False


class MaxChannel:
    """Личное сообщение от бота MAX. Троттлинг и кнопки — через MaxService / max_api."""
    name = "max"

    async def send(
        self, external_id: str, text: str, buttons: ButtonRows | None = None,
    ) -> bool:
        try:
            from app.services.max_svc import get_max_service
            svc = get_max_service()
            return await svc.send_message(int(external_id), html_to_max_text(text), buttons=buttons)
        except Exception as e:  # noqa: BLE001
            logger.info("max send failed: %r", e)
            return False


CHANNELS: dict[str, Channel] = {
    "telegram": TelegramChannel(),
    "max": MaxChannel(),
}


def _files_links_footer(files_json: str | None) -> str:
    """Для MAX (и фолбэка): список ссылок на вложения, если есть публичный URL."""
    from app.services.tg_files import parse_files

    items = parse_files(files_json)
    if not items:
        return ""
    lines: list[str] = []
    for f in items:
        name = (f.get("name") or "файл").strip()
        url = (f.get("url") or f.get("public_url") or "").strip()
        if url:
            lines.append(f"• <a href=\"{html_lib.escape(url)}\">{html_lib.escape(name)}</a>")
        else:
            lines.append(f"• {html_lib.escape(name)}")
    if not lines:
        return ""
    return "\n\n📎 Вложения:\n" + "\n".join(lines)


async def notify_user(
    user: User,
    text: str,
    *,
    buttons: ButtonRows | None = None,
    files_json: str | None = None,
) -> list[str]:
    """Один логический пуш → все привязанные платформы. Возвращает список успешных каналов.

    files_json — JSON-список вложений (как у ДЗ/материалов). Telegram получает файлы через
    send_files; MAX — ссылки в тексте (пока нет media upload в клиенте).
    """
    targets: list[tuple[str, str]] = []
    if user.tg_id:
        targets.append(("telegram", str(user.tg_id)))
    # Без id (админ только из ADMIN_IDS, строка ещё не создана) нельзя искать identities:
    # user_id IS NULL зацепил бы чужие непривязанные записи.
    if getattr(user, "id", None):
        try:
            async with AsyncSessionLocal() as db:
                idents = (
                    await db.execute(select(UserIdentity).where(UserIdentity.user_id == user.id))
                ).scalars().all()
                for ident in idents:
                    if ident.provider in CHANNELS:
                        targets.append((ident.provider, ident.external_id))
        except Exception as e:  # noqa: BLE001
            logger.info("notify_user identities: %r", e)

    max_text = text + _files_links_footer(files_json) if files_json else text

    # Уникальные (provider, ext) — на случай дублей
    seen: set[tuple[str, str]] = set()
    delivered: list[str] = []
    for provider, ext in targets:
        key = (provider, ext)
        if key in seen:
            continue
        seen.add(key)
        channel = CHANNELS.get(provider)
        if not channel:
            continue
        try:
            body = max_text if provider == "max" else text
            ok = await channel.send(ext, body, buttons)
            if ok and provider == "telegram" and files_json:
                try:
                    from app.bot.loader import bot
                    from app.services.tg_files import send_files

                    await send_files(bot, int(ext), files_json)
                except Exception as e:  # noqa: BLE001
                    logger.info("notify telegram files failed: %r", e)
        except Exception as e:  # noqa: BLE001
            logger.info("notify %s failed: %r", provider, e)
            ok = False
        if ok:
            delivered.append(provider)
    return delivered


def attendance_notify_buttons(day_iso: str) -> list[list[NotifyButton]]:
    """Кнопки опроса для всех каналов (callback-префикс att: — Telegram; max:att: — MAX)."""
    d = day_iso.replace("-", "")
    return [
        [NotifyButton(text="✅ Буду на всех", callback=f"att:full:{d}")],
        [
            NotifyButton(text="⏰ Опоздаю", callback=f"att:late:{d}"),
            NotifyButton(text="⚖️ Частично", callback=f"att:partial:{d}"),
        ],
        [NotifyButton(text="❌ Меня не будет", callback=f"att:none:{d}")],
        [NotifyButton(text="📱 Причина в дневнике", open_app=True)],
    ]
