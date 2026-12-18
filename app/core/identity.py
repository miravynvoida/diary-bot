"""Единая личность на нескольких платформах (Telegram / MAX / сайт).

Принцип: пользователь ОДИН (`users`), все данные принадлежат ему. Платформа — только способ войти:
  • Telegram — подпись WebApp initData → users.tg_id;
  • MAX Mini App — подпись initData (MAX_BOT_TOKEN) → таблица user_identities;
  • сайт — Bearer-токен сессии (в БД только sha256) → таблица auth_sessions.
Привязка новой платформы: личный код входа (+ФИО) или одноразовый код из бота (/auth).
Поэтому «синхронизировать» нечего: оценки, ДЗ, настройки уведомлений лежат в одном месте и одинаково видны
из любого клиента."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import parse_qsl

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import (
    ADMIN_IDS, OWNER_IDS, SESSION_TTL_DAYS,
    MAX_BOT_TOKEN, INITDATA_MAX_AGE,
)
from app.models.models import AuthSession, LinkCode, User, UserIdentity

PLATFORMS = ("telegram", "web", "max")
LINK_CODE_TTL_MIN = 5
_LINK_ALPHABET = "23456789"  # только цифры без 0/1: удобно набирать с телефона


# --- Права «создателя» ------------------------------------------------------------------------------------

def is_owner(user: User | None) -> bool:
    """Создатель проекта: Telegram ID из OWNER_IDS (по умолчанию = ADMIN_IDS). Выше обычного админа:
    только он видит статистику по всем потокам и платформам. Нужен привязанный Telegram — это якорь доверия."""
    return bool(user and user.tg_id and user.tg_id in OWNER_IDS)


def max_enabled() -> bool:
    return bool(MAX_BOT_TOKEN)


def verify_max_init_data(raw: str | None, now: float | None = None) -> int | None:
    """Подпись мини-приложения MAX. Тот же алгоритм, что у Telegram WebApp, но токен бота MAX.

    `window.WebApp.initData`: пары key=value, hash отдельно, ключи по алфавиту, HMAC-SHA256
    с секретом HMAC(key='WebAppData', msg=token). Возвращает user.id или None."""
    token = (MAX_BOT_TOKEN or "").strip()
    if not raw or not token:
        return None
    try:
        parsed = dict(parse_qsl(raw, keep_blank_values=True))
        hash_check = parsed.pop("hash", None)
        if not hash_check:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, hash_check):
            return None
        if INITDATA_MAX_AGE > 0:
            auth_date = int(parsed.get("auth_date", "0"))
            if (now or time.time()) - auth_date > INITDATA_MAX_AGE:
                return None
        user = json.loads(parsed.get("user", "{}"))
        uid = int(user.get("id") or 0)
        return uid or None
    except Exception:
        return None


async def user_by_identity(db: AsyncSession, provider: str, external_id: str) -> User | None:
    row = (await db.execute(
        select(UserIdentity).where(UserIdentity.provider == provider, UserIdentity.external_id == str(external_id))
    )).scalar_one_or_none()
    if not row:
        return None
    # Сначала читаем User — иначе грязный last_seen_at триггерит autoflush на locked SQLite.
    user = await db.get(User, row.user_id)
    now = datetime.utcnow()
    prev = row.last_seen_at
    if prev is None or (now - prev).total_seconds() > 300:
        row.last_seen_at = now
        try:
            await db.commit()
        except Exception:
            await db.rollback()
    return user


# --- Сессии сайта -----------------------------------------------------------------------------------------

def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def create_session(db: AsyncSession, user: User, client: "ClientInfo", platform: str = "web") -> tuple[str, AuthSession]:
    """Создаёт сессию. Токен показывается один раз — потом восстановить его нельзя."""
    token = secrets.token_urlsafe(32)
    row = AuthSession(
        user_id=user.id, token_hash=_sha(token), platform=platform, device=client.device, os=client.os,
        browser=client.browser, expires_at=datetime.utcnow() + timedelta(days=SESSION_TTL_DAYS),
    )
    db.add(row)
    await db.commit()
    return token, row


async def user_from_session(db: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    row = (await db.execute(select(AuthSession).where(AuthSession.token_hash == _sha(token)))).scalar_one_or_none()
    now = datetime.utcnow()
    if not row or row.revoked or row.expires_at < now:
        return None
    # last_seen обновляем не чаще раза в 5 минут — без записи в БД на каждый запрос
    if (now - row.last_seen_at).total_seconds() > 300:
        row.last_seen_at = now
        await db.commit()
    return await db.get(User, row.user_id)


async def revoke_session_token(db: AsyncSession, token: str) -> bool:
    row = (await db.execute(select(AuthSession).where(AuthSession.token_hash == _sha(token)))).scalar_one_or_none()
    if not row or row.revoked:
        return False
    row.revoked = True
    await db.commit()
    return True


async def revoke_user_sessions(db: AsyncSession, user_id: int, *, except_token: str | None = None) -> int:
    """Гасит все веб-сессии пользователя. except_token — оставить текущую (смена логина)."""
    rows = (await db.execute(
        select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked.is_(False))
    )).scalars().all()
    keep = _sha(except_token) if except_token else None
    n = 0
    for row in rows:
        if keep and row.token_hash == keep:
            continue
        row.revoked = True
        n += 1
    return n


# --- Одноразовые коды привязки ----------------------------------------------------------------------------

async def create_link_code(db: AsyncSession, user: User) -> str:
    """Новый код (старые неиспользованные коды пользователя гасим — действует только последний)."""
    now = datetime.utcnow()
    for old in (await db.execute(
        select(LinkCode).where(LinkCode.user_id == user.id, LinkCode.used_at.is_(None))
    )).scalars().all():
        old.used_at = now
    for _ in range(20):
        code = "".join(secrets.choice(_LINK_ALPHABET) for _ in range(8))
        taken = (await db.execute(select(LinkCode.id).where(LinkCode.code_hash == _sha(code)))).first()
        if not taken:
            db.add(LinkCode(user_id=user.id, code_hash=_sha(code), expires_at=now + timedelta(minutes=LINK_CODE_TTL_MIN)))
            await db.commit()
            return code
    raise RuntimeError("Не удалось выдать код привязки")


async def consume_link_code(db: AsyncSession, code: str) -> User | None:
    """Погашает код и возвращает владельца. Повторно использовать код нельзя."""
    clean = re.sub(r"\D", "", code or "")
    if len(clean) != 8:
        return None
    row = (await db.execute(select(LinkCode).where(LinkCode.code_hash == _sha(clean)))).scalar_one_or_none()
    now = datetime.utcnow()
    if not row or row.used_at or row.expires_at < now:
        return None
    row.used_at = now
    await db.commit()
    return await db.get(User, row.user_id)


# --- Ограничение попыток (перебор кодов) ------------------------------------------------------------------

class RateLimiter:
    """Скользящее окно в памяти процесса (процесс один — см. AGENTS.md). Ключ: IP / внешний id."""

    def __init__(self, limit: int, window_sec: int):
        self.limit, self.window = limit, window_sec
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = [t for t in self._hits.get(key, []) if now - t < self.window]
        if len(hits) >= self.limit:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        if len(self._hits) > 5000:  # защита памяти
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window}
        return True

    def blocked(self, key: str) -> bool:
        """Лимит исчерпан? (ничего не записывает)"""
        now = time.monotonic()
        return len([t for t in self._hits.get(key, []) if now - t < self.window]) >= self.limit

    def record(self, key: str) -> None:
        """Записать неудачную попытку."""
        self.allow(key)

    def reset(self) -> None:
        self._hits.clear()


login_limiter = RateLimiter(limit=8, window_sec=600)


# --- Определение клиента ----------------------------------------------------------------------------------

@dataclass
class ClientInfo:
    platform: str = "telegram"   # telegram | web | max
    source: str = ""             # bot | miniapp | site
    device: str = "unknown"      # mobile | desktop | tablet | unknown
    os: str = ""
    browser: str = ""


_TG_MOBILE = {"android", "android_x", "ios"}
_TG_DESKTOP = {"tdesktop", "macos", "weba", "webk", "webz", "unigram"}


def parse_user_agent(ua: str | None) -> tuple[str, str, str]:
    """(device, os, browser) по User-Agent. Грубо, но достаточно для статистики «с чего заходят»."""
    s = ua or ""
    low = s.lower()
    if not s:
        return "unknown", "", ""
    if "ipad" in low or ("android" in low and "mobile" not in low) or "tablet" in low:
        device = "tablet"
    elif any(m in low for m in ("iphone", "ipod", "android", "mobile")):
        device = "mobile"
    else:
        device = "desktop"
    if "android" in low:
        os_ = "Android"
    elif "iphone" in low or "ipad" in low or "ipod" in low:
        os_ = "iOS"
    elif "windows" in low:
        os_ = "Windows"
    elif "mac os" in low or "macintosh" in low:
        os_ = "macOS"
    elif "linux" in low or "x11" in low:
        os_ = "Linux"
    else:
        os_ = ""
    if "telegram" in low:
        browser = "Telegram"
    elif "yabrowser" in low:
        browser = "Yandex"
    elif "edg/" in low:
        browser = "Edge"
    elif "opr/" in low or "opera" in low:
        browser = "Opera"
    elif "firefox" in low:
        browser = "Firefox"
    elif "chrome" in low or "crios" in low:
        browser = "Chrome"
    elif "safari" in low:
        browser = "Safari"
    else:
        browser = ""
    return device, os_, browser


def build_client_info(platform: str, ua: str | None, tg_platform: str | None = None) -> ClientInfo:
    device, os_, browser = parse_user_agent(ua)
    tgp = (tg_platform or "").lower()
    if platform == "telegram":
        if tgp in _TG_MOBILE:
            device = "mobile"
            os_ = os_ or ("iOS" if tgp == "ios" else "Android")
        elif tgp in _TG_DESKTOP:
            device = "desktop"
        browser = browser or "Telegram"
    source = {"telegram": "miniapp", "web": "site", "max": "miniapp"}.get(platform, "")
    return ClientInfo(platform=platform, source=source, device=device, os=os_, browser=browser)
