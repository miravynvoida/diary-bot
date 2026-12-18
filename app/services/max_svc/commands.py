"""Нормализация slash-команд MAX (меню часто шлёт `/auth Описание`)."""
from __future__ import annotations

_ZW = ("\u200b", "\ufeff", "\u2060", "\u200c", "\u200d")

_AUTH = frozenset({
    "/auth",
    "auth",
})

_MENU = frozenset({
    "/menu", "/help", "меню", "menu", "помощь", "help",
})

_START = frozenset({"/start", "start", "привет", "здарова", "хай", "hello", "hi"})


def clean_text(text: str | None) -> str:
    t = text or ""
    for z in _ZW:
        t = t.replace(z, "")
    return t.replace("\u00a0", " ").strip()


def command_token(text: str | None) -> str:
    """Первый токен slash-команды: `/auth@Bot extra` → `/auth`; иначе очищенная строка целиком."""
    t = clean_text(text).lower()
    if not t:
        return ""
    if t.startswith("/"):
        first = t.split(None, 1)[0]
        return first.split("@", 1)[0]
    return t


def is_auth_command(text: str | None) -> bool:
    tok = command_token(text)
    if tok in _AUTH:
        return True
    return clean_text(text).lower() in _AUTH


def is_menu_command(text: str | None) -> bool:
    tok = command_token(text)
    if tok in _MENU:
        return True
    return clean_text(text).lower() in _MENU


def is_start_command(text: str | None) -> bool:
    tok = command_token(text)
    if tok in _START or tok.startswith("/start"):
        return True
    low = clean_text(text).lower()
    return low in _START or low.startswith("/start")
