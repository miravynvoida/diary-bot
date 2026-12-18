"""Статистика для СОЗДАТЕЛЕЙ проекта (OWNER_IDS): входы, платформы, устройства, активность потоков и групп.

Создатель выше админа потока: видит все потоки и все платформы. Обычный админ/староста сюда не попадает.
Данные берутся из usage_events (см. services/usage.py) — это снимок на момент события, не текущее состояние."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MSK
from app.core.database import get_db
from app.core.groups import all_group_names, all_streams, groups_of_stream
from app.core.security import require_owner
from app.models.models import AuthSession, UsageEvent, User, UserIdentity

router = APIRouter(prefix="/api/owner", tags=["Owner statistics"])

PLATFORMS = ("telegram", "max", "web")
_ENTRY = case((UsageEvent.is_session == True, 1), else_=0)  # noqa: E712


def _msk(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(MSK)


def _pct(cur: int, prev: int) -> float | None:
    return round((cur - prev) * 100 / prev, 1) if prev else None


async def _by_platform(db: AsyncSession, start: datetime, end: datetime) -> dict[str, dict]:
    rows = (await db.execute(
        select(
            UsageEvent.platform,
            func.count(UsageEvent.id),
            func.coalesce(func.sum(_ENTRY), 0),
            func.count(func.distinct(UsageEvent.user_id)),
        ).where(UsageEvent.created_at >= start, UsageEvent.created_at < end).group_by(UsageEvent.platform)
    )).all()
    return {p: {"events": int(e), "entries": int(en), "users": int(u)} for p, e, en, u in rows}


async def _distinct_users(db: AsyncSession, since: datetime) -> int:
    return int((await db.execute(
        select(func.count(func.distinct(UsageEvent.user_id))).where(UsageEvent.created_at >= since)
    )).scalar() or 0)


@router.get("/stats/overview")
async def stats_overview(
    days: int = Query(30, ge=1, le=365),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.utcnow()
    start = now - timedelta(days=days)
    prev_start = start - timedelta(days=days)

    cur = await _by_platform(db, start, now + timedelta(seconds=1))
    prev = await _by_platform(db, prev_start, start)

    # кто пользуется только одной платформой (если её закрыть — этих людей потеряем) и общее число активных
    pairs = (await db.execute(
        select(UsageEvent.user_id, UsageEvent.platform).where(UsageEvent.created_at >= start).distinct()
    )).all()
    plats_by_user: dict[int, set[str]] = {}
    for uid, plat in pairs:
        if uid is not None:
            plats_by_user.setdefault(uid, set()).add(plat)
    total_active = len(plats_by_user)

    platforms = []
    for p in PLATFORMS:
        c, pv = cur.get(p, {"events": 0, "entries": 0, "users": 0}), prev.get(p, {"users": 0})
        exclusive = sum(1 for ps in plats_by_user.values() if ps == {p})
        platforms.append({
            "platform": p,
            "users": c["users"], "entries": c["entries"], "events": c["events"],
            "share_pct": round(c["users"] * 100 / total_active, 1) if total_active else 0.0,
            "exclusive_users": exclusive,
            "prev_users": pv["users"], "trend_pct": _pct(c["users"], pv["users"]),
        })

    by_source = [
        {"platform": p, "source": s, "users": int(u), "entries": int(en), "events": int(e)}
        for p, s, e, en, u in (await db.execute(
            select(
                UsageEvent.platform, UsageEvent.source, func.count(UsageEvent.id),
                func.coalesce(func.sum(_ENTRY), 0), func.count(func.distinct(UsageEvent.user_id)),
            ).where(UsageEvent.created_at >= start).group_by(UsageEvent.platform, UsageEvent.source)
        )).all()
    ]

    devices = [
        {"device": d or "unknown", "users": int(u), "entries": int(en)}
        for d, en, u in (await db.execute(
            select(UsageEvent.device, func.count(UsageEvent.id), func.count(func.distinct(UsageEvent.user_id)))
            .where(UsageEvent.created_at >= start, UsageEvent.is_session == True)  # noqa: E712
            .group_by(UsageEvent.device)
        )).all()
    ]
    oses = [
        {"os": o or "—", "users": int(u), "entries": int(en)}
        for o, en, u in (await db.execute(
            select(UsageEvent.os, func.count(UsageEvent.id), func.count(func.distinct(UsageEvent.user_id)))
            .where(UsageEvent.created_at >= start, UsageEvent.is_session == True, UsageEvent.os != "")  # noqa: E712
            .group_by(UsageEvent.os).order_by(func.count(UsageEvent.id).desc())
        )).all()
    ]

    # ряд по дням (МСК) и часы суток — только «входы», их немного
    entries = (await db.execute(
        select(UsageEvent.created_at, UsageEvent.platform, UsageEvent.user_id)
        .where(UsageEvent.created_at >= start, UsageEvent.is_session == True)  # noqa: E712
    )).all()
    daily: dict[str, dict] = {}
    for i in range(days + 1):
        d = (_msk(now) - timedelta(days=days - i)).date().isoformat()
        daily[d] = {"date": d, "entries": 0, "_users": set(), **{p: set() for p in PLATFORMS}}
    hours = [0] * 24
    for created, plat, uid in entries:
        m = _msk(created)
        key = m.date().isoformat()
        hours[m.hour] += 1
        if key in daily:
            daily[key]["entries"] += 1
            daily[key]["_users"].add(uid)
            if plat in daily[key]:
                daily[key][plat].add(uid)
    series = [
        {"date": v["date"], "entries": v["entries"], "users": len(v["_users"]),
         **{p: len(v[p]) for p in PLATFORMS}}
        for v in daily.values()
    ]

    # охват: сколько людей вообще привязано и сколько ни разу не заходило за период
    total_users = int((await db.execute(select(func.count(User.id)).where(User.role != "teacher"))).scalar() or 0)
    linked_tg = int((await db.execute(select(func.count(User.id)).where(User.tg_id.isnot(None)))).scalar() or 0)
    linked_max = int((await db.execute(
        select(func.count(UserIdentity.id)).where(UserIdentity.provider == "max")
    )).scalar() or 0)
    web_users = int((await db.execute(
        select(func.count(func.distinct(AuthSession.user_id))).where(
            AuthSession.revoked == False, AuthSession.expires_at > now  # noqa: E712
        )
    )).scalar() or 0)

    return {
        "period": {"days": days, "from": _msk(start).isoformat(), "to": _msk(now).isoformat()},
        "totals": {
            "users": total_users, "active_users": total_active,
            "inactive_users": max(total_users - total_active, 0),
            "linked": {"telegram": linked_tg, "max": linked_max, "web_sessions_users": web_users},
            "dau": await _distinct_users(db, now - timedelta(days=1)),
            "wau": await _distinct_users(db, now - timedelta(days=7)),
            "mau": await _distinct_users(db, now - timedelta(days=30)),
        },
        "platforms": platforms,
        "by_source": by_source,
        "devices": devices,
        "os": oses,
        "daily": series,
        "hours_msk": hours,
    }


@router.get("/stats/groups")
async def stats_groups(
    days: int = Query(30, ge=1, le=365),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    """Кто самый активный: потоки и группы по числу действий и охвату."""
    now = datetime.utcnow()
    start = now - timedelta(days=days)

    ev_rows = (await db.execute(
        select(
            UsageEvent.group_name,
            func.count(UsageEvent.id),
            func.coalesce(func.sum(_ENTRY), 0),
            func.coalesce(func.sum(case((UsageEvent.kind == "bot", 1), else_=0)), 0),
            func.count(func.distinct(UsageEvent.user_id)),
            func.max(UsageEvent.created_at),
        ).where(UsageEvent.created_at >= start).group_by(UsageEvent.group_name)
    )).all()
    ev = {g: {"events": int(e), "entries": int(en), "bot_events": int(b), "active": int(u), "last": last}
          for g, e, en, b, u, last in ev_rows}

    plat_rows = (await db.execute(
        select(UsageEvent.group_name, UsageEvent.platform, func.count(func.distinct(UsageEvent.user_id)))
        .where(UsageEvent.created_at >= start).group_by(UsageEvent.group_name, UsageEvent.platform)
    )).all()
    plat: dict[str, dict[str, int]] = {}
    for g, p, u in plat_rows:
        plat.setdefault(g, {})[p] = int(u)

    students = dict((await db.execute(
        select(User.group_name, func.count(User.id)).where(User.role != "teacher").group_by(User.group_name)
    )).all())
    linked_tg = dict((await db.execute(
        select(User.group_name, func.count(User.id)).where(User.tg_id.isnot(None), User.role != "teacher")
        .group_by(User.group_name)
    )).all())
    linked_max = dict((await db.execute(
        select(User.group_name, func.count(UserIdentity.id))
        .join(User, User.id == UserIdentity.user_id).where(UserIdentity.provider == "max")
        .group_by(User.group_name)
    )).all())

    def group_row(name: str) -> dict:
        e = ev.get(name, {"events": 0, "entries": 0, "bot_events": 0, "active": 0, "last": None})
        n = int(students.get(name, 0))
        return {
            "group": name, "students": n,
            "linked_telegram": int(linked_tg.get(name, 0)), "linked_max": int(linked_max.get(name, 0)),
            "active_users": e["active"], "activity_rate_pct": round(e["active"] * 100 / n, 1) if n else 0.0,
            "events": e["events"], "entries": e["entries"], "bot_events": e["bot_events"],
            "events_per_student": round(e["events"] / n, 1) if n else 0.0,
            "by_platform": plat.get(name, {}),
            "last_activity": _msk(e["last"]).isoformat() if e["last"] else None,
        }

    streams = []
    for st in all_streams():
        groups = sorted((group_row(g) for g in groups_of_stream(st.id)), key=lambda r: -r["events"])
        events = sum(g["events"] for g in groups)
        n = sum(g["students"] for g in groups)
        active = sum(g["active_users"] for g in groups)
        streams.append({
            "stream_id": st.id, "name": st.name, "students": n, "active_users": active,
            "activity_rate_pct": round(active * 100 / n, 1) if n else 0.0,
            "events": events, "entries": sum(g["entries"] for g in groups),
            "bot_events": sum(g["bot_events"] for g in groups), "groups": groups,
        })
    streams.sort(key=lambda s: -s["events"])

    known = set(all_group_names())
    staff_events = sum(v["events"] for g, v in ev.items() if g not in known)  # админы/преподаватели (общий тег)
    return {"days": days, "streams": streams, "staff_events": staff_events}


@router.get("/stats/logins")
async def stats_logins(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    platform: str | None = Query(None),
    group: str | None = Query(None),
    user_id: int | None = Query(None),
    only_entries: bool = Query(True, description="только «входы» (без каждого действия в боте)"),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    """Лента: кто, когда, через что (платформа/точка входа) и с какого устройства."""
    q = select(UsageEvent, User.full_name).outerjoin(User, User.id == UsageEvent.user_id)
    if only_entries:
        q = q.where(UsageEvent.is_session == True)  # noqa: E712
    if platform in PLATFORMS:
        q = q.where(UsageEvent.platform == platform)
    if group:
        q = q.where(UsageEvent.group_name == group)
    if user_id:
        q = q.where(UsageEvent.user_id == user_id)
    rows = (await db.execute(q.order_by(UsageEvent.id.desc()).limit(limit).offset(offset))).all()
    return {
        "items": [
            {
                "id": e.id, "at": _msk(e.created_at).isoformat(), "user_id": e.user_id,
                "user": name or "—", "group": e.group_name, "role": e.role,
                "platform": e.platform, "source": e.source, "kind": e.kind,
                "device": e.device, "os": e.os, "browser": e.browser,
            }
            for e, name in rows
        ],
        "limit": limit, "offset": offset,
    }


@router.get("/stats/users")
async def stats_users(
    days: int = Query(30, ge=1, le=365),
    group: str | None = Query(None),
    inactive_only: bool = Query(False, description="только те, кто не заходил за период"),
    limit: int = Query(300, ge=1, le=500),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    """По людям: когда заходил последний раз, сколько входов, какими платформами пользуется."""
    now = datetime.utcnow()
    start = now - timedelta(days=days)

    users_q = select(User).where(User.role != "teacher")
    if group:
        users_q = users_q.where(User.group_name == group)
    users = (await db.execute(users_q.order_by(User.group_name, User.full_name))).scalars().all()
    ids = [u.id for u in users]

    agg = {}
    plats: dict[int, set[str]] = {}
    if ids:
        for uid, last, ent, ev in (await db.execute(
            select(UsageEvent.user_id, func.max(UsageEvent.created_at), func.coalesce(func.sum(_ENTRY), 0),
                   func.count(UsageEvent.id))
            .where(UsageEvent.user_id.in_(ids), UsageEvent.created_at >= start).group_by(UsageEvent.user_id)
        )).all():
            agg[uid] = (last, int(ent), int(ev))
        for uid, p in (await db.execute(
            select(UsageEvent.user_id, UsageEvent.platform)
            .where(UsageEvent.user_id.in_(ids), UsageEvent.created_at >= start).distinct()
        )).all():
            plats.setdefault(uid, set()).add(p)

    items = []
    for u in users:
        last, ent, ev = agg.get(u.id, (None, 0, 0))
        if inactive_only and ev:
            continue
        items.append({
            "id": u.id, "full_name": u.full_name, "group": u.group_name, "role": u.role,
            "has_telegram": bool(u.tg_id),
            "last_activity": _msk(last).isoformat() if last else None,
            "entries": ent, "events": ev, "platforms": sorted(plats.get(u.id, [])),
        })
    # свежие сверху, «никогда не заходили» в конце
    with_act = sorted((i for i in items if i["last_activity"]), key=lambda r: r["last_activity"], reverse=True)
    without = [i for i in items if not i["last_activity"]]
    return {"days": days, "total": len(items), "items": (with_act + without)[:limit]}


# ─── Права старосты / админа ───────────────────────────────────────────────

from pydantic import BaseModel
from app.core.staff_perms import PERM_KEYS, PERM_LABELS, PERM_CODES, load_perms, save_perms


class StaffPermsIn(BaseModel):
    role: str  # admin | starosta
    perms: dict[str, bool]


@router.get("/staff-perms")
async def get_staff_perms(owner: User = Depends(require_owner()), db: AsyncSession = Depends(get_db)):
    # tickets дублирует mail в UI прав — скрываем legacy-ключ из списка чекбоксов
    keys = [k for k in PERM_KEYS if k != "tickets"]
    return {
        "keys": keys,
        "labels": {k: PERM_LABELS[k] for k in keys},
        "codes": {k: PERM_CODES.get(k, f"ALLOW_{k.upper()}") for k in keys},
        "perms": await load_perms(db),
    }


@router.put("/staff-perms")
async def put_staff_perms(payload: StaffPermsIn, owner: User = Depends(require_owner()), db: AsyncSession = Depends(get_db)):
    if payload.role not in ("admin", "starosta"):
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="role: admin|starosta")
    saved = await save_perms(db, payload.role, payload.perms)
    await db.commit()
    return {"role": payload.role, "perms": saved}


# ─── Опрос посещаемости: аналитика надёжности + ручные санкции «Н» ───────────

from fastapi import HTTPException
from app.services import attendance_sanctions as att_sanc


class SanctionSettingsIn(BaseModel):
    enabled: bool | None = None
    hint_misses: int | None = None


class ApplySanctionIn(BaseModel):
    student_id: int
    subject_id: int
    dates: list[str]
    comment: str | None = None


@router.get("/attendance/reliability")
async def attendance_reliability(
    days: int = Query(14, ge=1, le=90),
    group: str | None = Query(default=None),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    """Кто отвечал на утренний опрос / кто пропускал (дни с парами). Только создатель."""
    return await att_sanc.reliability_report(db, group=group, days=days)


@router.get("/attendance/sanctions/settings")
async def get_att_sanction_settings(
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    return await att_sanc.get_sanction_settings(db)


@router.put("/attendance/sanctions/settings")
async def put_att_sanction_settings(
    payload: SanctionSettingsIn,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    return await att_sanc.set_sanction_settings(
        db, enabled=payload.enabled, hint_misses=payload.hint_misses,
    )


@router.post("/attendance/sanctions/apply")
async def apply_att_sanction(
    payload: ApplySanctionIn,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    """Ручное выставление «Н» за выбранные дни пропуска опроса. Без авто-наказания."""
    try:
        return await att_sanc.apply_sanction(
            db,
            owner=owner,
            student_id=payload.student_id,
            subject_id=payload.subject_id,
            dates=payload.dates,
            comment=payload.comment,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/attendance/sanctions/log")
async def att_sanction_log(
    limit: int = Query(50, ge=1, le=200),
    group: str | None = Query(default=None),
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    return {"items": await att_sanc.sanction_log(db, limit=limit, group=group)}


# ─── Определения ролей (только создатели) ─────────────────────────────────────

class RoleDefCreate(BaseModel):
    code: str
    label: str
    mail_inbox: str = "none"
    rank: int = 1


class RoleDefPatch(BaseModel):
    label: str | None = None
    mail_inbox: str | None = None
    rank: int | None = None


@router.get("/roles")
async def list_roles(owner: User = Depends(require_owner()), db: AsyncSession = Depends(get_db)):
    from app.core.role_defs import list_role_defs, serialize_role_def
    rows = await list_role_defs(db)
    await db.commit()
    return {"roles": [serialize_role_def(r) for r in rows]}


@router.post("/roles")
async def create_role(
    payload: RoleDefCreate,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    from app.core.role_defs import create_role_def, serialize_role_def
    try:
        row = await create_role_def(
            db,
            code=payload.code,
            label=payload.label,
            mail_inbox=payload.mail_inbox,
            rank=payload.rank,
        )
        await db.commit()
        return {"status": "ok", "role": serialize_role_def(row)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/roles/{code}")
async def patch_role(
    code: str,
    payload: RoleDefPatch,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    from app.core.role_defs import serialize_role_def, update_role_def
    try:
        row = await update_role_def(
            db,
            code,
            label=payload.label,
            mail_inbox=payload.mail_inbox,
            rank=payload.rank,
        )
        await db.commit()
        return {"status": "ok", "role": serialize_role_def(row)}
    except LookupError:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/roles/{code}")
async def delete_role(
    code: str,
    owner: User = Depends(require_owner()),
    db: AsyncSession = Depends(get_db),
):
    from app.core.role_defs import delete_role_def
    try:
        await delete_role_def(db, code)
        await db.commit()
        return {"status": "ok"}
    except LookupError:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
