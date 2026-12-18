"""Статистика входов и активности (только для создателей проекта — см. api/owner.py).

Что пишем: кто (user_id + СНИМОК группы/потока/роли), через что (platform: telegram|max|web, source:
bot|miniapp|site), с чего (device/os/browser из User-Agent), когда. IP и содержимое сообщений — не храним.
Любая ошибка записи глотается: статистика никогда не должна ломать бота или API."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import USAGE_RETENTION_DAYS
from app.core.database import AsyncSessionLocal
from app.core.groups import stream_id_of
from app.core.identity import ClientInfo
from app.models.models import UsageEvent, User

logger = logging.getLogger(__name__)

BOT_SESSION_GAP = timedelta(minutes=30)  # пауза, после которой новое действие в боте считается новым «входом»


def _snapshot(user: User) -> dict:
    group = user.group_name or ""
    return {
        "user_id": user.id,
        "group_name": group,
        "stream_id": stream_id_of(group),
        "role": user.role or "",
    }


async def record_visit(db: AsyncSession, user: User, client: ClientInfo, kind: str = "open") -> None:
    """Вход/открытие приложения (Mini App, сайт). Каждый вызов — новый «вход»."""
    try:
        db.add(UsageEvent(
            platform=client.platform, source=client.source, kind=kind, is_session=True,
            device=client.device, os=client.os, browser=client.browser, **_snapshot(user),
        ))
        await db.commit()
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        logger.warning("usage: не удалось записать визит: %r", e)


async def record_bot_event(user: User, ua_hint: ClientInfo | None = None) -> None:
    """Действие пользователя в Telegram-боте. «Входом» считается первое действие после паузы > 30 минут."""
    try:
        async with AsyncSessionLocal() as db:
            last = (await db.execute(
                select(func.max(UsageEvent.created_at)).where(UsageEvent.user_id == user.id, UsageEvent.kind == "bot")
            )).scalar()
            is_session = last is None or datetime.utcnow() - last > BOT_SESSION_GAP
            db.add(UsageEvent(
                platform="telegram", source="bot", kind="bot", is_session=is_session,
                device="unknown", os="", browser="", **_snapshot(user),
            ))
            await db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("usage: не удалось записать действие в боте: %r", e)


async def purge_old_events() -> int:
    """Ежедневная чистка: храним USAGE_RETENTION_DAYS дней."""
    try:
        cutoff = datetime.utcnow() - timedelta(days=USAGE_RETENTION_DAYS)
        async with AsyncSessionLocal() as db:
            res = await db.execute(delete(UsageEvent).where(UsageEvent.created_at < cutoff))
            await db.commit()
            return res.rowcount or 0
    except Exception as e:  # noqa: BLE001
        logger.warning("usage: чистка не удалась: %r", e)
        return 0
