"""Все inline-клавиатуры бота. Коллбек-схема:
home | sch, sch:d:{iso}, sch:cal, sch:cal:{YM}
hw, hw:{subject_id}, hw:v:{id}, hw:done:{id}, hw:files:{id}, hw:dl
tb, tb:{subject_id}, tb:v:{id}, tb:send:{id}
cab, cab:np:tgl|menu|{min}, cab:tm:tgl|menu|{HH:MM}|c, cab:hw:tgl|menu|{HH:MM}|c, cab:att:tgl, cab:q:tgl, cab:mode
att:{full|late|partial|none}:{iso}; late/partial -> att:t:{pair} / att:ok:{iso}; none -> att:r:{iso}:{i|o|x}; att:reset:{iso}
adm:* — админ-панель (см. admin/); adm:pull_mb|push_mb (+ :yes) — MIGRATEBASE⇄локально (только OWNER)
adm:nopairs, adm:nopg:{group} — рассылка «завтра нет пар»
beta, beta:clk:*, beta:act:*, beta:seed, beta:purge — бета-панель (только при BETA_TEST=on, handlers/beta.py)
mail, mail:new, mail:in, mail:t:{id}, mail:r:{id}, mail:ch:{ch}, mail:g:{idx}, mail:to:{id}, mail:sub:{id}, mail:send, mail:cancel
"""
from datetime import date

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from app.core.beta import is_tester_tg as is_beta_tester_tg
from app.core.config import WEBAPP_URL
from app.core.groups import all_group_names, all_streams, groups_of_stream

HELP_URL_BUTTON = InlineKeyboardButton(text="❓ Помощь", url="https://t.me/petr_radostnov")


def _grid(items: list[InlineKeyboardButton], cols: int = 2) -> list[list[InlineKeyboardButton]]:
    return [items[i:i + cols] for i in range(0, len(items), cols)]


def _webapp_url(tg_id: int | None) -> str:
    base = (WEBAPP_URL or "").rstrip("/")
    return f"{base}/" + (f"?tg_id={tg_id}" if tg_id else "")


def webapp_https() -> bool:
    """Telegram WebAppInfo принимает только https://."""
    return (WEBAPP_URL or "").strip().lower().startswith("https://")


def diary_open_button(tg_id: int | None = None, *, text: str = "📱 Открыть кабинет (Mini App)") -> InlineKeyboardButton | None:
    """Кнопка Mini App, если WEBAPP_URL на HTTPS; иначе None (локальный http ломает /start)."""
    url = _webapp_url(tg_id)
    if not webapp_https():
        return None
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url))


def _role_flags(role: str | None, tg_id: int | None) -> dict[str, bool]:
    """Флаги кабинета по primary-роли (с алиасами admin≡uch_otdel)."""
    from app.core.config import ADMIN_IDS

    r = (role or "student").strip().lower()
    is_founder_tg = bool(tg_id and tg_id in ADMIN_IDS)
    is_teacher = r in ("teacher", "curator")
    is_staff_panel = r in ("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta") or is_founder_tg
    is_campus = (
        is_teacher
        or r in ("admin", "uch_otdel", "director", "founder", "starosta", "zam_starosta")
        or is_founder_tg
    )
    is_student_diary = (
        r in ("student", "vip", "starosta", "zam_starosta", "admin", "uch_otdel", "director", "founder")
        and not is_teacher
    )
    return {
        "teacher_cabinet": is_teacher,
        "staff_panel": is_staff_panel,
        "campus": is_campus,
        "student_diary": is_student_diary or (not is_teacher and not is_staff_panel),
        "is_adminish": r in ("admin", "uch_otdel", "director", "founder") or is_founder_tg,
    }


def main_menu_kb(
    is_admin: bool | None = None,
    tg_id: int | None = None,
    group_label: str | None = None,
    show_beta: bool | None = None,
    *,
    role: str | None = None,
    user=None,
) -> InlineKeyboardMarkup:
    """Главное меню бота — набор кнопок зависит от роли.

    Совместимость: старые вызовы main_menu_kb(is_admin, tg_id, ...) работают.
    Предпочтительно передавать user= или role=.
    """
    if user is not None:
        role = getattr(user, "role", role)
        tg_id = getattr(user, "tg_id", None) or tg_id
    flags = _role_flags(role, tg_id)
    if is_admin is True:
        flags["staff_panel"] = True
        flags["is_adminish"] = True
        flags["campus"] = True

    rows: list[list[InlineKeyboardButton]] = []
    open_btn = diary_open_button(tg_id)
    if open_btn:
        rows.append([open_btn])

    if flags["teacher_cabinet"]:
        rows.append([
            InlineKeyboardButton(text="📅 Расписание", callback_data="sch"),
            InlineKeyboardButton(text="🚪 Кампус", callback_data="camp"),
        ])
        rows.append([
            InlineKeyboardButton(text="📣 Рассылка", callback_data="tch:bc"),
            InlineKeyboardButton(text="✉️ Почта", callback_data="mail"),
        ])
        rows.append([
            InlineKeyboardButton(text="📖 Материалы", callback_data="tb"),
            InlineKeyboardButton(text="👤 Кабинет", callback_data="cab"),
        ])
    elif flags["student_diary"]:
        rows.append([
            InlineKeyboardButton(text="📅 Расписание", callback_data="sch"),
            InlineKeyboardButton(text="📚 Домашка", callback_data="hw"),
        ])
        rows.append([
            InlineKeyboardButton(text="✋ Отметиться", callback_data="att:ask"),
            InlineKeyboardButton(text="📊 Мои оценки", callback_data="grades"),
        ])
        rows.append([
            InlineKeyboardButton(text="✉️ Почта", callback_data="mail"),
            InlineKeyboardButton(text="📖 Материалы", callback_data="tb"),
        ])
        rows.append([
            InlineKeyboardButton(text="👤 Кабинет", callback_data="cab"),
        ])
        if flags["campus"]:
            rows.append([InlineKeyboardButton(text="🚪 Кампус", callback_data="camp")])
    else:
        # запасной вариант
        rows.append([
            InlineKeyboardButton(text="📅 Расписание", callback_data="sch"),
            InlineKeyboardButton(text="🚪 Кампус", callback_data="camp"),
        ])

    if flags["staff_panel"]:
        rows.append([
            InlineKeyboardButton(text="🛠 Панель управления", callback_data="adm"),
            InlineKeyboardButton(text="🔑 Коды", callback_data="adm:codes"),
        ])

    beta_role = "admin" if flags["is_adminish"] else role
    if show_beta if show_beta is not None else is_beta_tester_tg(tg_id, beta_role):
        rows.append([InlineKeyboardButton(text="🧪 Beta-панель", callback_data="beta")])
    rows.append([HELP_URL_BUTTON])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def campus_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚪 Свободная аудитория", callback_data="free:start")],
        [InlineKeyboardButton(text="🔎 Поиск по аудитории", callback_data="camp:room")],
        [InlineKeyboardButton(text="👩‍🏫 Пары преподавателя", callback_data="camp:teacher")],
        [InlineKeyboardButton(text="📅 Расписание группы", callback_data="camp:grp")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


# --- Расписание -------------------------------------------------------------

def sch_menu_kb(today_iso: str, tomorrow_iso: str, *, teacher: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="📅 Сегодня", callback_data=f"sch:d:{today_iso}"),
            InlineKeyboardButton(text="📅 Завтра", callback_data=f"sch:d:{tomorrow_iso}"),
        ],
        [InlineKeyboardButton(text="🗓 Выбрать день", callback_data="sch:cal")],
    ]
    if teacher:
        rows.append([InlineKeyboardButton(text="📆 Неделя", callback_data="sch:week")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def teacher_week_nav_kb(week: int) -> InlineKeyboardMarkup:
    prev_w = max(1, week - 1)
    next_w = week + 1
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="◀ Пред. неделя", callback_data=f"sch:w:{prev_w}"),
            InlineKeyboardButton(text="След. неделя ▶", callback_data=f"sch:w:{next_w}"),
        ],
        [InlineKeyboardButton(text="◀ К расписанию", callback_data="sch")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def campus_teacher_week_kb(week: int) -> InlineKeyboardMarkup:
    prev_w = max(1, week - 1)
    next_w = week + 1
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="◀ Пред. неделя", callback_data=f"camp:tw:{prev_w}"),
            InlineKeyboardButton(text="След. неделя ▶", callback_data=f"camp:tw:{next_w}"),
        ],
        [InlineKeyboardButton(text="◀ Кампус", callback_data="camp")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def campus_group_pick_kb(groups: list[str]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=name, callback_data=f"camp:gi:{idx}")]
        for idx, name in enumerate(groups[:40])
    ]
    rows.append([InlineKeyboardButton(text="◀ Кампус", callback_data="camp")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def campus_group_week_kb(idx: int, week: int) -> InlineKeyboardMarkup:
    prev_w = max(1, week - 1)
    next_w = week + 1
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="◀ Пред. неделя", callback_data=f"camp:gw:{idx}:{prev_w}"),
            InlineKeyboardButton(text="След. неделя ▶", callback_data=f"camp:gw:{idx}:{next_w}"),
        ],
        [InlineKeyboardButton(text="◀ Группы", callback_data="camp:grp")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def day_nav_kb(day_iso: str, prev_iso: str, next_iso: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="◀ Пред. день", callback_data=f"sch:d:{prev_iso}"),
            InlineKeyboardButton(text="След. день ▶", callback_data=f"sch:d:{next_iso}"),
        ],
        [InlineKeyboardButton(text="🗓 Календарь", callback_data="sch:cal")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def month_kb(year: int, month: int, prefix: str, today_iso: str, footer: str = "home") -> InlineKeyboardMarkup:
    """Универсальный календарь месяца: студенческий sch: и админский adm:sch:cal:."""
    import calendar
    weekdays = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    rows: list[list[InlineKeyboardButton]] = [[InlineKeyboardButton(text=w, callback_data="noop") for w in weekdays]]
    cal = calendar.Calendar(firstweekday=0).monthdayscalendar(year, month)
    for week in cal:
        row = []
        for d in week:
            if d == 0:
                row.append(InlineKeyboardButton(text=" ", callback_data="noop"))
                continue
            day_iso = f"{year:04d}-{month:02d}-{d:02d}"
            label = f"·{d}·" if day_iso == today_iso else str(d)
            row.append(InlineKeyboardButton(text=label, callback_data=f"{prefix}d:{day_iso}"))
        rows.append(row)
    # навигация по месяцам
    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    rows.append([
        InlineKeyboardButton(text="◀", callback_data=f"{prefix}cal:{prev_y}-{prev_m:02d}"),
        InlineKeyboardButton(text=f"{month:02d}.{year}", callback_data="noop"),
        InlineKeyboardButton(text="▶", callback_data=f"{prefix}cal:{next_y}-{next_m:02d}"),
    ])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data=footer)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- ДЗ ----------------------------------------------------------------------

def hw_menu_kb(subjects: list[tuple[int, str, bool]]) -> InlineKeyboardMarkup:
    """subjects: (subject_id, 'emoji name', has_unviewed)"""
    rows = []
    for sid, label, fresh in subjects:
        rows.append([InlineKeyboardButton(text=("✳️ " if fresh else "") + label, callback_data=f"hw:{sid}")])
    rows.append([InlineKeyboardButton(text="📥 Выполненные", callback_data="hw:dl")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def hw_list_kb(subject_id: int, items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"hw:v:{hid}")] for hid, label in items]
    rows.append([InlineKeyboardButton(text="◀ К предметам", callback_data="hw")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def hw_detail_kb(hw_id: int, subject_id: int, is_done: bool, *, has_files: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="↩️ Не выполнено" if is_done else "✅ Выполнено", callback_data=f"hw:done:{hw_id}")],
    ]
    if has_files:
        rows.append([InlineKeyboardButton(text="📎 Прислать вложения", callback_data=f"hw:files:{hw_id}")])
    rows.append([InlineKeyboardButton(text="◀ К дисциплине", callback_data=f"hw:{subject_id}")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Материалы ----------------------------------------------------------------

def tb_menu_kb(subjects: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"tb:{sid}")] for sid, label in subjects]
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def tb_list_kb(subject_id: int, items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"tb:v:{mid}")] for mid, label in items]
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def tb_detail_kb(subject_id: int, can_send_files: bool, mat_id: int = 0) -> InlineKeyboardMarkup:
    rows = []
    if can_send_files:
        rows.append([InlineKeyboardButton(text="📤 Получить файлы в чат", callback_data=f"tb:send:{mat_id}")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Кабинет -------------------------------------------------------------------

NOTIFY_MINUTES = [5, 10, 15, 30, 45, 60, 90]
NOTIFY_TIMES = ["17:00", "18:00", "19:00", "20:00", "21:00", "22:00"]
HW_TIMES = ["16:00", "17:00", "18:00", "19:00", "20:00", "21:00"]


def cabinet_kb(u) -> InlineKeyboardMarkup:
    np = "🔔 Пары: вкл" if u.notify_next_pair else "🔔 Пары: выкл"
    tm = "📅 Завтра: вкл" if u.notify_tomorrow else "📅 Завтра: выкл"
    hw = "📚 ДЗ на завтра: вкл" if u.notify_hw_tomorrow else "📚 ДЗ на завтра: выкл"
    att = "✋ Опрос: вкл" if getattr(u, "notify_attendance", False) else "✋ Опрос: выкл"
    q = "🌙 Тихая пара: вкл" if u.quiet_mode else "🌙 Тихая пара: выкл"
    mode_label = {"instant": "⚡ Мгновенно", "batch_3h": "📦 Сводка 3ч", "off": "🔕 Выключены"}.get(u.notification_mode, u.notification_mode)
    teacher = (getattr(u, "role", None) or "").strip().lower() in ("teacher", "curator")
    rows = [
        [
            InlineKeyboardButton(text=np, callback_data="cab:np:tgl"),
            InlineKeyboardButton(text=f"⏱ {u.notify_next_pair_min} мин", callback_data="cab:np:menu"),
        ],
        [
            InlineKeyboardButton(text=tm, callback_data="cab:tm:tgl"),
            InlineKeyboardButton(text=f"⏰ {u.notify_tomorrow_time}", callback_data="cab:tm:menu"),
        ],
    ]
    if not teacher:
        rows.append([
            InlineKeyboardButton(text=hw, callback_data="cab:hw:tgl"),
            InlineKeyboardButton(text=f"⏰ {u.notify_hw_tomorrow_time}", callback_data="cab:hw:menu"),
        ])
        rows.append([InlineKeyboardButton(text=att, callback_data="cab:att:tgl")])
    rows.append([
        InlineKeyboardButton(text=q, callback_data="cab:q:tgl"),
        InlineKeyboardButton(text=f"📨 {mode_label}", callback_data="cab:mode"),
    ])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def minutes_kb() -> InlineKeyboardMarkup:
    btns = [InlineKeyboardButton(text=f"{m} мин", callback_data=f"cab:np:{m}") for m in NOTIFY_MINUTES]
    return InlineKeyboardMarkup(inline_keyboard=_grid(btns, 4) + [[InlineKeyboardButton(text="◀ Назад", callback_data="cab")]])


def times_kb(prefix: str, times: list[str]) -> InlineKeyboardMarkup:
    btns = [InlineKeyboardButton(text=t, callback_data=f"{prefix}{t}") for t in times]
    custom = [InlineKeyboardButton(text="✍️ Другое время", callback_data=f"{prefix}c")]
    return InlineKeyboardMarkup(inline_keyboard=_grid(btns, 3) + [custom, [InlineKeyboardButton(text="◀ Назад", callback_data="cab")]])


# --- Посещаемость ----------------------------------------------------------------

def attendance_kb(day_iso: str) -> InlineKeyboardMarkup:
    d = day_iso.replace("-", "")
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Буду на всех", callback_data=f"att:full:{d}")],
        [
            InlineKeyboardButton(text="⏰ Опоздаю", callback_data=f"att:late:{d}"),
            InlineKeyboardButton(text="⚖️ Буду частично", callback_data=f"att:partial:{d}"),
        ],
        [InlineKeyboardButton(text="❌ Меня не будет", callback_data=f"att:none:{d}")],
        [InlineKeyboardButton(text="🗑 Сбросить ответ", callback_data=f"att:reset:{d}")],
    ])


def attendance_pick_kb(day_iso: str, lessons: list[dict], chosen: list[int], mode: str = "partial") -> InlineKeyboardMarkup:
    """Выбор пар: mode=late — на какие опоздаю, partial — какие пропущу."""
    d = day_iso.replace("-", "")
    icon_on = "⏰" if mode == "late" else "❌"
    rows = []
    for ls in lessons:
        on = ls["pair_number"] in chosen
        rows.append([InlineKeyboardButton(
            text=f"{icon_on if on else '▫️'} {ls['pair_number']}. {ls['subject_name']} ({ls['start_time']})",
            callback_data=f"att:t:{ls['pair_number']}",
        )])
    rows.append([
        InlineKeyboardButton(text="◀ Назад", callback_data=f"att:back:{d}"),
        InlineKeyboardButton(text="✅ Готово", callback_data=f"att:ok:{d}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def attendance_reason_kb(day_iso: str) -> InlineKeyboardMarkup:
    """Причина отсутствия — необязательна: можно выбрать готовую, написать свою или ответить без причины."""
    from app.services.attendance_utils import POPULAR_REASONS
    d = day_iso.replace("-", "")
    rows = [[InlineKeyboardButton(text=r, callback_data=f"att:r:{d}:{i}")] for i, r in enumerate(POPULAR_REASONS)]
    rows.append([InlineKeyboardButton(text="✍️ Другая причина", callback_data=f"att:r:{d}:o")])
    rows.append([InlineKeyboardButton(text="Без объяснения", callback_data=f"att:r:{d}:x")])
    rows.append([InlineKeyboardButton(text="◀ Назад", callback_data=f"att:back:{d}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def attendance_pair_kb(day_iso: str, pair_no: int) -> InlineKeyboardMarkup:
    d = day_iso.replace("-", "")
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Буду", callback_data=f"att2:y:{pair_no}:{d}"),
            InlineKeyboardButton(text="❌ Не буду", callback_data=f"att2:n:{pair_no}:{d}"),
        ],
    ])


# --- Админ-панель ----------------------------------------------------------------

def admin_panel_kb(is_owner: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📚 ДЗ", callback_data="adm:hw"),
            InlineKeyboardButton(text="📅 Расписание", callback_data="adm:sch"),
        ],
        [
            InlineKeyboardButton(text="👥 Студенты", callback_data="adm:stu"),
            InlineKeyboardButton(text="👨‍🏫 Преподы+", callback_data="adm:teach:bulk"),
        ],
        [
            InlineKeyboardButton(text="📋 Опрос посещаемости", callback_data="adm:ask"),
        ],
        [
            InlineKeyboardButton(text="📣 Рассылка", callback_data="adm:bc"),
            InlineKeyboardButton(text="⚠️ Метка дня", callback_data="adm:notice"),
        ],
        [
            InlineKeyboardButton(text="📭 Завтра нет пар", callback_data="adm:nopairs"),
        ],
        [
            InlineKeyboardButton(text="📐 Дисциплины", callback_data="adm:disc"),
            InlineKeyboardButton(text="📖 Материалы", callback_data="adm:tb"),
        ],
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="adm:st"),
            InlineKeyboardButton(text="🟢 Статус", callback_data="adm:status"),
        ],
        [
            *([InlineKeyboardButton(text="💾 Бэкап БД", callback_data="adm:backup")] if is_owner else []),  # только создатель
            InlineKeyboardButton(text="🧾 Excel-журнал", callback_data="adm:excel"),
        ],
        *(
            [
                [InlineKeyboardButton(text="🌍 MIGRATEBASE → локально", callback_data="adm:pull_mb")],
                [InlineKeyboardButton(text="🚀 Локально → MIGRATEBASE", callback_data="adm:push_mb")],
            ]
            if is_owner else []
        ),
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="home")],
    ])


def admin_groups_kb(prefix: str) -> InlineKeyboardMarkup:
    streams = all_streams()
    rows = []
    for st in streams:
        for g in groups_of_stream(st.id):
            label = f"{g} · {st.name}" if len(streams) > 1 else g
            rows.append([InlineKeyboardButton(text=label[:60], callback_data=f"{prefix}{g}")])
    rows.append([InlineKeyboardButton(text="◀ Админ-панель", callback_data="adm")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_scope_kb(prefix: str, cancel_cb: str = "adm") -> InlineKeyboardMarkup:
    """Выбор аудитории: конкретная группа или «весь поток» (общий тег потока)."""
    streams = all_streams()
    rows = []
    for st in streams:
        for g in groups_of_stream(st.id):
            rows.append([InlineKeyboardButton(text=f"👥 {g}"[:60], callback_data=f"{prefix}{g}")])
        rows.append([InlineKeyboardButton(text=f"🏛 Весь поток «{st.name}»"[:60], callback_data=f"{prefix}{st.shared_tag}")])
    rows.append([InlineKeyboardButton(text="🗑 Отмена", callback_data=cancel_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_back_kb(target: str = "adm") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀ Назад", callback_data=target)]])
