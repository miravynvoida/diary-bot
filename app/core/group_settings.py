"""Настройки портала: техработы — глобальные (maintenance.py); аттестация и видимость разделов —
единые для ВСЕХ групп (хранятся как обычные ключи в system_settings, без @группа).

Исторические ключи `key@группа` при чтении игнорируются в пользу глобального значения; при записи
глобальный ключ обновляется, а старые per-group ключи подчищаются, чтобы не было рассинхрона.
"""
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import SystemSetting

# Единые для всех групп (раньше часть была per-group)
PORTAL_KEYS = (
    "hide_schedule", "hide_news", "hide_scholarship", "hide_platforms", "hide_notes", "attestation_mode",
)
GROUP_SETTING_KEYS = PORTAL_KEYS  # совместимость имён


def group_key(key: str, group: str) -> str:
    return f"{key}@{group}"


async def _get(db: AsyncSession, key: str) -> str | None:
    from app.core.settings_cache import setting_value

    return await setting_value(db, key)


async def _set(db: AsyncSession, key: str, value: str) -> None:
    from app.core.settings_cache import invalidate_settings_cache

    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))
    invalidate_settings_cache()


async def get_group_setting(db: AsyncSession, key: str, group: str | None = None, default: str = "false") -> str:
    """Для PORTAL_KEYS группа игнорируется — одно значение на весь проект."""
    if key in PORTAL_KEYS:
        own = await _get(db, key)
        if own is not None:
            return own
        # Миграция: взять первое найденное per-group или вернуть default
        if group:
            legacy = await _get(db, group_key(key, group))
            if legacy is not None:
                return legacy
        return default
    if not group:
        return default
    own = await _get(db, group_key(key, group))
    return own if own is not None else default


async def set_group_setting(db: AsyncSession, key: str, group: str | None, value: str) -> None:
    """Пишет глобально для PORTAL_KEYS (group игнорируется) и удаляет устаревшие key@*."""
    if key in PORTAL_KEYS:
        await _set(db, key, value)
        # подчистить старые per-group ключи
        rows = (await db.execute(select(SystemSetting).where(SystemSetting.key.like(f"{key}@%")))).scalars().all()
        for r in rows:
            await db.delete(r)
        return
    if not group:
        raise ValueError("group required")
    await _set(db, group_key(key, group), value)


async def set_portal_setting(db: AsyncSession, key: str, value: str) -> None:
    await set_group_setting(db, key, None, value)


ATTESTATION_LABELS = {"none": "обычный", "prep": "подготовка", "active": "боевой"}


async def attestation_summary(db: AsyncSession) -> str:
    mode = await get_group_setting(db, "attestation_mode", None, "none")
    return ATTESTATION_LABELS.get(mode, mode)
