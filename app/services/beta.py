"""Бета-панель (BETA_TEST=on): сдвиг часов, «прислать тест мне», демо-данные. Общая логика для API и бота.

Всё, что создаётся панелью, помечено маркером `[BETA]` — `purge_demo` удаляет только помеченное.
Тестовые уведомления уходят ТОЛЬКО вызвавшему (кроме `run_tick`: он честно запускает минутный тик для всех
в тестовом боте, чьё время совпало со сдвинутыми часами)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import beta as beta_core
from app.core.config import (
    BETA_TEST,
    BOT_TOKEN_VALID,
    IS_POSTGRES,
    PAIR_SLOTS,
    ATTENDANCE_ASK_MINUTES,
    WEEKDAYS_RU,
    APP_VERSION,
    APP_BUILD,
    app_version_label,
)
from app.core.features import features_for
from app.core.groups import scope_names, group_exists
from app.models.models import (
    User, Subject, Lesson, Grade, Homework, HomeworkDone, HomeworkViewed, Announcement, ScheduleItem,
    DayNotice, Attendance, NotificationLog, SystemSetting,
)
from app.services import schedule_utils as su

MARK = "[BETA]"
CLOCK_KEY = "beta_clock_offset"
MAX_OFFSET = timedelta(days=400)

ACTIONS = {
    "poll_me": "Опрос посещаемости — мне",
    "push_pair_me": "Напоминание о паре — мне",
    "push_tomorrow_me": "Расписание на завтра — мне",
    "push_hw_me": "ДЗ на завтра — мне",
    "reset_my_attendance": "Сбросить мой ответ в опросе",
    "reset_my_hw_done": "Сбросить мои отметки «ДЗ выполнено»",
    "reset_dedup": "Сбросить дедуп уведомлений (вчера/сегодня/завтра)",
    "run_tick": "Запустить минутный тик сейчас (для всех!)",
}


class BetaError(Exception):
    """Ошибка бета-действия (текст можно показывать тестировщику)."""


def _ensure_on() -> None:
    if not BETA_TEST:
        raise BetaError("BETA_TEST выключен")


# ───────────────────────────── часы ─────────────────────────────

async def load_clock(db: AsyncSession) -> None:
    """При старте: вернуть сохранённый сдвиг часов (переживает рестарт)."""
    row = await db.get(SystemSetting, CLOCK_KEY)
    try:
        beta_core.set_clock_offset_seconds(int(row.value) if row and row.value else 0)
    except ValueError:
        beta_core.set_clock_offset_seconds(0)


async def _save_clock(db: AsyncSession, seconds: int) -> None:
    beta_core.set_clock_offset_seconds(seconds)
    row = await db.get(SystemSetting, CLOCK_KEY)
    if row:
        row.value = str(seconds)
    else:
        db.add(SystemSetting(key=CLOCK_KEY, value=str(seconds)))
    await db.commit()


def clock_info() -> dict:
    n = su.now()
    off = beta_core.clock_offset_seconds()
    return {
        "now": n.strftime("%Y-%m-%d %H:%M"),
        "now_iso": n.strftime("%Y-%m-%dT%H:%M"),
        "weekday": su.WEEKDAYS_FULL[n.weekday()],
        "offset_minutes": off // 60,
        "shifted": off != 0,
    }


async def set_clock(db: AsyncSession, *, shift_minutes: int | None = None, set_time: str | None = None,
                    reset: bool = False) -> dict:
    """Один из вариантов: reset | shift_minutes (относительно ТЕКУЩЕГО сдвинутого времени) | set_time=YYYY-MM-DDTHH:MM."""
    _ensure_on()
    off = beta_core.clock_offset_seconds()
    if reset:
        off = 0
    elif set_time:
        try:
            target = datetime.strptime(set_time.strip().replace(" ", "T")[:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            raise BetaError("Время в формате ГГГГ-ММ-ДДTЧЧ:ММ")
        real = su.now().replace(tzinfo=None) - timedelta(seconds=off)
        off = int((target - real).total_seconds())
    elif shift_minutes is not None:
        off += int(shift_minutes) * 60
    else:
        raise BetaError("Нужно reset, shift_minutes или set_time")
    if abs(timedelta(seconds=off)) > MAX_OFFSET:
        raise BetaError("Слишком большой сдвиг (максимум ±400 дней)")
    await _save_clock(db, off)
    return clock_info()


async def clock_to_today_at(db: AsyncSession, hhmm: str) -> dict:
    """Поставить часы на СЕГОДНЯШНЮЮ дату (по реальному календарю) и время HH:MM."""
    _ensure_on()
    if len(hhmm) != 4 or not hhmm.isdigit() or int(hhmm[:2]) > 23 or int(hhmm[2:]) > 59:
        raise BetaError("Время HHMM")
    real = su.now() - timedelta(seconds=beta_core.clock_offset_seconds())
    return await set_clock(db, set_time=f"{real.strftime('%Y-%m-%d')}T{hhmm[:2]}:{hhmm[2:]}")


async def clock_to_poll(db: AsyncSession, group: str) -> dict:
    """Часы на момент рассылки опроса: «за ATTENDANCE_ASK_MINUTES до 1-й пары» (сегодня по сдвинутому календарю)."""
    _ensure_on()
    day = su.today_iso()
    lessons = su.lessons_dicts(await su.get_day_lessons(db, day, group))
    if lessons:
        start = lessons[0]["start_time"]
        h, m = int(start[:2]), int(start[3:5])
        total = max(0, h * 60 + m - ATTENDANCE_ASK_MINUTES)
        hhmm = f"{total // 60:02d}:{total % 60:02d}"
    else:
        hhmm = "07:30"
    return await set_clock(db, set_time=f"{day}T{hhmm}")


# ───────────────────────────── состояние ─────────────────────────────

async def _count(db: AsyncSession, model, cond) -> int:
    return (await db.execute(select(func.count()).select_from(model).where(cond))).scalar_one()


async def demo_counts(db: AsyncSession) -> dict:
    like = f"{MARK}%"
    return {
        "homework": await _count(db, Homework, Homework.title.like(like)),
        "announcements": await _count(db, Announcement, Announcement.title.like(like)),
        "lessons": await _count(db, Lesson, Lesson.topic.like(like)),
        "schedule": await _count(db, ScheduleItem, ScheduleItem.subject_name.like(like)),
        "notices": await _count(db, DayNotice, DayNotice.text.like(like)),
    }


async def state(db: AsyncSession, user: User, group: str | None = None) -> dict:
    _ensure_on()
    group = group if group_exists(group) else user.group_name
    day = su.today_iso()
    lessons = su.lessons_dicts(await su.get_day_lessons(db, day, group)) if group_exists(group) else []
    att = (await db.execute(
        select(Attendance).where(Attendance.student_id == user.id, Attendance.date == day)
    )).scalar_one_or_none()
    return {
        "enabled": True,
        "version": APP_VERSION,
        "build": APP_BUILD,
        "version_label": app_version_label(),
        "clock": clock_info(),
        "study_week": await su.get_current_academic_week(db),
        "database": "PostgreSQL" if IS_POSTGRES else "SQLite",
        "bot_running": BOT_TOKEN_VALID,
        "user": {"id": user.id, "tg_id": user.tg_id, "role": user.role, "group": user.group_name},
        "group": group,
        "features": await features_for(db, group) if group_exists(group) else {},
        "today_lessons": [
            {"pair": l["pair_number"], "subject": l["subject_name"], "start": l["start_time"], "end": l["end_time"]}
            for l in lessons
        ],
        "my_attendance": att.status if att else None,
        "demo": await demo_counts(db),
        "actions": ACTIONS,
    }


# ───────────────────────────── действия ─────────────────────────────

async def _send(user: User, text: str, *, buttons=None) -> None:
    from app.services.notify import notify_user

    if not getattr(user, "tg_id", None) and not getattr(user, "id", None):
        raise BetaError("Нет привязанного канала для уведомления")
    if not BOT_TOKEN_VALID:
        # MAX-only инстанс всё ещё может слать через notify_user
        pass
    try:
        delivered = await notify_user(user, text, buttons=buttons)
    except Exception as e:
        raise BetaError(f"Не удалось отправить: {type(e).__name__}") from e
    if not delivered:
        raise BetaError("Ни один канал не принял сообщение (проверьте привязку Telegram/MAX)")


async def _homework_for_tomorrow(db: AsyncSession, group: str):
    tomorrow = su.iso(su.now().date() + timedelta(days=1))
    rows = (await db.execute(
        select(Homework, Subject).join(Subject, Homework.subject_id == Subject.id).where(
            Homework.archived == False,  # noqa: E712
            Homework.due_date == tomorrow,
            Homework.group_name.in_(scope_names(group)),
        )
    )).all()
    return tomorrow, rows


async def run_action(db: AsyncSession, user: User, action: str) -> str:
    """Выполняет действие и возвращает короткий текст для тестировщика. Ошибки — BetaError."""
    _ensure_on()
    group = user.group_name
    if action not in ACTIONS:
        raise BetaError("Неизвестное действие")

    if action == "poll_me":
        from app.bot.handlers.attendance import ask_attendance
        from app.bot.loader import bot
        from app.services.tg_files import FakeTarget
        if not user.tg_id or not BOT_TOKEN_VALID:
            raise BetaError("Нужен привязанный Telegram и работающий бот")
        try:
            sent = await ask_attendance(FakeTarget(bot, user.tg_id), user, su.today_iso(), note="🧪 <i>Тест из BETA-панели.</i>")
        except Exception as e:
            raise BetaError(f"Telegram не принял сообщение: {type(e).__name__}")
        if not sent:
            raise BetaError("Опрос не отправлен: сегодня (по сдвинутым часам) нет пар или опрос выключен для группы. "
                            "Создайте демо-расписание на сегодня.")
        return "Опрос отправлен вам в Telegram"

    if action == "push_pair_me":
        from app.services.jobs import pair_reminder_text
        lessons = su.lessons_dicts(await su.get_day_lessons(db, su.today_iso(), group))
        if not lessons:
            raise BetaError("Сегодня пар нет — создайте демо-расписание")
        hm = su.now().strftime("%H:%M")
        ls = next((l for l in lessons if l["start_time"] > hm), lessons[0])
        await _send(user, "🧪 " + pair_reminder_text(ls, user.notify_next_pair_min))
        return f"Отправлено: {ls['pair_number']} пара ({ls['subject_name']})"

    if action == "push_tomorrow_me":
        from app.services.jobs import tomorrow_schedule_text
        tomorrow, hw_rows = await _homework_for_tomorrow(db, group)
        lessons = su.lessons_dicts(await su.get_day_lessons(db, tomorrow, group))
        await _send(user, "🧪 " + tomorrow_schedule_text(group, tomorrow, lessons, hw_rows))
        return "Расписание на завтра отправлено вам"

    if action == "push_hw_me":
        from app.services.jobs import hw_tomorrow_text
        tomorrow, rows = await _homework_for_tomorrow(db, group)
        if not rows:
            raise BetaError("Нет ДЗ со сроком «завтра» — создайте демо-данные")
        await _send(user, "🧪 " + hw_tomorrow_text(rows, tomorrow))
        return f"Отправлено ДЗ: {len(rows)}"

    if action == "reset_my_attendance":
        res = await db.execute(delete(Attendance).where(Attendance.student_id == user.id, Attendance.date == su.today_iso()))
        await db.commit()
        return "Ответ в опросе сброшен" if res.rowcount else "Ответа за сегодня не было"

    if action == "reset_my_hw_done":
        res = await db.execute(delete(HomeworkDone).where(HomeworkDone.student_id == user.id))
        await db.commit()
        return f"Сброшено отметок: {res.rowcount}"

    if action == "reset_dedup":
        n = su.now().date()
        days = [su.iso(n + timedelta(days=d)) for d in (-1, 0, 1)]
        res = await db.execute(delete(NotificationLog).where(NotificationLog.day.in_(days)))
        await db.commit()
        return f"Дедуп сброшен ({res.rowcount}): уведомления за {', '.join(days)} можно слать снова"

    if action == "run_tick":
        from app.services.jobs import tick
        await tick()
        return f"Тик выполнен (время {su.now().strftime('%Y-%m-%d %H:%M')})"

    raise BetaError("Неизвестное действие")  # pragma: no cover


# ───────────────────────────── демо-данные ─────────────────────────────

async def purge_demo(db: AsyncSession) -> dict:
    """Удаляет всё с маркером [BETA] (ДЗ с отметками, новости, пары журнала с оценками, точечное расписание, метки дня)."""
    _ensure_on()
    like = f"{MARK}%"
    hw_ids = list((await db.execute(select(Homework.id).where(Homework.title.like(like)))).scalars().all())
    if hw_ids:
        await db.execute(delete(HomeworkDone).where(HomeworkDone.homework_id.in_(hw_ids)))
        await db.execute(delete(HomeworkViewed).where(HomeworkViewed.homework_id.in_(hw_ids)))
    out = {"homework": (await db.execute(delete(Homework).where(Homework.title.like(like)))).rowcount}
    out["announcements"] = (await db.execute(delete(Announcement).where(Announcement.title.like(like)))).rowcount
    out["schedule"] = (await db.execute(delete(ScheduleItem).where(ScheduleItem.subject_name.like(like)))).rowcount
    out["notices"] = (await db.execute(delete(DayNotice).where(DayNotice.text.like(like)))).rowcount
    lesson_ids = list((await db.execute(select(Lesson.id).where(Lesson.topic.like(like)))).scalars().all())
    if lesson_ids:  # оценки удаляем явно (SQLite не исполняет ON DELETE CASCADE)
        await db.execute(delete(Grade).where(Grade.lesson_id.in_(lesson_ids)))
    out["lessons"] = (await db.execute(delete(Lesson).where(Lesson.topic.like(like)))).rowcount
    await db.commit()
    return out


async def seed_demo(db: AsyncSession, user: User, group: str | None = None) -> dict:
    """Создаёт демо-набор для ОДНОЙ группы: расписание на сегодня и завтра (точечное), 3 ДЗ, 2 новости, пары
    журнала с оценками тестировщику и метку дня. Повторный вызов сначала чистит прежнее демо."""
    _ensure_on()
    target = group if group_exists(group) else user.group_name
    if not group_exists(target):
        raise BetaError("Не определена группа для демо-данных")
    await purge_demo(db)

    subjects = list((await db.execute(
        select(Subject).where(Subject.group_name.in_(scope_names(target))).order_by(Subject.id).limit(3)
    )).scalars().all())
    if not subjects:
        subj = Subject(name=f"{MARK} Тестовая дисциплина", group_name=target, emoji="🧪", teacher="Тестов Т.Т.")
        db.add(subj)
        await db.flush()
        subjects = [subj]

    n = su.now()
    today, tomorrow = su.today_iso(n), su.iso(n.date() + timedelta(days=1))
    stamp = n.strftime("%d.%m.%Y %H:%M")

    # Расписание: точечные записи перекрывают шаблон недели на этих датах
    for day_iso in (today, tomorrow):
        d = su.parse_iso(day_iso)
        for i, pair in enumerate((1, 2, 3)):
            subj = subjects[i % len(subjects)]
            start, end = PAIR_SLOTS[pair]
            db.add(ScheduleItem(
                group_name=target, week_num=su.study_week(datetime(d.year, d.month, d.day, 12)),
                day=WEEKDAYS_RU[d.weekday()], date_iso=day_iso, pair_number=pair, start_time=start, end_time=end,
                lesson_type="пр.", subject_name=f"{MARK} {subj.name}", teacher=subj.teacher or "", room=("404", "405", "406")[(pair - 1) % 3],
            ))

    s0 = subjects[0]
    db.add_all([
        Homework(subject_id=s0.id, group_name=target, title=f"{MARK} ДЗ на завтра, к 1 паре", task_text="Тест: срок «завтра».",
                 solution_text="Тест: решение для VIP.", due_date=tomorrow, due_pair=1, published_at=stamp, created_by=user.tg_id),
        Homework(subject_id=subjects[-1].id, group_name=target, title=f"{MARK} ДЗ через 3 дня",
                 task_text="Тест: срок через три дня.", due_date=su.iso(n.date() + timedelta(days=3)), published_at=stamp,
                 created_by=user.tg_id),
        Homework(subject_id=s0.id, group_name=target, title=f"{MARK} ДЗ без срока", task_text="Тест: без срока.",
                 published_at=stamp, created_by=user.tg_id),
        Announcement(group_name=target, title=f"{MARK} Тестовая новость", text="Проверка ленты новостей и уведомлений."),
        Announcement(group_name=target, title=f"{MARK} Вторая новость", text="Ещё одна для архива новостей."),
        DayNotice(date_iso=today, group_name=target, text=f"{MARK} Тестовая метка дня"),
    ])

    # Журнал: две пары с оценками самого тестировщика (для «Оценок» и стипендии)
    for offset, topic, value in ((1, "Тест: вчерашняя пара", "5"), (0, "Тест: сегодняшняя пара", "4/5")):
        day = su.iso(n.date() - timedelta(days=offset))
        lesson = Lesson(subject_id=s0.id, group_name=target, date_str=day, pair_no=1, lesson_type="Практика",
                        topic=f"{MARK} {topic}")
        db.add(lesson)
        await db.flush()
        db.add(Grade(student_id=user.id, lesson_id=lesson.id, value=value, comment=MARK, is_notified=True))
    await db.commit()
    return {"group": target, "demo": await demo_counts(db)}
