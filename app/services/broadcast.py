"""Единая рассылка по группе: текст + файлы → notify_user (TG + MAX)."""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.groups import group_exists, teacher_group_names, visible_groups
from app.core.roles import has_any_role
from app.core.security import is_global_admin, resolve_scope, verify_group_access
from app.models.models import SystemSetting, User
from app.services.notify import notify_user
from app.services.tg_files import parse_files

logger = logging.getLogger(__name__)

TEMPLATES_KEY = "broadcast_templates"


async def _get_raw(db: AsyncSession, key: str) -> str | None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    return row.value if row else None


async def _set_raw(db: AsyncSession, key: str, value: str) -> None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


async def can_broadcast_to(db: AsyncSession, user: User, group: str) -> bool:
    if not group_exists(group):
        return False
    if is_global_admin(user) or await has_any_role(
        db, user, ["admin", "uch_otdel", "director", "founder"]
    ):
        return verify_group_access(user, group)
    if await has_any_role(db, user, ["starosta", "zam_starosta"]):
        return user.group_name == group
    if await has_any_role(db, user, ["teacher", "curator"]):
        taught = set(teacher_group_names(user) or [])
        vis = set(visible_groups(user) or [])
        return group in taught or group in vis
    return False


async def load_templates(db: AsyncSession) -> list[dict]:
    raw = await _get_raw(db, TEMPLATES_KEY)
    try:
        data = json.loads(raw or "[]")
        return data if isinstance(data, list) else []
    except Exception:
        return []


async def save_templates(db: AsyncSession, items: list[dict]) -> None:
    await _set_raw(db, TEMPLATES_KEY, json.dumps(items, ensure_ascii=False))


async def upsert_template(
    db: AsyncSession,
    *,
    title: str,
    body: str,
    kind: str = "broadcast",
    template_id: str | None = None,
) -> dict:
    items = await load_templates(db)
    tid = template_id or uuid.uuid4().hex[:10]
    row = {"id": tid, "title": title.strip()[:80], "body": body.strip()[:4000], "kind": kind}
    replaced = False
    for i, it in enumerate(items):
        if it.get("id") == tid:
            items[i] = row
            replaced = True
            break
    if not replaced:
        items.insert(0, row)
    items = items[:40]
    await save_templates(db, items)
    return row


async def delete_template(db: AsyncSession, template_id: str) -> bool:
    items = await load_templates(db)
    nxt = [it for it in items if it.get("id") != template_id]
    if len(nxt) == len(items):
        return False
    await save_templates(db, nxt)
    return True


async def send_group_broadcast(
    db: AsyncSession,
    *,
    actor: User,
    group: str,
    text: str,
    files: list[dict] | None = None,
) -> dict[str, Any]:
    """Рассылка одной группе. files — список attachment_dict."""
    target = resolve_scope(actor, group, write=True)
    if not await can_broadcast_to(db, actor, target):
        raise PermissionError("Нет права рассылать в эту группу")
    body = (text or "").strip()
    if not body and not files:
        raise ValueError("Пустая рассылка")
    if len(body) > 4000:
        raise ValueError("Текст длиннее 4000 символов")

    targets = (
        await db.execute(select(User).where(User.group_name == target))
    ).scalars().all()
    files_json = json.dumps(files or [], ensure_ascii=False) if files else None
    # sanity: parse
    if files_json:
        parse_files(files_json)

    sent = 0
    for u in targets:
        if u.is_blocked or u.is_muted:
            continue
        try:
            delivered = await notify_user(u, body or "📎", files_json=files_json)
            if delivered:
                sent += 1
        except Exception as e:  # noqa: BLE001
            logger.info("broadcast to user %s failed: %r", u.id, e)
    return {"group": target, "sent": sent, "total": len(targets)}
