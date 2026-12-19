"""In-process кэш system_settings: один SELECT вместо десятков round-trip на горячих запросах."""
from __future__ import annotations

import asyncio
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import SystemSetting

_TTL_SEC = 30.0
_lock = asyncio.Lock()
_cache: dict[str, str] | None = None
_loaded_at = 0.0


def invalidate_settings_cache() -> None:
    global _cache, _loaded_at
    _cache = None
    _loaded_at = 0.0


async def settings_map(db: AsyncSession) -> dict[str, str]:
    """Все ключи system_settings. Повторные вызовы в TTL — из памяти."""
    global _cache, _loaded_at
    now = time.monotonic()
    if _cache is not None and (now - _loaded_at) < _TTL_SEC:
        return _cache
    async with _lock:
        now = time.monotonic()
        if _cache is not None and (now - _loaded_at) < _TTL_SEC:
            return _cache
        rows = (await db.execute(select(SystemSetting.key, SystemSetting.value))).all()
        _cache = {str(k): ("" if v is None else str(v)) for k, v in rows if k}
        _loaded_at = time.monotonic()
        return _cache


async def setting_value(db: AsyncSession, key: str, default: str | None = None) -> str | None:
    kv = await settings_map(db)
    if key in kv:
        return kv[key]
    return default
