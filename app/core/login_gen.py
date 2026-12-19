"""Генерация уникального сайтового логина из ФИО (латиница + суффикс)."""
from __future__ import annotations

import re
import secrets
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import User

# Упрощённый паспортный транслит (ё→e, й→i, …)
_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}

_SUFFIX_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_LOGIN_RE = re.compile(r"^[a-z0-9_]{3,40}$")
_RESERVED = frozenset({
    "admin", "administrator", "root", "system", "support", "null", "undefined",
    "login", "auth", "api", "bot", "max", "telegram", "owner", "founder",
})


def normalize_login(raw: str | None) -> str:
    return (raw or "").strip().lower()


def validate_login_format(login: str) -> str | None:
    """None — ок. Иначе текст ошибки для пользователя."""
    if not login:
        return "Укажите логин"
    if not _LOGIN_RE.match(login):
        return "Логин: 3–40 символов, только латиница, цифры и _"
    if login in _RESERVED:
        return "Этот логин нельзя использовать"
    return None


async def login_taken(session: AsyncSession, login: str, *, except_user_id: int | None = None) -> bool:
    q = select(User.id).where(User.login == login)
    if except_user_id is not None:
        q = q.where(User.id != except_user_id)
    return (await session.execute(q)).first() is not None


def translit(text: str) -> str:
    out: list[str] = []
    for ch in (text or "").lower().replace("ё", "е"):
        if ch in _MAP:
            out.append(_MAP[ch])
        elif "a" <= ch <= "z" or "0" <= ch <= "9":
            out.append(ch)
        elif ch in (" ", "-", "_", "."):
            out.append("_")
    s = re.sub(r"_+", "_", "".join(out)).strip("_")
    return s


def login_base_from_fio(full_name: str) -> str:
    """Иванов Иван Иванович → ivanov_ii; без отчества → ivanov_i."""
    parts = [p for p in (full_name or "").strip().split() if p]
    if not parts:
        return "user"
    surname = translit(parts[0]) or "user"
    initials = "".join(translit(p)[:1] for p in parts[1:] if translit(p))
    base = f"{surname}_{initials}" if initials else surname
    base = re.sub(r"_+", "_", base).strip("_")[:32]
    return base or "user"


def _rand_suffix(n: int = 2) -> str:
    return "".join(secrets.choice(_SUFFIX_ALPHABET) for _ in range(n))


def login_from_taken(full_name: str, taken: set[str]) -> str:
    """Уникальный логин по уже загруженному набору. Пишет выбранный логин в taken."""
    base = login_base_from_fio(full_name)
    for attempt in range(80):
        suffix_len = 2 if attempt < 40 else 3
        cand = f"{base}{_rand_suffix(suffix_len)}"
        if len(cand) > 40:
            cand = cand[:40]
        if not _LOGIN_RE.match(cand) or cand in taken or cand in _RESERVED:
            continue
        taken.add(cand)
        return cand
    for _ in range(40):
        cand = f"u_{_rand_suffix(8)}"
        if cand in taken:
            continue
        taken.add(cand)
        return cand
    raise RuntimeError("Не удалось сгенерировать уникальный логин")


async def new_unique_login(
    session: AsyncSession,
    full_name: str,
    taken: set[str] | None = None,
) -> str:
    """Глобально уникальный логин. `taken` — выданные в текущей транзакции."""
    taken = taken if taken is not None else set()
    base = login_base_from_fio(full_name)
    for attempt in range(80):
        suffix_len = 2 if attempt < 40 else 3
        cand = f"{base}{_rand_suffix(suffix_len)}"
        if len(cand) > 40:
            cand = cand[:40]
        if not _LOGIN_RE.match(cand) or cand in taken:
            continue
        exists = (await session.execute(select(User.id).where(User.login == cand))).first()
        if not exists:
            taken.add(cand)
            return cand
    # Крайний случай — полностью случайный
    for _ in range(40):
        cand = f"u_{_rand_suffix(8)}"
        if cand in taken:
            continue
        exists = (await session.execute(select(User.id).where(User.login == cand))).first()
        if not exists:
            taken.add(cand)
            return cand
    raise RuntimeError("Не удалось сгенерировать уникальный логин")


async def ensure_user_login(
    session: AsyncSession,
    user: User,
    taken: set[str] | None = None,
) -> str:
    """Проставить login, если пуст. Возвращает итоговый логин."""
    current = (getattr(user, "login", None) or "").strip()
    if current:
        if taken is not None:
            taken.add(current)
        return current
    login = await new_unique_login(session, user.full_name or "user", taken)
    user.login = login
    return login


async def backfill_missing_logins(session: AsyncSession) -> int:
    """Для существующих users без login. Возвращает число обновлённых."""
    rows = (await session.execute(
        select(User).where((User.login.is_(None)) | (User.login == ""))
    )).scalars().all()
    if not rows:
        return 0
    taken: set[str] = {
        x for x in (await session.execute(
            select(User.login).where(User.login.isnot(None), User.login != "")
        )).scalars().all()
        if x
    }
    for u in rows:
        await ensure_user_login(session, u, taken)
    await session.commit()
    return len(rows)


def safe_excel_filename(group_or_title: str, *, fallback: str = "codes") -> str:
    """«Р 26-1» → Р_26-1.xlsx; пробелы → _; кириллица сохраняется."""
    raw = (group_or_title or "").strip() or fallback
    # Частый кейс: Р 26-1 / Р26-1 / P 26-1
    m = re.match(r"^[РрPp]\s*(\d+)\s*[-–—.]?\s*(\d+)\s*$", raw)
    if m:
        return f"Р_{m.group(1)}-{m.group(2)}.xlsx"
    # Убираем только запрещённые в именах файлов символы, буквы (в т.ч. кириллицу) оставляем
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", raw)
    t = re.sub(r"\s+", "_", t).strip("._") or fallback
    if not t.lower().endswith(".xlsx"):
        t = f"{t}.xlsx"
    return t[:80]
