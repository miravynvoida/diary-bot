"""Тексты входа и приветствий: электронный дневник ВВФ МТУСИ (все роли)."""
from __future__ import annotations

from app.models.models import User


def role_bucket(user: User) -> str:
    r = (user.role or "student").lower()
    if r in ("admin", "uch_otdel"):
        return "uch_otdel"
    if r in ("founder", "director"):
        return r
    if r in ("teacher", "curator", "starosta", "zam_starosta", "vip", "student"):
        return r
    if user.is_vip:
        return "vip"
    return "student"


def start_unlinked_html() -> str:
    return (
        "👋 <b>Привет!</b>\n\n"
        "Это <b>электронный дневник ВВФ МТУСИ</b>.\n\n"
        "🔍 Введи свою <b>фамилию</b> (или ФИО полностью):\n"
        "<i>(Например: Иванов или Иванова)</i>\n\n"
        "Уже заходили в MAX? Пришлите <b>8-значный код</b> из MAX (/auth) одним сообщением."
    )


def not_found_html() -> str:
    return (
        "❌ В списках никого с такой фамилией не найдено.\n\n"
        "Проверь написание и попробуй ещё раз. "
        "Если тебя ещё не добавили — обратись к старосте или в учебный отдел."
    )


def already_linked_html(full_name: str) -> str:
    return (
        f"⚠️ Профиль <b>{full_name}</b> уже привязан к другому Telegram.\n"
        "Если это ты — попроси старосту или учебный отдел сбросить привязку."
    )


def auth_success_html(user: User) -> str:
    """Короткое приветствие после привязки — без списка функций."""
    name = user.full_name or "коллега"
    group = user.group_name or "—"
    bucket = role_bucket(user)

    if bucket == "teacher":
        return f"🎉 <b>Добро пожаловать, преподаватель!</b>\n\n<b>{name}</b>"
    if bucket == "curator":
        return f"🎉 <b>Добро пожаловать, куратор!</b>\n\n<b>{name}</b>"
    if bucket == "uch_otdel":
        return f"🎉 <b>Добро пожаловать!</b>\n\n<b>{name}</b>\nУчебный отдел"
    if bucket == "director":
        return f"🎉 <b>Добро пожаловать, директор!</b>\n\n<b>{name}</b>"
    if bucket == "founder":
        return f"🎉 <b>Добро пожаловать!</b>\n\n<b>{name}</b>"
    if bucket in ("starosta", "zam_starosta"):
        label = "староста" if bucket == "starosta" else "зам. старосты"
        return (
            f"🎉 <b>Успешный вход</b> · {label}\n\n"
            f"<b>{name}</b>\n"
            f"Группа: <b>{group}</b>"
        )
    return (
        f"🎉 <b>Успешный вход!</b>\n\n"
        f"<b>{name}</b>\n"
        f"Группа: <b>{group}</b>\n"
        f"Статус: <b>🎓 Студент</b>"
    )


def menu_blurb(user: User) -> str:
    """Короткая подсказка под шапкой главного меню."""
    return "Используй кнопки ниже:"
