"""Тонкое меню MAX: экраны как в Telegram (текст + клавиатура для edit)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled, vip_access, vip_enabled_for
from app.core.groups import can_access_scope, scope_names
from app.models.models import DayNotice, Grade, Homework, HomeworkDone, HomeworkViewed, Lesson, Subject, User
from app.services import schedule_utils as su
from app.services.max_svc import buttons as kb
from app.services.notify import html_to_max_text
from app.services.schedule_utils import day_view_html, get_day_lessons, lessons_dicts
from app.services.scholarship import scholarship_for_user

_MENU_LIMIT = 3500
_MENU_NOTE = "\n\nПолный список — в дневнике."


def clip_menu(text: str) -> str:
    text = (text or "").strip()
    if len(text) <= _MENU_LIMIT:
        return text
    room = _MENU_LIMIT - len(_MENU_NOTE)
    cut = text.rfind("\n", 0, max(room, 1))
    if cut < 1:
        cut = max(room, 1)
    head = text[:cut]
    if head.count("**") % 2 == 1:
        mark = head.rfind("\n", 0, head.rfind("**"))
        if mark > 0:
            cut = mark
    return text[:cut].rstrip() + _MENU_NOTE


async def screen_sch_menu(user: User) -> tuple[str, list]:
    from app.services.campus_schedule import is_teacher_bot

    n = su.now()
    text = html_to_max_text("📅 <b>Расписание</b>\nВыберите период:")
    return text, kb.sch_menu_keyboard(
        su.today_iso(n), su.iso(n.date() + timedelta(days=1)), teacher=is_teacher_bot(user)
    )


async def screen_sch_day(user: User, day_iso: str) -> tuple[str, list]:
    from app.core.config import WEEKDAYS_RU
    from app.services import campus_schedule as campus

    d = su.parse_iso(day_iso)
    nav = kb.day_nav_keyboard(day_iso, su.iso(d - timedelta(days=1)), su.iso(d + timedelta(days=1)))
    if campus.is_teacher_bot(user):
        async with AsyncSessionLocal() as session:
            week = su.study_week(datetime(d.year, d.month, d.day, 12))
            data = await campus.teacher_week_schedule(session, user, week)
        pairs = (data.get("days") or {}).get(WEEKDAYS_RU[d.weekday()]) or []
        text = campus.teacher_day_html(user.full_name or "Преподаватель", day_iso, pairs)
        return clip_menu(html_to_max_text(text)), nav

    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day_iso, user.group_name))
        notices = (await session.execute(
            select(DayNotice).where(
                DayNotice.date_iso == day_iso,
                DayNotice.group_name.in_(scope_names(user.group_name)),
            )
        )).scalars().all()
    text = day_view_html(day_iso, lessons, su.now(), user.group_name)
    if notices:
        marks = "\n".join(f"⚠️ <b>Метка дня:</b> {su.esc(n.text)}" for n in notices)
        text = marks + "\n\n" + text
    return (
        clip_menu(html_to_max_text(text)),
        nav,
    )


async def screen_teacher_week(user: User, week: int | None = None) -> tuple[str, list]:
    from app.services import campus_schedule as campus

    async with AsyncSessionLocal() as session:
        wn = week if week is not None else await su.get_current_academic_week(session)
        data = await campus.teacher_week_schedule(session, user, wn)
    text = campus.teacher_week_html(
        user.full_name or "Преподаватель",
        wn,
        data.get("days") or {},
        data.get("monday") or su.iso(su.week_bounds(wn)[0]),
    )
    return clip_menu(html_to_max_text(text)), kb.teacher_week_keyboard(wn)


async def screen_search_teacher_week(user: User, query: str, week: int) -> tuple[str, list]:
    from app.services import campus_schedule as campus

    async with AsyncSessionLocal() as session:
        sid = campus.resolve_user_stream_id(user)
        items = await campus.find_by_teacher(session, query, sid, week=week)
    monday, _ = su.week_bounds(week)
    title = query
    teachers = sorted({(p.get("teacher") or "").strip() for p in items if (p.get("teacher") or "").strip()})
    if len(teachers) == 1:
        title = teachers[0]
    if not items:
        text = f"👩‍🏫 «{su.esc(query)}»\nНа этой неделе пар не найдено."
    else:
        text = campus.teacher_week_html(title, week, campus.days_map_from_items(items), su.iso(monday))
    return clip_menu(html_to_max_text(text)), kb.teacher_week_keyboard(week, prefix="max:camp:tw")


async def screen_group_week(user: User, group: str, week: int) -> tuple[str, list]:
    from app.services import campus_schedule as campus

    async with AsyncSessionLocal() as session:
        data = await campus.group_week_schedule(session, group, week)
    text = campus.group_week_html(
        group,
        week,
        data.get("days") or {},
        data.get("monday") or su.iso(su.week_bounds(week)[0]),
    )
    groups = campus.campus_group_names(user)
    idx = groups.index(group) if group in groups else 0
    return clip_menu(html_to_max_text(text)), kb.campus_group_week_keyboard(idx, week)


async def screen_free_rooms(user: User, day: str, pair: int) -> str:
    from app.services import campus_schedule as campus

    async with AsyncSessionLocal() as session:
        sid = campus.resolve_user_stream_id(user)
        payload = await campus.free_rooms(session, day, pair, sid)
    return clip_menu(html_to_max_text(campus.free_rooms_text(payload)))


async def screen_room_search(user: User, query: str) -> str:
    from app.services import campus_schedule as campus

    async with AsyncSessionLocal() as session:
        sid = campus.resolve_user_stream_id(user)
        items = await campus.find_by_room(session, query, sid)
    if not items:
        return f"🔎 Аудитория «{query}»: ничего не найдено."
    lines = [f"🔎 Аудитория «{query}» — найдено {len(items)}:", ""]
    for p in items[:40]:
        raw_day = p.get("date_iso") or ""
        day = su.fmt_dmy(raw_day) if raw_day and len(raw_day) == 10 else (p.get("day") or raw_day)
        week = f" · нед.{p['week_num']}" if p.get("week_num") else ""
        room = f" · ауд. {p['room']}" if p.get("room") else ""
        groups = ", ".join(p.get("groups") or [p.get("group_name") or ""])
        lines.append(
            f"• {day}{week} · {p.get('pair_number')} пара · {p.get('time_str') or ''}{room}\n"
            f"  {p.get('subject_name') or '—'} · {groups}\n"
            f"  {p.get('teacher') or ''}"
        )
    if len(items) > 40:
        lines.append(f"\n…ещё {len(items) - 40}")
    return clip_menu(html_to_max_text("\n".join(lines)))


async def screen_sch_calendar(user: User, year: int, month: int) -> tuple[str, list]:
    _ = user
    text = html_to_max_text(f"🗓 <b>Выбери день</b> ({month:02d}.{year}):")
    return text, kb.month_keyboard(year, month, su.today_iso())


async def text_schedule_today(user: User) -> str:
    text, _ = await screen_sch_day(user, su.today_iso())
    return text


async def _unviewed_ids(session, user_id: int) -> set[int]:
    viewed = set((await session.execute(
        select(HomeworkViewed.homework_id).where(HomeworkViewed.student_id == user_id)
    )).scalars().all())
    active = (await session.execute(
        select(Homework.id).where(Homework.archived == False)  # noqa: E712
    )).scalars().all()
    return {hid for hid in active if hid not in viewed}


async def screen_hw_menu(user: User) -> tuple[str, list]:
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,  # noqa: E712
                Homework.group_name.in_(scope_names(user.group_name)),
            )
        )).all()
        unviewed = await _unviewed_ids(session, user.id)

    by_subject: dict[int, list] = {}
    for hw, subj in rows:
        by_subject.setdefault(subj.id, []).append((hw, subj))
    subjects = []
    for sid, items in by_subject.items():
        subj = items[0][1]
        fresh = any(hw.id in unviewed for hw, _ in items)
        subjects.append((sid, f"{subj.emoji} {subj.name}", fresh))

    if not subjects:
        text = html_to_max_text(
            f"🎉 Для группы <b>{su.esc(user.group_name)}</b> нет актуальных домашних заданий."
        )
        return text, kb.hw_subjects_keyboard([])
    text = html_to_max_text(f"📚 <b>Домашние задания ({su.esc(user.group_name)})</b>\nВыбери предмет:")
    return text, kb.hw_subjects_keyboard(subjects)


async def screen_hw_subject(user: User, subject_id: int) -> tuple[str, list] | None:
    async with AsyncSessionLocal() as session:
        subj = await session.get(Subject, subject_id)
        if not subj or not can_access_scope(user, subj.group_name):
            return None
        rows = (await session.execute(
            select(Homework).where(
                Homework.subject_id == subject_id,
                Homework.archived == False,  # noqa: E712
                Homework.group_name.in_(scope_names(user.group_name)),
            ).order_by(Homework.id.desc())
        )).scalars().all()
        done_ids = set((await session.execute(
            select(HomeworkDone.homework_id).where(HomeworkDone.student_id == user.id)
        )).scalars().all())
    items = []
    for hw in rows:
        mark = "✅ " if hw.id in done_ids else ""
        due = f" · до {su.fmt_dmy(hw.due_date)}" if hw.due_date and len(hw.due_date) == 10 else ""
        items.append((hw.id, f"{mark}{hw.title}{due}"))
    text = html_to_max_text(f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nВыбери задание:")
    if not items:
        text = html_to_max_text(f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\nНет активных ДЗ.")
    return text, kb.hw_list_keyboard(subject_id, items)


async def screen_hw_detail(user: User, hw_id: int) -> tuple[str, list] | None:
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(Homework.id == hw_id)
        )).first()
        if not row:
            return None
        hw, subj = row
        if not can_access_scope(user, hw.group_name):
            return None
        is_vip = await vip_access(session, user)
        vip_on = await vip_enabled_for(session, user)
        done = (await session.execute(
            select(HomeworkDone.id).where(
                HomeworkDone.student_id == user.id, HomeworkDone.homework_id == hw_id,
            )
        )).scalar_one_or_none()
        viewed = (await session.execute(
            select(HomeworkViewed.id).where(
                HomeworkViewed.student_id == user.id, HomeworkViewed.homework_id == hw_id,
            )
        )).scalar_one_or_none()
        if not viewed:
            session.add(HomeworkViewed(student_id=user.id, homework_id=hw_id))
            await session.commit()

    lines = [f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>", f"🏷 <b>{su.esc(hw.title)}</b>"]
    if hw.task_text:
        lines.append(f"📝 {su.esc(hw.task_text)}")
    if hw.due_date:
        due = (
            f"📅 Сдать до: <b>{su.fmt_dmy(hw.due_date)}</b>"
            if len(hw.due_date) == 10
            else f"📅 Срок: <b>{su.esc(hw.due_date)}</b>"
        )
        if getattr(hw, "due_pair", None):
            due += f" · к {hw.due_pair} паре"
        lines.append(due)
    if hw.explanation:
        lines.append(f"💡 {su.esc(hw.explanation)}")
    if hw.solution_text and vip_on:
        if is_vip:
            lines.append(f"\n👑 <b>ГДЗ:</b>\n{su.esc(hw.solution_text)}")
        else:
            lines.append("\n🔒 Решение доступно VIP")
    if done:
        lines.append("✅ Отмечено как выполненное")
    lines.append("\n📎 Файлы удобнее скачать в дневнике.")
    return (
        clip_menu(html_to_max_text("\n".join(lines))),
        kb.hw_detail_keyboard(hw.id, hw.subject_id, is_done=bool(done)),
    )


async def toggle_hw_done(user: User, hw_id: int) -> tuple[str, list] | None:
    async with AsyncSessionLocal() as session:
        hw = await session.get(Homework, hw_id)
        if not hw or not can_access_scope(user, hw.group_name):
            return None
        row = (await session.execute(
            select(HomeworkDone).where(
                HomeworkDone.student_id == user.id, HomeworkDone.homework_id == hw_id,
            )
        )).scalar_one_or_none()
        if row:
            await session.delete(row)
        else:
            session.add(HomeworkDone(student_id=user.id, homework_id=hw_id))
        await session.commit()
    return await screen_hw_detail(user, hw_id)


async def screen_hw_done_list(user: User) -> tuple[str, list]:
    from app.services.notify import NotifyButton

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .join(HomeworkDone, HomeworkDone.homework_id == Homework.id)
            .where(
                HomeworkDone.student_id == user.id,
                Homework.group_name.in_(scope_names(user.group_name)),
            )
            .order_by(HomeworkDone.id.desc())
            .limit(12)
        )).all()
    if not rows:
        return (
            "📥 Выполненных ДЗ пока нет.",
            kb.back_home_keyboard(back_callback="max:hw", back_text="◀ К ДЗ"),
        )
    lines = ["📥 <b>Выполненные:</b>"]
    btn_rows: list[list] = []
    for hw, subj in rows:
        lines.append(f"• {subj.emoji} {su.esc(subj.name)} — {su.esc(hw.title)}")
        btn_rows.append([NotifyButton(
            text=f"{subj.emoji} {hw.title}"[:40],
            callback=f"max:hw:v:{hw.id}",
        )])
    btn_rows.append([NotifyButton(text="◀ К ДЗ", callback="max:hw")])
    btn_rows.append(kb.home_row())
    return clip_menu(html_to_max_text("\n".join(lines))), kb.render_max_keyboard(btn_rows) or []


async def text_homework(user: User) -> str:
    text, _ = await screen_hw_menu(user)
    return text


async def screen_grades(user: User) -> tuple[str, list]:
    async with AsyncSessionLocal() as session:
        subjects = (await session.execute(
            select(Subject).where(Subject.group_name.in_(scope_names(user.group_name))).order_by(Subject.id)
        )).scalars().all()
        lines = [f"📊 <b>Успеваемость ({su.esc(user.group_name)}):</b>"]
        any_vals = False
        for subj in subjects:
            lesson_ids = (await session.execute(
                select(Lesson.id).where(
                    Lesson.subject_id == subj.id,
                    Lesson.group_name.in_(scope_names(user.group_name)),
                )
            )).scalars().all()
            if not lesson_ids:
                continue
            grades = (await session.execute(
                select(Grade).where(Grade.student_id == user.id, Grade.lesson_id.in_(lesson_ids))
            )).scalars().all()
            if not grades:
                continue
            any_vals = True
            values = [g.value for g in grades]
            hidden = 0
            if len(values) > 12:
                hidden = len(values) - 12
                values = values[-12:]
            vals = ", ".join(values)
            if hidden:
                vals = f"{vals} (+{hidden})"
            lines.append(f"• <b>{su.esc(subj.name)}</b>: {su.esc(vals)}")
        if not any_vals:
            lines.append("Пока нет оценок.")
        if await feature_enabled(session, "scholarship", user.group_name):
            sch = await scholarship_for_user(session, user)
            lines.append(f"\n🎓 Стипендия: {su.esc(sch['label'])}")
    return clip_menu(html_to_max_text("\n".join(lines))), kb.back_home_keyboard()


async def text_grades(user: User) -> str:
    text, _ = await screen_grades(user)
    return text
