"""Бета-режим (BETA_TEST=on): кто считается тестировщиком и «сдвиг часов».

Сдвиг времени — единственное, что влияет на остальную систему: `schedule_utils.now()` прибавляет его к реальному
времени (МСК). Поэтому тик планировщика, опрос посещаемости, расписание «на сегодня», автоархив ДЗ и т.д. ведут
себя так, будто сейчас другая дата/время. При BETA_TEST=off сдвиг всегда ноль (даже если в БД остался старый).

Здесь нет обращений к БД — только состояние в памяти; загрузка/сохранение — в `services/beta.py`.
"""
from __future__ import annotations

from datetime import timedelta

from app.core.config import ADMIN_IDS, BETA_TEST, BETA_TESTERS, OWNER_IDS

_offset_seconds: int = 0


def clock_offset() -> timedelta:
    return timedelta(seconds=_offset_seconds) if BETA_TEST else timedelta(0)


def clock_offset_seconds() -> int:
    return _offset_seconds if BETA_TEST else 0


def set_clock_offset_seconds(seconds: int) -> None:
    global _offset_seconds
    _offset_seconds = int(seconds)


# «Войти как»: тестировщик (по id ЕГО строки users) → id пользователя, чьими глазами он смотрит на систему.
# Только в памяти процесса: рестарт сбрасывает (безопасный дефолт). Общий для бота и Mini App — переключили в одном
# месте, действует везде. Сами проверки «я тестировщик» всегда делаются по НАСТОЯЩЕМУ пользователю.
_impersonation: dict[int, int] = {}


def impersonated_id(real_user_id: int | None) -> int | None:
    return _impersonation.get(real_user_id) if (BETA_TEST and real_user_id) else None


def set_impersonation(real_user_id: int, target_user_id: int | None) -> None:
    if target_user_id is None or target_user_id == real_user_id:
        _impersonation.pop(real_user_id, None)
    else:
        _impersonation[real_user_id] = target_user_id


def is_impersonated(user_id: int | None) -> bool:
    """Кто-то из тестировщиков сейчас смотрит на систему глазами этого пользователя (для баннера/кнопки возврата)."""
    return bool(BETA_TEST and user_id and user_id in _impersonation.values())


def is_tester_tg(tg_id: int | None, role: str | None = None) -> bool:
    """Тестировщик: бета включена И (админ / создатель / в BETA_TESTERS)."""
    if not BETA_TEST or not tg_id:
        return False
    return (
        role in ("admin", "uch_otdel", "director", "founder")
        or tg_id in ADMIN_IDS
        or tg_id in OWNER_IDS
        or tg_id in BETA_TESTERS
    )


def is_tester(user) -> bool:
    """Тестировщик Mini App/API: Telegram ID как раньше, плюс админ без Telegram (вход с сайта)."""
    if not BETA_TEST or not user:
        return False
    if is_tester_tg(getattr(user, "tg_id", None), getattr(user, "role", None)):
        return True
    role = getattr(user, "role", None) or ""
    return role in ("admin", "uch_otdel", "director", "founder")
