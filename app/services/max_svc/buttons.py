"""Рендер универсальных NotifyButton → inline_keyboard MAX."""
from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from app.services.notify import NotifyButton

# MAX: короткий payload; префикс max: для наших callback, иначе пробрасываем как есть (att:…)
_MAX_PAYLOAD = 128


def _resolved_max_bot_username() -> str:
    """Ник для open_app.web_app. Плейсхолдеры из шаблона .env считаем пустыми."""
    from app.core import config as cfg
    name = (cfg.MAX_BOT_USERNAME or "").strip().lstrip("@")
    if not name:
        return ""
    upper = name.upper()
    if "ВСТАВЬ" in name.upper() or upper.startswith("INSERT") or "PLACEHOLDER" in upper:
        return ""
    return name


def _open_diary_button(text: str = "📱 Открыть дневник") -> dict:
    """open_app требует web_app = публичное имя бота MAX; иначе API 400 и мы теряли ВСЮ клавиатуру.

    Если ник бота неизвестен — безопасный fallback: link на WEBAPP_URL (откроет браузер БЕЗ
    initData → экран «войдите через Telegram»). Поэтому ник надо задать или подтянуть из /me.
    """
    from app.core import config as cfg
    label = (text or "📱 Открыть дневник")[:40]
    name = _resolved_max_bot_username()
    if name:
        return {"type": "open_app", "text": label, "web_app": name}
    url = (cfg.WEBAPP_URL or "").rstrip("/")
    if url.startswith("https://"):
        return {"type": "link", "text": label, "url": url[:2048]}
    return {"type": "callback", "text": label, "payload": "max:diary"}


def _is_diary_button(cell: dict) -> bool:
    if cell.get("type") == "open_app":
        return True
    text = (cell.get("text") or "").lower()
    return (("дневник" in text) or ("кабинет" in text)) and cell.get("type") in ("link", "callback", "open_app")


def ensure_open_app_button(attachments: list) -> None:
    """Добавить кнопку дневника отдельным рядом, не затирая уже собранные callback-кнопки."""
    btn = _open_diary_button()
    for att in attachments:
        if not isinstance(att, dict) or att.get("type") != "inline_keyboard":
            continue
        payload = att.setdefault("payload", {})
        rows = payload.setdefault("buttons", [])
        if any(_is_diary_button(c) for row in rows for c in (row or []) if isinstance(c, dict)):
            return
        rows.append([btn])
        return
    attachments.append({"type": "inline_keyboard", "payload": {"buttons": [[btn]]}})


def strip_open_app_buttons(attachments: list | None) -> list | None:
    """Убрать open_app (кабинет MAX без mini-app часто отвечает 400 на всё сообщение).

    Callback-ряды сохраняем. Саму кнопку дневника при https меняем на link, иначе на callback,
    чтобы клавиатура не схлопнулась в пустоту.
    """
    from app.core import config as cfg
    if not attachments:
        return None
    out = []
    for att in attachments:
        if not isinstance(att, dict) or att.get("type") != "inline_keyboard":
            out.append(att)
            continue
        payload = att.get("payload") or {}
        rows_in = payload.get("buttons") or []
        rows_out = []
        for row in rows_in:
            cells = []
            for cell in row or []:
                if isinstance(cell, dict) and cell.get("type") == "open_app":
                    url = (cfg.WEBAPP_URL or "").rstrip("/")
                    label = (cell.get("text") or "Дневник")[:40]
                    if url.startswith("https://"):
                        cells.append({"type": "link", "text": label, "url": url[:2048]})
                    else:
                        cells.append({"type": "callback", "text": label, "payload": "max:diary"})
                    continue
                cells.append(cell)
            if cells:
                # open_app/link в одном ряду — не больше трёх (лимит MAX)
                linkish = sum(1 for c in cells if isinstance(c, dict) and c.get("type") in ("open_app", "link"))
                if linkish > 3:
                    kept, links = [], []
                    for c in cells:
                        if isinstance(c, dict) and c.get("type") in ("open_app", "link"):
                            links.append(c)
                        else:
                            kept.append(c)
                    if kept:
                        rows_out.append(kept)
                    for i in range(0, len(links), 3):
                        rows_out.append(links[i:i + 3])
                else:
                    rows_out.append(cells)
        if rows_out:
            out.append({"type": "inline_keyboard", "payload": {"buttons": rows_out}})
    return out or None


def render_max_keyboard(buttons: Sequence[Sequence["NotifyButton"]] | None) -> list | None:
    if not buttons:
        return None
    rows = []
    for row in buttons:
        cells = []
        for b in row:
            text = (b.text or "")[:40]
            if b.open_app:
                cells.append(_open_diary_button(text))
            elif b.url:
                cells.append({"type": "link", "text": text, "url": b.url[:2048]})
            elif b.callback:
                payload = b.callback
                # Telegram att:/hw: колбэки пробрасываем; max-меню уже с префиксом max:
                if not payload.startswith("max:") and payload.startswith(("att:", "att2:", "hw:", "join:")):
                    payload = f"max:{payload}"
                cells.append({
                    "type": "callback",
                    "text": text,
                    "payload": payload[:_MAX_PAYLOAD],
                })
        if cells:
            rows.append(cells)
    if not rows:
        return None
    return [{"type": "inline_keyboard", "payload": {"buttons": rows}}]


def menu_keyboard(user=None) -> list:
    from app.services.campus_schedule import is_teacher_bot
    from app.services.notify import NotifyButton

    if is_teacher_bot(user):
        return render_max_keyboard([
            [
                NotifyButton(text="📅 Расписание", callback="max:sch"),
                NotifyButton(text="🚪 Кампус", callback="max:camp"),
            ],
            [
                NotifyButton(text="✉️ Почта", callback="max:mail"),
                NotifyButton(text="🔗 Код /auth", callback="max:tgcode"),
            ],
            [NotifyButton(text="📱 Открыть кабинет", open_app=True)],
        ]) or []
    return render_max_keyboard([
        [
            NotifyButton(text="📅 Расписание", callback="max:sch"),
            NotifyButton(text="📚 ДЗ", callback="max:hw"),
        ],
        [
            NotifyButton(text="📊 Оценки", callback="max:grades"),
            NotifyButton(text="📋 Опрос", callback="max:att"),
        ],
        [
            NotifyButton(text="✉️ Почта", callback="max:mail"),
            NotifyButton(text="🔗 Код /auth", callback="max:tgcode"),
        ],
        [NotifyButton(text="📱 Открыть дневник", open_app=True)],
    ]) or []


def home_row() -> list:
    from app.services.notify import NotifyButton
    return [NotifyButton(text="🏠 Главное меню", callback="max:home")]


def sch_menu_keyboard(today_iso: str, tomorrow_iso: str, *, teacher: bool = False) -> list:
    from app.services.notify import NotifyButton
    rows = [
        [
            NotifyButton(text="📅 Сегодня", callback=f"max:sch:d:{today_iso}"),
            NotifyButton(text="📅 Завтра", callback=f"max:sch:d:{tomorrow_iso}"),
        ],
        [NotifyButton(text="🗓 Выбрать день", callback="max:sch:cal")],
    ]
    if teacher:
        rows.append([NotifyButton(text="📆 Неделя", callback="max:sch:week")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def teacher_week_keyboard(week: int, *, prefix: str = "max:sch:w") -> list:
    from app.services.notify import NotifyButton
    prev_w = max(1, week - 1)
    next_w = week + 1
    back = "max:camp" if prefix.startswith("max:camp") else "max:sch"
    back_text = "◀ Кампус" if prefix.startswith("max:camp") else "◀ К расписанию"
    return render_max_keyboard([
        [
            NotifyButton(text="◀ Пред. неделя", callback=f"{prefix}:{prev_w}"),
            NotifyButton(text="След. неделя ▶", callback=f"{prefix}:{next_w}"),
        ],
        [NotifyButton(text=back_text, callback=back)],
        home_row(),
    ]) or []


def campus_menu_keyboard() -> list:
    from app.services.notify import NotifyButton
    return render_max_keyboard([
        [NotifyButton(text="🚪 Свободная аудитория", callback="max:camp:free")],
        [NotifyButton(text="🔎 Поиск по аудитории", callback="max:camp:room")],
        [NotifyButton(text="👩‍🏫 Пары преподавателя", callback="max:camp:teacher")],
        [NotifyButton(text="📅 Расписание группы", callback="max:camp:grp")],
        home_row(),
    ]) or []


def campus_free_pair_keyboard() -> list:
    from app.services.notify import NotifyButton
    rows = []
    row = []
    for n in range(1, 8):
        row.append(NotifyButton(text=f"{n} пара", callback=f"max:camp:fp:{n}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([NotifyButton(text="◀ Кампус", callback="max:camp")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def campus_free_date_keyboard(pair: int, today_iso: str, tomorrow_iso: str) -> list:
    from app.services.notify import NotifyButton
    return render_max_keyboard([
        [NotifyButton(text="Сегодня", callback=f"max:camp:fd:{pair}:{today_iso}")],
        [NotifyButton(text="Завтра", callback=f"max:camp:fd:{pair}:{tomorrow_iso}")],
        [NotifyButton(text="◀ Пары", callback="max:camp:free")],
        home_row(),
    ]) or []


def campus_group_pick_keyboard(groups: list[str]) -> list:
    from app.services.notify import NotifyButton
    rows = [
        [NotifyButton(text=name, callback=f"max:camp:gi:{idx}")]
        for idx, name in enumerate(groups[:40])
    ]
    rows.append([NotifyButton(text="◀ Кампус", callback="max:camp")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def campus_group_week_keyboard(idx: int, week: int) -> list:
    from app.services.notify import NotifyButton
    prev_w = max(1, week - 1)
    next_w = week + 1
    return render_max_keyboard([
        [
            NotifyButton(text="◀ Пред. неделя", callback=f"max:camp:gw:{idx}:{prev_w}"),
            NotifyButton(text="След. неделя ▶", callback=f"max:camp:gw:{idx}:{next_w}"),
        ],
        [NotifyButton(text="◀ Группы", callback="max:camp:grp")],
        home_row(),
    ]) or []


def day_nav_keyboard(day_iso: str, prev_iso: str, next_iso: str) -> list:
    from app.services.notify import NotifyButton
    return render_max_keyboard([
        [
            NotifyButton(text="◀ Пред. день", callback=f"max:sch:d:{prev_iso}"),
            NotifyButton(text="След. день ▶", callback=f"max:sch:d:{next_iso}"),
        ],
        [NotifyButton(text="🗓 Календарь", callback="max:sch:cal")],
        [
            NotifyButton(text="◀ К расписанию", callback="max:sch"),
            NotifyButton(text="🏠 Меню", callback="max:home"),
        ],
    ]) or []


def month_keyboard(year: int, month: int, today_iso: str) -> list:
    """Календарь месяца — как в Telegram (≤210 кнопок)."""
    import calendar
    from app.services.notify import NotifyButton

    weekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    rows: list[list] = [[NotifyButton(text=w, callback="max:noop") for w in weekdays]]
    cal = calendar.Calendar(firstweekday=0)
    week: list = []
    for day in cal.itermonthdates(year, month):
        if day.month != month:
            week.append(NotifyButton(text="·", callback="max:noop"))
        else:
            iso = day.isoformat()
            label = f"[{day.day}]" if iso == today_iso else str(day.day)
            week.append(NotifyButton(text=label, callback=f"max:sch:d:{iso}"))
        if len(week) == 7:
            rows.append(week)
            week = []
    if week:
        while len(week) < 7:
            week.append(NotifyButton(text="·", callback="max:noop"))
        rows.append(week)

    if month == 1:
        prev_y, prev_m = year - 1, 12
    else:
        prev_y, prev_m = year, month - 1
    if month == 12:
        next_y, next_m = year + 1, 1
    else:
        next_y, next_m = year, month + 1
    rows.append([
        NotifyButton(text="◀", callback=f"max:sch:cal:{prev_y}-{prev_m:02d}"),
        NotifyButton(text=f"{month:02d}.{year}", callback="max:noop"),
        NotifyButton(text="▶", callback=f"max:sch:cal:{next_y}-{next_m:02d}"),
    ])
    rows.append([
        NotifyButton(text="◀ К расписанию", callback="max:sch"),
        NotifyButton(text="🏠 Меню", callback="max:home"),
    ])
    return render_max_keyboard(rows) or []


def hw_subjects_keyboard(subjects: list[tuple[int, str, bool]]) -> list:
    from app.services.notify import NotifyButton
    rows = []
    for sid, label, fresh in subjects:
        mark = "✳️ " if fresh else ""
        rows.append([NotifyButton(text=f"{mark}{label}"[:40], callback=f"max:hw:{sid}")])
    rows.append([NotifyButton(text="📥 Выполненные", callback="max:hw:dl")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def hw_list_keyboard(subject_id: int, items: list[tuple[int, str]]) -> list:
    from app.services.notify import NotifyButton
    rows = [[NotifyButton(text=label[:40], callback=f"max:hw:v:{hid}")] for hid, label in items]
    rows.append([NotifyButton(text="◀ К предметам", callback="max:hw")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def hw_detail_keyboard(hw_id: int, subject_id: int, is_done: bool) -> list:
    from app.services.notify import NotifyButton
    rows = [[
        NotifyButton(
            text="↩️ Не выполнено" if is_done else "✅ Выполнено",
            callback=f"max:hw:done:{hw_id}",
        )
    ]]
    rows.append([NotifyButton(text="📎 Файлы — в дневнике", open_app=True)])
    rows.append([NotifyButton(text="◀ К дисциплине", callback=f"max:hw:{subject_id}")])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def back_home_keyboard(*, back_callback: str | None = None, back_text: str = "◀ Назад") -> list:
    from app.services.notify import NotifyButton
    rows = []
    if back_callback:
        rows.append([NotifyButton(text=back_text, callback=back_callback)])
    rows.append(home_row())
    return render_max_keyboard(rows) or []


def attendance_quick_keyboard(day_iso: str) -> list:
    """Быстрые статусы без FSM; «причина» → Mini App / ссылка."""
    from app.services.notify import NotifyButton
    d = day_iso.replace("-", "")
    return render_max_keyboard([
        [NotifyButton(text="✅ Буду на всех", callback=f"max:att:full:{d}")],
        [
            NotifyButton(text="🤒 Заболел", callback=f"max:att:sick:{d}"),
            NotifyButton(text="❌ Не буду", callback=f"max:att:none:{d}"),
        ],
        [NotifyButton(text="⏰ Опоздаю / частично — в дневнике", open_app=True)],
        home_row(),
    ]) or []
