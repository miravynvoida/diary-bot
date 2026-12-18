"""Единый показ экрана бота: при кнопке — edit того же сообщения, иначе — новое."""
from __future__ import annotations

from aiogram import types
from aiogram.exceptions import TelegramBadRequest


async def show(
    event: types.Message | types.CallbackQuery,
    text: str,
    *,
    reply_markup: types.InlineKeyboardMarkup | None = None,
    parse_mode: str | None = "HTML",
    disable_web_page_preview: bool = True,
) -> types.Message | bool | None:
    """Обновить текущее сообщение (callback) или отправить новое (message /start)."""
    kwargs: dict = {
        "text": text,
        "reply_markup": reply_markup,
        "disable_web_page_preview": disable_web_page_preview,
    }
    if parse_mode:
        kwargs["parse_mode"] = parse_mode

    if isinstance(event, types.CallbackQuery):
        msg = event.message
        if msg is not None:
            try:
                return await msg.edit_text(**kwargs)
            except TelegramBadRequest as e:
                err = str(e).lower()
                if "message is not modified" in err:
                    await event.answer()
                    return msg
                # нельзя отредактировать (фото/слишком старое) — шлём новое
            try:
                sent = await msg.answer(**kwargs)
                await event.answer()
                return sent
            except TelegramBadRequest:
                await event.answer()
                return None
        await event.answer()
        return None

    return await event.answer(**kwargs)
