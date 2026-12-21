"""Минутный тик (порт bot/services/jobs.py инфобота на SQLAlchemy + group_name).

Дедуп — через notif_log (day, kind, key):
  att_ask:{tg_id}  att_rem:{tg_id}:{off}  att_sum:all(группа)
  pair:{pair_no}:{tg_id}:{min}  hw_tmrw:{tg_id}  tmrw:{tg_id}
"""
import asyncio
from datetime import timedelta

from sqlalchemy import select, or_

from app.core.config import (
    ADMIN_IDS, MSK,
    ATTENDANCE_ASK_MINUTES, ATTENDANCE_REMIND_MINUTES, ATTENDANCE_SUMMARY_MINUTES,
)
from app.core.database import AsyncSessionLocal
from app.core.groups import all_group_names, scope_names
from app.models.models import User, Homework, Attendance, Subject
from app.core.features import feature_enabled
from app.services import schedule_utils as su
from app.services.attendance_utils import loads_pairs
from app.services.homework_utils import archive_expired_homework
from app.services.notify import attendance_notify_buttons, notify_user
from app.services.schedule_utils import (
    get_day_lessons, lessons_dicts, notif_once, lesson_block_html, is_inside_any_lesson,
)

# анти-спам: не слать «через N мин», если осталось меньше этого порога
MIN_LEAD_MINUTES = 2


def _same_hm(target_hm: str, n) -> bool:
    return n.strftime("%H:%M") == target_hm


async def tick():
    """Вызывается раз в минуту из run.py (APScheduler cron second=0)."""
    try:
        await _tick_inner()
    except Exception as e:  # джоб не должен уронить планировщик
        print(f"⚠️ tick error: {e!r}")


async def _tick_inner():
    n = su.now()
    day = su.today_iso(n)
    tomorrow = su.iso(n.date() + timedelta(days=1))

    async with AsyncSessionLocal() as session:
        await archive_expired_homework(session, n)  # пара прошла → ДЗ в архив

    try:
        from app.services.grade_notify import flush_pending_grade_notifications

        await flush_pending_grade_notifications()
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ instant grade notify: {e!r}")

    for group in all_group_names():
        await _attendance_flow(n, day, group)
        await _pair_reminders(n, day, group)
        await _hw_tomorrow(n, tomorrow, group)
        await _tomorrow_schedule(n, tomorrow, group)


async def _muted_or_off(u: User) -> bool:
    """Тишина/блок/выкл. Канал доставки (TG/MAX) выбирает notify_user — tg_id не обязателен."""
    return bool(u.is_muted or u.is_blocked or u.notification_mode == "off")


async def _attendance_flow(n, day: str, group: str):
    async with AsyncSessionLocal() as session:
        if not await feature_enabled(session, "attendance", group):
            return  # у этой группы/потока опрос выключен
        lessons = lessons_dicts(await get_day_lessons(session, day, group))
        if not lessons:
            return
        first_start = lessons[0]["start_time"]
        ask_dt = _hm_shift(first_start, -ATTENDANCE_ASK_MINUTES)
        asked = (await session.execute(
            select(Attendance.student_id).where(Attendance.date == day, Attendance.group_name == group)
        )).scalars().all()
        students = (await session.execute(
            select(User).where(User.group_name == group)
        )).scalars().all()

        # 1) Первичный опрос за N минут до 1-й пары → все каналы через notify_user
        if _same_hm(ask_dt, n):
            for u in students:
                # Опрос только тем, кто явно включил notify_attendance (по умолчанию выкл.)
                if u.id in asked or await _muted_or_off(u) or not getattr(u, "notify_attendance", False):
                    continue
                if not await notif_once(session, day, "att_ask", str(u.id)):
                    continue
                try:
                    await _push_attendance_ask(u, day, lessons)
                except Exception:
                    pass

        # 2) Напоминания тем, кто ещё не ответил (только opt-in)
        for off in ATTENDANCE_REMIND_MINUTES:
            remind_dt = _hm_shift(first_start, -off)
            if not _same_hm(remind_dt, n):
                continue
            for u in students:
                if u.id in asked or await _muted_or_off(u) or not getattr(u, "notify_attendance", False):
                    continue
                if not await notif_once(session, day, "att_rem", f"{u.id}:{off}"):
                    continue
                try:
                    await notify_user(
                        u,
                        f"⏰ <b>Напоминание</b>\nДо первой пары {off} мин. Отметь, будешь ли сегодня:",
                        buttons=attendance_notify_buttons(day),
                    )
                except Exception:
                    pass

        # 3) Сводка старосте/админам за 5 мин до пары
        sum_dt = _hm_shift(first_start, -ATTENDANCE_SUMMARY_MINUTES)
        if _same_hm(sum_dt, n):
            if await notif_once(session, day, "att_sum", group):
                summary = await _summary_html(session, day, group)
                # scope_names: группа + тег ЕЁ потока (не литерал "all" чужих потоков)
                staff = (await session.execute(
                    select(User).where(
                        or_(
                            User.role.in_(("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta")),
                        ),
                        User.group_name.in_(scope_names(group)),
                    )
                )).scalars().all()
                notified_ids: set[int] = set()
                for u in staff:
                    if await _muted_or_off(u):
                        continue
                    try:
                        await notify_user(u, summary)
                    except Exception:
                        pass
                    notified_ids.add(u.id)
                    if u.tg_id:
                        notified_ids.add(u.tg_id)  # совместимость с ADMIN_IDS ниже
                for tg_id in ADMIN_IDS:
                    if not tg_id or tg_id in notified_ids:
                        continue
                    admin_u = (await session.execute(select(User).where(User.tg_id == tg_id))).scalar_one_or_none()
                    if admin_u and admin_u.id in notified_ids:
                        continue
                    if admin_u:
                        try:
                            await notify_user(admin_u, summary)
                        except Exception:
                            pass
                    else:
                        # В ADMIN_IDS нет строки users — notify_user доставляет в Telegram по tg_id.
                        # user.id пустой, поэтому identities не ищем и MAX не задеваем.
                        try:
                            await notify_user(
                                User(tg_id=tg_id, full_name="Админ", group_name="", role="admin"),
                                summary,
                            )
                        except Exception:
                            pass


async def _summary_html(session, day: str, group: str) -> str:
    students = (await session.execute(
        select(User).where(User.group_name == group).order_by(User.full_name)
    )).scalars().all()
    recs = (await session.execute(
        select(Attendance).where(Attendance.date == day, Attendance.group_name == group)
    )).scalars().all()
    by_sid = {r.student_id: r for r in recs}

    full, late, partial, sick, absent, no_ans = [], [], [], [], [], []
    for s in students:
        r = by_sid.get(s.id)
        name = su.short_name(s.full_name)
        if not r:
            no_ans.append(name)
        elif r.status == "full":
            full.append(name)
        elif r.status == "late":
            late.append(f"{name} ({', '.join(str(p) for p in loads_pairs(r.late_pairs)) or '—'})")
        elif r.status == "partial":
            partial.append(f"{name} ({', '.join(str(p) for p in loads_pairs(r.missing_pairs)) or '—'})")
        elif r.status == "sick":
            sick.append(name + (f" — {r.reason}" if r.reason and r.reason.casefold() != "заболел" else ""))
        elif r.status == "none":
            absent.append(name + (f" — {r.reason}" if r.reason else ""))

    auth_total = len(full) + len(late) + len(partial) + len(sick) + len(absent)
    lines = [
        f"📋 <b>Сводка посещаемости — {su.fmt_dmy(day)}, группа {su.esc(group)}</b>",
        f"Ответили: {auth_total} из {len(students)}\n",
        f"✅ Будут ({len(full)}): {su.esc(', '.join(full)) or '—'}",
        f"⏰ Опоздают ({len(late)}): {su.esc(', '.join(late)) or '—'}",
        f"⚖️ Частично ({len(partial)}): {su.esc(', '.join(partial)) or '—'}",
        f"🤒 Болеют ({len(sick)}): {su.esc(', '.join(sick)) or '—'}",
        f"❌ Не будут ({len(absent)}): {su.esc(', '.join(absent)) or '—'}",
        f"❓ Без ответа ({len(no_ans)}): {su.esc(', '.join(no_ans)) or '—'}",
    ]
    return "\n".join(lines)


async def _pair_reminders(n, day: str, group: str):
    async with AsyncSessionLocal() as session:
        lessons = lessons_dicts(await get_day_lessons(session, day, group))
        if not lessons:
            return
        users = (await session.execute(
            select(User).where(User.group_name == group, User.notify_next_pair == True)  # noqa: E712
        )).scalars().all()

        hm_now = n.strftime("%H:%M")
        for ls in lessons:
            if ls.get("status") == "canceled":
                continue
            target = _hm_shift(ls["start_time"], 0)
            start_dt = su.now().replace(hour=int(ls["start_time"][:2]), minute=int(ls["start_time"][3:5]))
            lead = int((start_dt - n).total_seconds() // 60)
            if lead < MIN_LEAD_MINUTES:
                continue
            for u in users:
                if await _muted_or_off(u):
                    continue
                target = _hm_shift(ls["start_time"], -u.notify_next_pair_min)
                if not _same_hm(target, n):
                    continue
                # тихая пара: не беспокоим, если сейчас идёт любая пара
                if u.quiet_mode and is_inside_any_lesson(lessons, n):
                    continue
                if not await notif_once(session, day, "pair", f"{ls['pair_number']}:{u.id}:{u.notify_next_pair_min}"):
                    continue
                text = pair_reminder_text(ls, u.notify_next_pair_min)
                try:
                    await notify_user(u, text)
                except Exception:
                    pass


async def _hw_tomorrow(n, tomorrow: str, group: str):
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,  # noqa: E712
                Homework.due_date == tomorrow,
                Homework.group_name.in_(scope_names(group)),
            )
        )).all()
        if not rows:
            return
        users = (await session.execute(
            select(User).where(User.group_name == group, User.notify_hw_tomorrow == True)  # noqa: E712
        )).scalars().all()

        for u in users:
            if await _muted_or_off(u):
                continue
            if not _user_time_hit(n, u.notify_hw_tomorrow_time):
                continue
            if not await notif_once(session, tomorrow, "hw_tmrw", str(u.id)):
                continue
            try:
                await notify_user(u, hw_tomorrow_text(rows, tomorrow))
            except Exception:
                pass


async def _tomorrow_schedule(n, tomorrow: str, group: str):
    async with AsyncSessionLocal() as session:
        users = (await session.execute(
            select(User).where(User.group_name == group, User.notify_tomorrow == True)  # noqa: E712
        )).scalars().all()
        if not users:
            return
        # готовим расписание один раз на группу
        lessons = lessons_dicts(await get_day_lessons(session, tomorrow, group))

        hw_rows = (await session.execute(
            select(Homework, Subject)
            .join(Subject, Homework.subject_id == Subject.id)
            .where(
                Homework.archived == False,  # noqa: E712
                Homework.due_date == tomorrow,
                Homework.group_name.in_(scope_names(group)),
            )
        )).all()

        for u in users:
            if await _muted_or_off(u):
                continue
            if not _user_time_hit(n, u.notify_tomorrow_time):
                continue
            if not await notif_once(session, tomorrow, "tmrw", str(u.id)):
                continue
            try:
                await notify_user(u, tomorrow_schedule_text(group, tomorrow, lessons, hw_rows))
            except Exception:
                pass


async def _push_attendance_ask(u: User, day: str, lessons: list[dict], note: str = "") -> None:
    wd = su.WEEKDAYS_FULL[su.parse_iso(day).weekday()]
    text = (
        f"👋 <b>{su.esc(wd)}, {su.fmt_dmy(day)}</b> — {len(lessons)} пар(ы). "
        f"Первая — в {lessons[0]['start_time']}.\n"
        + (note + "\n" if note else "")
        + "Будешь ли ты на парах? Ответ видят староста и админы.\n"
        + "<i>Ответ можно изменить до конца последней пары.</i>"
    )
    await notify_user(u, text, buttons=attendance_notify_buttons(day))


# --- Тексты уведомлений (общие для тика и бета-панели «прислать мне тест») ---------------------------------

def pair_reminder_text(ls: dict, minutes: int) -> str:
    return (
        f"⏰ <b>Через {su.hm_ru(minutes)} — пара</b>\n"
        f"{ls['pair_number']} пара • {ls['start_time']}–{ls['end_time']}"
        + (f", ауд. {ls['room']}" if ls.get("room") else "") + "\n"
        f"{ls['subject_name']}" + (f" ({ls['lesson_type']})" if ls.get("lesson_type") else "")
    )


def hw_tomorrow_text(rows, tomorrow: str) -> str:
    """rows — список (Homework, Subject) с дедлайном на завтра."""
    lines = ["📚 <b>ДЗ к завтрашнему дню:</b>"]
    for hw, subj in rows:
        lines.append(f"• {subj.emoji} {su.esc(subj.name)} — «{su.esc(hw.title)}» (до {su.fmt_dmy(tomorrow)})")
    return "\n".join(lines)


def tomorrow_schedule_text(group: str, tomorrow: str, lessons: list[dict], hw_rows) -> str:
    wd = su.WEEKDAYS_FULL[su.parse_iso(tomorrow).weekday()]
    head = f"📅 <b>Расписание на завтра — {wd}, {su.fmt_dmy(tomorrow)}</b>\n🏛 {group}"
    body = "\n\n".join(lesson_block_html(ls) for ls in lessons) if lessons else "📭 На завтра расписания нет."
    if hw_rows:
        body += "\n\n📚 <b>ДЗ к завтрашнему дню:</b>\n" + "\n".join(
            f"• {subj.emoji} {su.esc(subj.name)} — «{su.esc(hw.title)}»" for hw, subj in hw_rows
        )
    return f"{head}\n\n{body}"


def _norm_hm(hhmm: str | None) -> str:
    """Нормализует '18:00' / '18:00:00' / '8:00' → 'HH:MM'."""
    raw = (hhmm or "19:00").strip().replace(".", ":")
    parts = raw.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return "19:00"
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return "19:00"
    return f"{h:02d}:{m:02d}"


def _user_time_hit(n, hhmm: str) -> bool:
    return _same_hm(_norm_hm(hhmm), n)


def _hm_shift(hhmm: str, minutes: int) -> str:
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    total = (h * 60 + m + minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


async def archive_due_homework():
    """Автоархив: активные ДЗ со сроком = сегодня уходят в архив (отдельная cron-джоба)."""
    from app.core.config import HW_ARCHIVE_TIME
    n = su.now()
    if not _same_hm(HW_ARCHIVE_TIME, n):
        return 0
    day = su.today_iso(n)
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Homework).where(Homework.archived == False, Homework.due_date == day)  # noqa: E712
        )).scalars().all()
        for hw in rows:
            hw.archived = True
            hw.archived_at = n.strftime("%d.%m.%y %H:%M")
        await session.commit()
        return len(rows)
