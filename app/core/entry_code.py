"""Личный код входа: один раз на сервис (web / telegram / max)."""
from __future__ import annotations

from typing import Literal

from app.models.models import User

Platform = Literal["web", "telegram", "max"]

_FLAG = {
    "web": "code_used_web",
    "telegram": "code_used_telegram",
    "max": "code_used_max",
}


def code_matches(user: User, code: str) -> bool:
    stored = (user.code or "").strip().upper()
    got = (code or "").strip().upper()
    return bool(stored) and bool(got) and stored == got


def code_already_used(user: User, platform: Platform) -> bool:
    return bool(getattr(user, _FLAG[platform], False))


def consume_entry_code(user: User, platform: Platform) -> None:
    """Пометить код использованным на этом сервисе. Вызывать после успешной проверки."""
    setattr(user, _FLAG[platform], True)


def reset_entry_code_usage(user: User) -> None:
    """При перевыпуске кода — снова можно активировать все сервисы."""
    user.code_used_web = False
    user.code_used_telegram = False
    user.code_used_max = False


def check_and_consume(user: User, code: str, platform: Platform) -> str | None:
    """None — ок (флаг уже выставлен). Иначе текст ошибки для пользователя."""
    if not code_matches(user, code):
        return "invalid"
    if code_already_used(user, platform):
        return "used"
    consume_entry_code(user, platform)
    return None
