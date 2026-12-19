"""Функции, которые можно включать/выключать для потока или отдельной группы.

Зачем: VIP/ГДЗ планируем оставить только «нашему» потоку, а остальным показывать обычный дневник. Любую
функцию меняет только главный админ (`is_global_admin`) — староста/админ потока включить себе VIP не может.

Хранение: `system_settings`, ключ `feat_<имя>@<область>`; область — имя группы или shared-тег потока.
Порядок: настройка группы → настройка её потока → значение по умолчанию. «По умолчанию» для VIP: включено
только у потока по умолчанию (исторического), у новых потоков и групп — выключено; остальное — включено.

В HUD (бета) показываются коды `code` вроде ALLOW_VIP вместо русских подписей.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.groups import DEFAULT_SHARED_TAG, is_global_admin, shared_tag_for
from app.models.models import SystemSetting

# имя → (code для HUD, название UI, описание, дефолт основной поток / остальные)
FEATURES: dict[str, dict] = {
    # VIP-система отключена: ключ оставлен только чтобы старые записи settings не ломали API.
    "vip": {
        "code": "ALLOW_VIP",
        "label": "VIP (удалено)",
        "hint": "Система VIP-студентов отключена.",
        "default_main": False, "default_other": False,
    },
    "scholarship": {
        "code": "ALLOW_SCHOLARSHIP",
        "label": "Уровни стипендии",
        "hint": "Бот сам считает уровень стипендии (0–3) по оценкам.",
        "default_main": True, "default_other": True,
    },
    "attendance": {
        "code": "ALLOW_ATTENDANCE",
        "label": "Опрос посещаемости",
        "hint": "Утренний опрос «Буду / Опоздаю / Частично / Не будет» и сводки старосте.",
        "default_main": True, "default_other": True,
    },
    "tickets": {
        "code": "ALLOW_MAIL",
        "label": "Почта / обращения",
        "hint": "Студенты пишут в техподдержку, по группе или преподавателям из дневника.",
        "default_main": True, "default_other": True,
    },
    "campus": {
        "code": "ALLOW_CAMPUS",
        "label": "Кампус: аудитории и поиск преподавателя",
        "hint": "Поиск свободных аудиторий и пар преподавателя (студентам в «Ещё», преподавателям в портале).",
        "default_main": True, "default_other": True,
    },
}


def feature_key(name: str, scope: str) -> str:
    return f"feat_{name}@{scope}"


def feature_code(name: str) -> str:
    f = FEATURES.get(name) or {}
    return str(f.get("code") or f"ALLOW_{name.upper()}")


def _default(name: str, group_or_tag: str | None) -> bool:
    f = FEATURES[name]
    if shared_tag_for(group_or_tag) == DEFAULT_SHARED_TAG:
        return f["default_main"]
    return f["default_other"]


def _parse(value: str | None) -> bool | None:
    if value is None:
        return None
    return value == "1"


async def _get(db: AsyncSession, key: str) -> str | None:
    from app.core.settings_cache import setting_value

    return await setting_value(db, key)


async def feature_enabled(db: AsyncSession, name: str, group_or_tag: str | None) -> bool:
    """Включена ли функция для группы (или для тега потока)."""
    if name not in FEATURES:
        raise KeyError(name)
    if name == "vip":
        return False
    if not group_or_tag:
        return FEATURES[name]["default_main"]
    own = _parse(await _get(db, feature_key(name, group_or_tag)))
    if own is not None:
        return own
    tag = shared_tag_for(group_or_tag)
    if tag and tag != group_or_tag:
        by_stream = _parse(await _get(db, feature_key(name, tag)))
        if by_stream is not None:
            return by_stream
    return _default(name, group_or_tag)


async def features_for(db: AsyncSession, group_or_tag: str | None) -> dict[str, bool]:
    return {name: await feature_enabled(db, name, group_or_tag) for name in FEATURES}


async def set_feature(db: AsyncSession, name: str, scope: str, value: bool | None) -> None:
    """value=None — сбросить собственную настройку (будет наследоваться от потока/по умолчанию)."""
    if name not in FEATURES:
        raise KeyError(name)
    if name == "vip":
        # VIP удалён — только сброс старых ключей, включить нельзя.
        value = None
    key = feature_key(name, scope)
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if value is None:
        if row:
            await db.delete(row)
        from app.core.settings_cache import invalidate_settings_cache
        invalidate_settings_cache()
        return
    if row:
        row.value = "1" if value else "0"
    else:
        db.add(SystemSetting(key=key, value="1" if value else "0"))
    from app.core.settings_cache import invalidate_settings_cache
    invalidate_settings_cache()


async def vip_access(db: AsyncSession, user) -> bool:
    """VIP-система удалена — ГДЗ и закрытые материалы никому не отдаются."""
    return False


async def vip_enabled_for(db: AsyncSession, user) -> bool:
    """VIP-система удалена."""
    return False
