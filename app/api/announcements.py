from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.security import (
    get_current_user, require_roles, verify_group_access, resolve_scope, is_group_starosta,
)
from app.core.groups import (
    scope_names, is_shared_tag, stream_id_of, groups_of_stream,
    is_global_admin, all_streams, group_exists,
)
from app.core.identity import is_owner
from app.models.models import User, Announcement
from app.services.notify import notify_user

router = APIRouter(prefix="/api/announcements", tags=["Announcements"])

# Специальное значение: объявление во все потоки (только глобальный админ / создатель)
GLOBAL_AUDIENCE = "__global__"


def _starosta_own_group(user: User) -> str:
    g = (user.group_name or "").strip()
    if not g or not group_exists(g):
        raise HTTPException(status_code=400, detail="У старосты не задана группа")
    return g

class AnnouncementPayload(BaseModel):
    title: str
    text: str
    # группа | тег потока («all» / «all:id») | __global__ — все пользователи
    group_name: str = "all"

@router.get("")
async def list_announcements(
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Студент видит объявления своей группы И общие для своего потока.
    # Админ/преподаватель выбирают группу параметром ?group=
    target_group = resolve_scope(user, group)
    stmt = (
        select(Announcement)
        .where(Announcement.group_name.in_(scope_names(target_group)))
        .order_by(Announcement.id.desc())
    )
    res = await db.execute(stmt)
    items = res.scalars().all()
    return [
        {
            "id": a.id,
            "title": a.title,
            "text": a.text,
            "group_name": a.group_name,
            "date": a.created_at.strftime("%d.%m.%y %H:%M")
        }
        for a in items
    ]


async def _notify_audience(db: AsyncSession, *, title: str, text: str, target: str, global_all: bool) -> None:
    try:
        q = select(User).where(User.notification_mode != "off", User.is_blocked == False)  # noqa: E712
        if global_all:
            prefix = "📢 ОБЪЯВЛЕНИЕ ВСЕМ"
        elif is_shared_tag(target):
            q = q.where(User.group_name.in_(groups_of_stream(stream_id_of(target)) + [target]))
            prefix = "📢 ОБЪЯВЛЕНИЕ ПОТОКА"
        else:
            q = q.where(User.group_name == target)
            prefix = f"📢 ОБЪЯВЛЕНИЕ ГРУППЫ {target}"

        users = (await db.execute(q)).scalars().all()
        msg = f"{prefix}\n\n📌 {title}\n\n{text}"
        for u in users:
            if u.is_muted:
                continue
            try:
                await notify_user(u, msg)
            except Exception:
                pass
    except Exception:
        pass


@router.post("")
async def create_announcement(
    data: AnnouncementPayload,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    raw = (data.group_name or "").strip()
    created_ids: list[int] = []

    # Староста — только своя группа, без потока / «всем»
    if is_group_starosta(user):
        target_group = _starosta_own_group(user)
        news = Announcement(title=data.title, text=data.text, group_name=target_group)
        db.add(news)
        await db.commit()
        await _notify_audience(db, title=data.title, text=data.text, target=target_group, global_all=False)
        return {"status": "created", "id": news.id}

    if raw == GLOBAL_AUDIENCE:
        if not (is_global_admin(user) or is_owner(user)):
            raise HTTPException(status_code=403, detail="Рассылка всем доступна только уч. отделу / создателю")
        # По одной записи на тег каждого потока — студенты видят через scope своего потока
        tags = [s.shared_tag for s in all_streams() if s.shared_tag]
        if not tags:
            tags = ["all"]
        for tag in tags:
            news = Announcement(title=data.title, text=data.text, group_name=tag)
            db.add(news)
            await db.flush()
            created_ids.append(news.id)
        await db.commit()
        await _notify_audience(db, title=data.title, text=data.text, target="all", global_all=True)
        return {"status": "created", "id": created_ids[0] if created_ids else None, "ids": created_ids}

    target_group = resolve_scope(user, raw, write=True)
    news = Announcement(title=data.title, text=data.text, group_name=target_group)
    db.add(news)
    await db.commit()
    await _notify_audience(db, title=data.title, text=data.text, target=target_group, global_all=False)
    return {"status": "created", "id": news.id}

@router.put("/{news_id}")
async def update_announcement(
    news_id: int,
    data: AnnouncementPayload,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Редактирование объявления (ТЗ 5.6; раньше фронт звал несуществующий PUT)."""
    news = (await db.execute(select(Announcement).where(Announcement.id == news_id))).scalar_one_or_none()
    if not news:
        raise HTTPException(status_code=404, detail="Объявление не найдено")
    if not verify_group_access(user, news.group_name):
        raise HTTPException(status_code=403, detail="Нельзя править объявления чужой группы")
    if is_group_starosta(user):
        own = _starosta_own_group(user)
        if news.group_name != own:
            raise HTTPException(status_code=403, detail="Староста правит только объявления своей группы")
        new_group = own
    else:
        new_group = resolve_scope(user, data.group_name, write=True)

    news.title = data.title
    news.text = data.text
    news.group_name = new_group
    await db.commit()
    return {"status": "updated", "id": news.id}


@router.delete("/{news_id}")
async def delete_announcement(
    news_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    news = (await db.execute(select(Announcement).where(Announcement.id == news_id))).scalar_one_or_none()
    if not news:
        raise HTTPException(status_code=404, detail="Объявление не найдено")

    if not verify_group_access(user, news.group_name):
        raise HTTPException(status_code=403, detail="Нельзя удалять объявления чужой группы")
    if is_group_starosta(user) and news.group_name != _starosta_own_group(user):
        raise HTTPException(status_code=403, detail="Староста удаляет только объявления своей группы")

    await db.delete(news)
    await db.commit()
    return {"status": "deleted"}