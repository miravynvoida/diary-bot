"""Поиск по аудиториям / преподавателям и свободные аудитории по потоку.

Каталог аудиторий = CAMPUS_ROOMS (env / system_settings) ∪ все непустые room из расписания групп потока.
Занятость слота считается через get_day_lessons по каждой группе (date_iso перекрывает шаблон).
"""
from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PAIR_SLOTS, WEEKDAYS_RU
from app.core.groups import (
    groups_of_stream,
    get_stream,
    is_global_admin,
    scope_names,
    stream_id_of,
    user_stream_id,
)
from app.models.models import ScheduleItem, SystemSetting, User
from app.services import schedule_utils as su

_EMPTY_ROOM = re.compile(r"^[\s\-—–./]*$")
_ROOM_PREFIX_RE = re.compile(r"^(?:ауд(?:итория)?\.?|каб(?:инет)?\.?|room)\s*", re.IGNORECASE)


def norm_room(s: str | None) -> str:
    raw = " ".join((s or "").strip().split())
    if not raw or _EMPTY_ROOM.match(raw):
        return ""
    key = raw.casefold().replace("ё", "е")
    # «Спортивный зал» и его сокращения — одна аудитория «С/зал»
    for alias in ("спортивный зал", "спортзал", "с/зал", "с/з", "сз"):
        if key == alias:
            return "с/зал"
    key = _ROOM_PREFIX_RE.sub("", key).strip(" .")
    return re.sub(r"\s+", "", key)


def display_room(s: str | None) -> str:
    return " ".join((s or "").strip().split())


def _env_campus_rooms() -> list[str]:
    from app.core.config import CAMPUS_ROOMS
    return [display_room(x) for x in CAMPUS_ROOMS if display_room(x)]


async def _setting_campus_rooms(db: AsyncSession) -> list[str]:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == "campus_rooms"))).scalar_one_or_none()
    if not row or not row.value:
        return []
    return [display_room(x) for x in row.value.split(",") if display_room(x)]


def resolve_user_stream_id(user: User, group: str | None = None) -> int:
    """Поток для campus-запросов. Админ может указать группу/тег; иначе — свой поток."""
    if group:
        sid = stream_id_of(group)
        if sid is None:
            raise ValueError(f"Неизвестная группа: {group}")
        if is_global_admin(user):
            return sid
        own = user_stream_id(user)
        if own is not None and own != sid:
            raise PermissionError("Чужой поток")
        return sid
    sid = user_stream_id(user)
    if sid is None and is_global_admin(user):
        # админ без group — поток по умолчанию (первый в реестре)
        from app.core.groups import all_streams
        streams = all_streams()
        if not streams:
            raise ValueError("Нет потоков")
        return streams[0].id
    if sid is None:
        raise PermissionError("Нет потока")
    return sid


async def rooms_catalog(db: AsyncSession, stream_id: int) -> list[str]:
    groups = groups_of_stream(stream_id)
    if not groups:
        return []
    rows = (
        await db.execute(
            select(ScheduleItem.room).where(
                ScheduleItem.group_name.in_(groups),
                ScheduleItem.room.is_not(None),
                ScheduleItem.room != "",
            )
        )
    ).scalars().all()
    by_norm: dict[str, str] = {}
    for src in (_env_campus_rooms() + await _setting_campus_rooms(db) + list(rows)):
        disp = display_room(src)
        key = norm_room(disp)
        if not key:
            continue
        by_norm.setdefault(key, disp)
    return sorted(by_norm.values(), key=lambda x: x.casefold())


async def day_occupancy(
    db: AsyncSession, date_iso: str, pair_number: int, stream_id: int
) -> list[dict]:
    """Занятые аудитории в слот: [{room, group, subject, teacher, status}, …]."""
    occupied: list[dict] = []
    seen: set[str] = set()
    for group in groups_of_stream(stream_id):
        lessons = await su.get_day_lessons(db, date_iso, group)
        for ls in lessons:
            if ls.pair_number != pair_number:
                continue
            if (ls.status or "normal") == "canceled":
                continue
            room = display_room(ls.room)
            key = norm_room(room)
            if not key:
                continue
            if key in seen:
                # уже занята — дополняем список групп в одной записи
                for item in occupied:
                    if norm_room(item["room"]) == key:
                        if group not in item["groups"]:
                            item["groups"].append(group)
                        break
                continue
            seen.add(key)
            occupied.append({
                "room": room,
                "groups": [group],
                "group": group,
                "subject": ls.subject_name,
                "teacher": ls.teacher or "",
                "status": ls.status or "normal",
                "pair_number": pair_number,
            })
    return occupied


async def free_rooms(
    db: AsyncSession, date_iso: str, pair_number: int, stream_id: int
) -> dict:
    catalog = await rooms_catalog(db, stream_id)
    occupied = await day_occupancy(db, date_iso, pair_number, stream_id)
    busy_keys = {norm_room(o["room"]) for o in occupied}
    free = [r for r in catalog if norm_room(r) not in busy_keys]
    st = get_stream(stream_id)
    start, end = PAIR_SLOTS.get(pair_number, ("?", "?"))
    return {
        "date": date_iso,
        "pair_number": pair_number,
        "time": f"{start}–{end}",
        "stream_id": stream_id,
        "stream_name": st.name if st else "",
        "catalog_count": len(catalog),
        "free": free,
        "occupied": occupied,
    }


def _template_date_iso(item: ScheduleItem) -> str | None:
    """Дата шаблонной пары: week_num + день недели."""
    if not item.week_num or not item.day:
        return None
    try:
        idx = WEEKDAYS_RU.index(item.day)
    except ValueError:
        return None
    monday, _ = su.week_bounds(int(item.week_num))
    return su.iso(monday + timedelta(days=idx))


def _pair_dict(item: ScheduleItem, *, group: str | None = None, date_iso: str | None = None) -> dict:
    st, en = su.pair_times(item.pair_number, item.start_time, item.end_time)
    d_iso = date_iso or item.date_iso or _template_date_iso(item)
    weekday = ""
    if d_iso:
        try:
            weekday = WEEKDAYS_RU[su.parse_iso(d_iso).weekday()]
        except Exception:
            weekday = item.day or ""
    else:
        weekday = item.day or ""
    return {
        "id": item.id,
        "group_name": group or item.group_name,
        "week_num": item.week_num,
        "day": weekday,
        "date_iso": d_iso,
        "pair_number": item.pair_number,
        "start_time": st,
        "end_time": en,
        "time_str": f"{st}–{en}",
        "subject_name": item.subject_name,
        "lesson_type": item.lesson_type,
        "teacher": item.teacher or "",
        "room": display_room(item.room),
        "status": item.status or "normal",
        "replacement_note": item.replacement_note,
    }


async def find_by_room(
    db: AsyncSession, room_query: str, stream_id: int, *, week: int | None = None, limit: int = 80
) -> list[dict]:
    q = norm_room(room_query)
    if not q:
        return []
    groups = groups_of_stream(stream_id)
    if not groups:
        return []
    stmt = select(ScheduleItem).where(ScheduleItem.group_name.in_(groups), ScheduleItem.room != "")
    if week is not None:
        stmt = stmt.where(ScheduleItem.week_num == week)
    items = (await db.execute(stmt.order_by(ScheduleItem.week_num, ScheduleItem.day, ScheduleItem.pair_number))).scalars().all()
    out: list[dict] = []
    for it in items:
        if (it.status or "normal") == "canceled":
            continue
        if q not in norm_room(it.room):
            continue
        out.append(_pair_dict(it))
        if len(out) >= limit:
            break
    return out


def _teacher_match(haystack: str, needle: str) -> bool:
    h = " ".join((haystack or "").casefold().replace("ё", "е").split())
    n = " ".join((needle or "").casefold().replace("ё", "е").split())
    if not n or len(n) < 2:
        return False
    return n in h


def _teacher_aliases(user: User) -> list[str]:
    aliases = [user.full_name or ""]
    parts = (user.full_name or "").split()
    if parts:
        aliases.append(parts[0])
    return [a for a in aliases if a]


def lesson_belongs_to_teacher(lesson: ScheduleItem, aliases: list[str], subject_names: list[str]) -> bool:
    """Пара принадлежит преподавателю.

    Если в сетке указан преподаватель — смотрим только на него (две «Математики»
    у разных педагогов не смешиваются). Если поле пустое — запасной путь по
    назначенной дисциплине группы.
    """
    teacher = (lesson.teacher or "").strip()
    if teacher:
        return any(_teacher_match(teacher, a) for a in aliases)
    if subject_names:
        return any(su.same_subject(lesson.subject_name, n) for n in subject_names)
    return False


def _joint_pair_key(raw: dict) -> tuple | None:
    """Ключ склейки: одна дата, один номер пары, одна аудитория.

    Если аудитория не указана — склеиваем по преподавателю и номеру пары:
    совместная лекция двух групп часто записана без кабинета.
    """
    date_key = raw.get("date_iso") or f"{raw.get('week_num') or ''}|{raw.get('day') or ''}"
    pair_no = raw.get("pair_number")
    status = raw.get("status") or "normal"
    room = norm_room(raw.get("room"))
    if room:
        return ("room", date_key, pair_no, room, status)
    teacher = " ".join((raw.get("teacher") or "").casefold().replace("ё", "е").split())
    if teacher and pair_no:
        return ("teacher", date_key, pair_no, teacher, status)
    return None


def _merge_subjects(hit: dict, raw: dict) -> None:
    names: list[str] = []
    for src in (hit.get("subject_name"), raw.get("subject_name")):
        for part in str(src or "").split(" / "):
            name = part.strip()
            if name and name not in names:
                names.append(name)
    if names:
        hit["subject_name"] = " / ".join(names)


def merge_joint_teacher_pairs(pairs: list[dict]) -> list[dict]:
    """Одна пара в одно время в одной аудитории — одна строка со всеми группами."""
    merged: list[dict] = []
    index: dict[tuple, dict] = {}
    for raw in pairs:
        key = _joint_pair_key(raw)
        group = (raw.get("group_name") or "").strip()
        if key is None:
            item = dict(raw)
            item["groups"] = list(raw.get("groups") or ([group] if group else []))
            merged.append(item)
            continue
        hit = index.get(key)
        if hit is None:
            item = dict(raw)
            item["groups"] = list(raw.get("groups") or ([group] if group else []))
            index[key] = item
            merged.append(item)
            continue
        groups = hit.setdefault("groups", [hit.get("group_name") or ""])
        extra = list(raw.get("groups") or ([group] if group else []))
        for g in extra:
            if g and g not in groups:
                groups.append(g)
        groups[:] = [g for g in groups if g]
        groups.sort()
        hit["group_name"] = ", ".join(groups)
        _merge_subjects(hit, raw)
        if not (hit.get("room") or "").strip() and (raw.get("room") or "").strip():
            hit["room"] = raw.get("room")
    return merged


def merge_teacher_search_items(items: list[dict]) -> list[dict]:
    """Склеить совместные пары внутри каждого дня, сохранив порядок дней."""
    by_day: dict[str, list[dict]] = {}
    order: list[str] = []
    for raw in items:
        key = str(raw.get("date_iso") or f"{raw.get('week_num') or ''}|{raw.get('day') or ''}")
        if key not in by_day:
            by_day[key] = []
            order.append(key)
        by_day[key].append(raw)
    out: list[dict] = []
    for key in order:
        day_items = merge_joint_teacher_pairs(by_day[key])
        day_items.sort(key=lambda p: (p.get("pair_number") or 0, p.get("group_name") or ""))
        out.extend(day_items)
    return out


async def _teacher_aliases_for_query(db: AsyncSession, q: str, stream_id: int) -> set[str]:
    aliases = {q}
    teachers = (await db.execute(select(User).where(User.role == "teacher"))).scalars().all()
    for t in teachers:
        if stream_id_of(t.group_name) != stream_id:
            continue
        if _teacher_match(t.full_name, q):
            aliases.add(t.full_name)
            parts = (t.full_name or "").split()
            if parts:
                aliases.add(parts[0])
    return aliases


async def _teacher_pairs_on_days(
    db: AsyncSession,
    groups: list[str],
    aliases: set[str],
    days: list,
    *,
    limit: int,
    skip_canceled: bool,
) -> list[dict]:
    out: list[dict] = []
    for d in days:
        day_iso = su.iso(d)
        for group in groups:
            for ls in await su.get_day_lessons(db, day_iso, group):
                if skip_canceled and (ls.status or "normal") == "canceled":
                    continue
                if not any(_teacher_match(ls.teacher, a) for a in aliases):
                    continue
                out.append(_pair_dict(ls, group=group, date_iso=day_iso))
                if len(out) >= limit:
                    return out
    return out


async def find_by_teacher(
    db: AsyncSession,
    name_query: str,
    stream_id: int,
    *,
    week: int | None = None,
    days_ahead: int | None = 14,
    limit: int = 5000,
) -> list[dict]:
    """Пары преподавателя: матч по ScheduleItem.teacher.

    week — учебная неделя, дни разворачиваются через get_day_lessons (точечные даты и замены).
    days_ahead — окно от сегодня. Без week и days_ahead — шаблон сетки с вычисленной датой.
    """
    q = (name_query or "").strip()
    if len(q) < 2:
        return []
    groups = groups_of_stream(stream_id)
    if not groups:
        return []

    aliases = await _teacher_aliases_for_query(db, q, stream_id)

    if week is not None:
        monday, _ = su.week_bounds(week)
        days = [monday + timedelta(days=i) for i in range(7)]
        return merge_teacher_search_items(await _teacher_pairs_on_days(
            db, groups, aliases, days, limit=limit, skip_canceled=False
        ))

    if days_ahead is not None:
        today = su.now().date()
        days = [today + timedelta(days=i) for i in range(max(1, days_ahead) + 1)]
        return merge_teacher_search_items(await _teacher_pairs_on_days(
            db, groups, aliases, days, limit=limit, skip_canceled=True
        ))

    stmt = select(ScheduleItem).where(ScheduleItem.group_name.in_(groups))
    items = (await db.execute(stmt.order_by(ScheduleItem.week_num, ScheduleItem.day, ScheduleItem.pair_number))).scalars().all()
    out: list[dict] = []
    for it in items:
        if (it.status or "normal") == "canceled":
            continue
        if not any(_teacher_match(it.teacher, a) for a in aliases):
            continue
        out.append(_pair_dict(it))
        if len(out) >= limit:
            break
    return merge_teacher_search_items(out)


async def teacher_week_schedule(db: AsyncSession, user: User, week: int) -> dict:
    """Неделя преподавателя: все его пары по всем группам, где он ведёт дисциплины."""
    from app.core.groups import (
        group_exists,
        groups_of_stream,
        is_global_admin,
        is_shared_tag,
        stream_id_of,
        all_group_names,
    )
    from app.models.models import Subject

    subjects = (
        await db.execute(select(Subject).where(Subject.teacher_user_id == user.id))
    ).scalars().all()

    taught: dict[str, list[str]] = {}
    for s in subjects:
        g = (s.group_name or "").strip()
        names: list[str] = []
        if is_shared_tag(g):
            names = groups_of_stream(stream_id_of(g))
        elif group_exists(g):
            names = [g]
        for grp in names:
            taught.setdefault(grp, []).append(s.name or "")

    # Ищем по ФИО во всех группах потока: в сетке преподаватель — свободный текст,
    # назначения дисциплин нужны только если поле teacher пустое.
    if is_global_admin(user):
        groups = [g for g in all_group_names() if group_exists(g)]
    else:
        sid = stream_id_of(user.group_name)
        groups = [g for g in groups_of_stream(sid) if group_exists(g)]
        for grp in taught:
            if grp not in groups and group_exists(grp):
                groups.append(grp)
    aliases = _teacher_aliases(user)

    monday, sunday = su.week_bounds(week)
    days_map: dict[str, list] = {d: [] for d in ("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ")}
    for i, code in enumerate(("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ")):
        day_iso = su.iso(monday + timedelta(days=i))
        day_pairs: list[dict] = []
        for group in groups:
            subj_names = taught.get(group) or []
            for ls in await su.get_day_lessons(db, day_iso, group):
                if not lesson_belongs_to_teacher(ls, aliases, subj_names):
                    continue
                day_pairs.append(_pair_dict(ls, group=group, date_iso=day_iso))
        days_map[code] = merge_joint_teacher_pairs(day_pairs)
        days_map[code].sort(key=lambda p: (p.get("pair_number") or 0, p.get("group_name") or ""))

    current = await su.get_current_academic_week(db)
    return {
        "group_name": "",
        "week": week,
        "current_week": current,
        "monday": su.iso(monday),
        "sunday": su.iso(sunday),
        "days": days_map,
        "groups": groups,
    }


async def group_week_schedule(db: AsyncSession, group: str, week: int) -> dict:
    """Неделя группы в формате, удобном для TeacherPortal (дни ПН–СБ)."""
    current = await su.get_current_academic_week(db)
    stmt = (
        select(ScheduleItem)
        .where(ScheduleItem.week_num == week, ScheduleItem.group_name.in_(scope_names(group)))
        .order_by(ScheduleItem.pair_number)
    )
    items = (await db.execute(stmt)).scalars().all()
    days_map: dict[str, list] = {d: [] for d in ("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ")}
    for item in items:
        if item.day in days_map:
            days_map[item.day].append(_pair_dict(item))
    monday, sunday = su.week_bounds(week)
    return {
        "group_name": group,
        "week": week,
        "current_week": current,
        "monday": su.iso(monday),
        "sunday": su.iso(sunday),
        "days": days_map,
    }


def free_rooms_text(payload: dict) -> str:
    """Текст для бота / копирования."""
    free = payload.get("free") or []
    occupied = payload.get("occupied") or []
    d_iso = str(payload.get("date") or "")
    date_label = su.fmt_dmy(d_iso) if len(d_iso) == 10 and d_iso[4:5] == "-" else d_iso
    lines = [
        f"🚪 Свободные аудитории",
        f"📅 {date_label} · {payload.get('pair_number')} пара ({payload.get('time')})",
        f"🏛 {payload.get('stream_name') or 'поток'}",
        "",
    ]
    if free:
        lines.append("Свободны:")
        lines.append(", ".join(free))
    else:
        lines.append("Свободных аудиторий в каталоге нет (или все заняты).")
    if occupied:
        lines.append("")
        lines.append("Заняты:")
        for o in occupied[:40]:
            groups = ", ".join(o.get("groups") or [o.get("group", "")])
            lines.append(f"• {o['room']} — {groups}: {o.get('subject', '')}")
    return "\n".join(lines)


DAY_FULL = {
    "ПН": "Понедельник",
    "ВТ": "Вторник",
    "СР": "Среда",
    "ЧТ": "Четверг",
    "ПТ": "Пятница",
    "СБ": "Суббота",
    "ВС": "Воскресенье",
}
WEEK_DAY_CODES = ("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ")


def is_teacher_bot(user: User | None) -> bool:
    return bool(user) and (getattr(user, "role", None) or "").strip().lower() in ("teacher", "curator")


def teacher_pair_line_html(p: dict) -> str:
    groups = ", ".join(g for g in (p.get("groups") or [p.get("group_name") or ""]) if g)
    room = f" · ауд. {su.esc(p.get('room') or '')}" if p.get("room") else ""
    status = p.get("status") or "normal"
    mark = ""
    if status == "canceled":
        mark = " · отмена"
    elif status == "replaced":
        mark = " · замена"
    note = (p.get("replacement_note") or "").strip()
    extra = f"\n  {su.esc(note)}" if note and note.upper() != "ИТО" else ("\n  ИТО" if note.upper() == "ИТО" else "")
    return (
        f"• <b>{p.get('pair_number')} пара</b> ({su.esc(p.get('time_str') or '')}){room}{mark}\n"
        f"  {su.esc(p.get('subject_name') or '—')} · {su.esc(groups)}"
        + extra
    )


def days_map_from_items(items: list[dict]) -> dict[str, list[dict]]:
    days = {code: [] for code in WEEK_DAY_CODES}
    for p in items:
        code = p.get("day") or ""
        if code in days:
            days[code].append(p)
    for code in days:
        days[code].sort(key=lambda x: (x.get("pair_number") or 0, x.get("group_name") or ""))
    return days


def teacher_week_html(title: str, week: int, days_map: dict[str, list[dict]], monday_iso: str) -> str:
    monday = su.parse_iso(monday_iso)
    sunday = su.iso(monday + timedelta(days=6))
    lines = [
        f"👩‍🏫 <b>{su.esc(title)}</b>",
        f"Неделя {week} · {su.fmt_dmy(monday_iso)} — {su.fmt_dmy(sunday)}",
        "",
    ]
    for i, code in enumerate(WEEK_DAY_CODES):
        day_iso = su.iso(monday + timedelta(days=i))
        pairs = days_map.get(code) or []
        lines.append(f"<b>{DAY_FULL[code]} · {su.fmt_dmy(day_iso)}</b>")
        if not pairs:
            lines.append("Пар нет")
        else:
            for p in pairs:
                lines.append(teacher_pair_line_html(p))
        lines.append("")
    return "\n".join(lines).strip()


def campus_group_names(user: User) -> list[str]:
    """Группы потока, чьё расписание можно открыть из кампуса."""
    from app.core.groups import all_group_names, group_exists, groups_of_stream, is_global_admin

    if is_global_admin(user):
        return [g for g in all_group_names() if group_exists(g)]
    sid = resolve_user_stream_id(user)
    return [g for g in groups_of_stream(sid) if group_exists(g)]


_CAMPUS_VIEW_ROLES = frozenset({
    "teacher", "curator", "admin", "uch_otdel", "director", "founder",
    "starosta", "zam_starosta",
})


def can_view_campus_group(user: User, group: str) -> bool:
    from app.core.groups import (
        _has_teacher_role,
        can_access_scope,
        group_exists,
        is_curator_user,
        is_global_admin,
        stream_id_of,
    )

    if not group or not group_exists(group):
        return False
    if is_global_admin(user) or can_access_scope(user, group):
        return True
    role = (getattr(user, "role", None) or "").strip()
    staff = role in _CAMPUS_VIEW_ROLES or _has_teacher_role(user) or is_curator_user(user)
    if not staff:
        return False
    try:
        return stream_id_of(group) == resolve_user_stream_id(user)
    except (PermissionError, ValueError):
        return False


def group_week_html(group: str, week: int, days_map: dict[str, list[dict]], monday_iso: str) -> str:
    monday = su.parse_iso(monday_iso)
    sunday = su.iso(monday + timedelta(days=6))
    lines = [
        f"📅 <b>{su.esc(group)}</b>",
        f"Неделя {week} · {su.fmt_dmy(monday_iso)} — {su.fmt_dmy(sunday)}",
        "",
    ]
    for i, code in enumerate(WEEK_DAY_CODES):
        day_iso = su.iso(monday + timedelta(days=i))
        pairs = days_map.get(code) or []
        lines.append(f"<b>{DAY_FULL[code]} · {su.fmt_dmy(day_iso)}</b>")
        if not pairs:
            lines.append("Пар нет")
        else:
            for p in pairs:
                room = f" · ауд. {su.esc(p.get('room') or '')}" if p.get("room") else ""
                teacher = f" · {su.esc(p.get('teacher') or '')}" if p.get("teacher") else ""
                lines.append(
                    f"• <b>{p.get('pair_number')} пара</b> ({su.esc(p.get('time_str') or '')}){room}\n"
                    f"  {su.esc(p.get('subject_name') or '—')}{teacher}"
                )
        lines.append("")
    return "\n".join(lines).strip()


def teacher_day_html(title: str, day_iso: str, pairs: list[dict]) -> str:
    try:
        code = WEEKDAYS_RU[su.parse_iso(day_iso).weekday()]
        day_name = DAY_FULL.get(code, code)
    except Exception:
        day_name = day_iso
    lines = [
        f"👩‍🏫 <b>{su.esc(title)}</b>",
        f"{day_name} · {su.fmt_dmy(day_iso)}",
        "",
    ]
    if not pairs:
        lines.append("Пар нет.")
    else:
        for p in pairs:
            lines.append(teacher_pair_line_html(p))
    return "\n".join(lines)
