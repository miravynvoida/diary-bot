"""Отправка файлов по file_id / storage_id и служебные функции рассылки (aiogram Bot API)."""
from __future__ import annotations

import asyncio
import json
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import FSInputFile, InlineKeyboardMarkup
from sqlalchemy import select

from app.models.models import User

logger = logging.getLogger(__name__)

SEND_METHODS = {
    "document": "send_document",
    "photo": "send_photo",
    "video": "send_video",
    "audio": "send_audio",
    "animation": "send_animation",
    "voice": "send_voice",
    "video_note": "send_video_note",
}


def parse_files(files_json: str | None) -> list[dict]:
    if not files_json:
        return []
    try:
        data = json.loads(files_json)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _storage_id(f: dict) -> int | None:
    raw = f.get("storage_id") or f.get("storage_file_id")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


async def send_files(bot: Bot, chat_id: int, files_json: str | None) -> int:
    """Отправляет список файлов из JSON (storage_id канон; file_id — кэш TG).

    Порядок: кэш file_id → StoredFile (локально/S3) → внешний url.
    Старые вложения только с file_id без storage_id продолжают работать.
    """
    items = parse_files(files_json)
    if not items:
        return 0

    stored_map: dict[int, object] = {}
    sids = [sid for f in items if (sid := _storage_id(f))]
    if sids:
        try:
            from app.core.database import AsyncSessionLocal
            from app.models.models import StoredFile

            async with AsyncSessionLocal() as session:
                rows = (
                    await session.execute(select(StoredFile).where(StoredFile.id.in_(sids)))
                ).scalars().all()
                stored_map = {r.id: r for r in rows}
        except Exception:
            logger.exception("send_files: не удалось загрузить StoredFile")

    sent = 0
    for f in items:
        caption = f.get("name") or None
        ftype = (f.get("type") or "document").strip().lower()
        method = SEND_METHODS.get(ftype, "send_document")
        file_id = f.get("file_id")
        sid = _storage_id(f)

        # 1) Кэш Telegram file_id (быстрая повторная отправка)
        if file_id:
            try:
                await getattr(bot, method)(
                    chat_id=chat_id,
                    **{method.replace("send_", ""): file_id},
                    caption=caption,
                )
                sent += 1
                continue
            except TelegramAPIError:
                try:
                    await bot.send_document(chat_id=chat_id, document=file_id, caption=caption)
                    sent += 1
                    continue
                except TelegramAPIError:
                    pass

        # 2) Канон: StoredFile (локально или S3 → temp)
        if sid and sid in stored_map:
            row = stored_map[sid]
            tmp_path = None
            try:
                from app.services.file_store import materialize_path

                path, is_temp = await materialize_path(row)
                if is_temp:
                    tmp_path = path
                media = FSInputFile(
                    str(path),
                    filename=getattr(row, "original_name", None) or caption or "file",
                )
                if ftype == "photo" or (getattr(row, "mime", "") or "").startswith("image/"):
                    await bot.send_photo(chat_id=chat_id, photo=media, caption=caption)
                else:
                    await bot.send_document(chat_id=chat_id, document=media, caption=caption)
                sent += 1
                continue
            except (TelegramAPIError, FileNotFoundError, OSError, RuntimeError):
                logger.info("send_files: не удалось отправить storage_id=%s", sid)
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass

        # 3) Внешняя ссылка (не /api/files — у бота нет сессии сайта)
        url = (f.get("url") or "").strip()
        if url.startswith("http://") or url.startswith("https://"):
            try:
                label = caption or "файл"
                await bot.send_message(chat_id=chat_id, text=f"📎 <a href=\"{url}\">{label}</a>")
                sent += 1
            except TelegramAPIError:
                pass

    return sent


async def safe_send(bot: Bot, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> bool:
    try:
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)
        return True
    except (TelegramForbiddenError, TelegramAPIError):
        return False


async def broadcast(
    bot: Bot,
    users: list[User],
    render_text,
    reply_markup=None,
    delay: float = 0.05,
) -> tuple[int, int]:
    """Рассылка по пользователям через notify_user (все каналы). render_text(user) -> str."""
    from app.services.notify import notify_user

    sent = 0
    targets = [u for u in users if not u.is_muted and not u.is_blocked]
    # reply_markup (aiogram) — только для TG-фолбэка; основной путь — текст
    for u in targets:
        try:
            delivered = await notify_user(u, render_text(u))
            if delivered:
                sent += 1
            elif u.tg_id and reply_markup is not None:
                await bot.send_message(chat_id=u.tg_id, text=render_text(u), reply_markup=reply_markup)
                sent += 1
        except TelegramAPIError:
            pass
        except Exception:
            pass
        await asyncio.sleep(delay)
    return sent, len(targets)


class FakeTarget:
    """Адаптер: хендлеры пишут через target.answer(...) — перенаправляем в нужный чат бота."""

    def __init__(self, bot: Bot, chat_id: int):
        self.bot = bot
        self.chat_id = chat_id

    async def answer(self, text: str, **kwargs):
        return await self.bot.send_message(chat_id=self.chat_id, text=text, **kwargs)
