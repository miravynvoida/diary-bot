from datetime import datetime, date, timedelta
from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, or_

from app.core.database import get_db
from app.core.security import get_current_user, require_roles, verify_group_access, resolve_scope
from app.core.groups import scope_names, group_exists, groups_of_stream, stream_id_of, is_global_admin
from app.core.config import BOT_TOKEN, MSK, PAIR_SLOTS
from app.models.models import User, ScheduleItem, SystemSetting, Subject, DayNotice
from app.services.schedule_utils import (
    week1_bounds,
    week_bounds,
    upcoming_lessons,
    now as su_now,
    get_current_academic_week as _su_current_week,
    get_total_weeks as _su_total_weeks,
    set_total_weeks as _su_set_total_weeks,
    MIN_TOTAL_WEEKS,
    MAX_TOTAL_WEEKS,
)
from app.services import schedule_import as imp
from app.services.schedule_notices import (
    collapse_notice_ranges,
    is_holiday_text,
    notice_text_on,
    notices_for_group,
    week_day_iso,
)
router = APIRouter(prefix="/api/schedule", tags=["Schedule Engine"])

# Единый канон сетки — app.core.config.PAIR_SLOTS (не дублировать локально).
PAIR_STR_SLOTS = {n: f"{a}-{b}" for n, (a, b) in PAIR_SLOTS.items()}

SUBJECT_DEFAULTS = {
    "математика": {"teacher": "Иванова Т.А."},
    "высшая математика": {"teacher": "Иванова Т.А."},
    "история": {"teacher": "Тугова М.А."},
    "русский язык": {"teacher": "Пронина А.В."},
    "литература": {"teacher": "Пронина А.В."},
    "иностранный язык": {"teacher": "Балыкина М.И."},
    "физика": {"teacher": "Апарин Л.А."},
    "информатика": {"teacher": "Шабаев А.А."},
    "обществознание": {"teacher": "Алексеева Л.М."},
    "география": {"teacher": "Иванова Т.А."},
    "химия": {"teacher": "Зыкова Д.А."},
    "биология": {"teacher": "Зыкова Д.А."},
    "физическая культура": {"teacher": "Оринчук А.В."},
    "основы проектной деятельности": {"teacher": "Самохвалова Е.Б."},
    "опд": {"teacher": "Самохвалова Е.Б."},
    "обж": {"teacher": "Груздев И.И."},
    "родной язык": {"teacher": "Куркина В.В."},
}

async def get_current_academic_week(db: AsyncSession) -> int:
    # Единый источник (FIRST_WEEK_START + manual_week + бета-сдвиг часов), а не своя копия с жёсткой датой
    return await _su_current_week(db)

def get_live_status(today_pairs: list[dict]) -> str:
    """Вычисляет статус текущего момента дня"""
    if not today_pairs:
        return "🎉 Сегодня нет пар (выходной)!"

    now_dt = su_now()
    now_hm = now_dt.strftime("%H:%M")

    # Сортируем пары по номеру
    pairs_sorted = sorted(today_pairs, key=lambda x: x["pair_number"])

    first_start = pairs_sorted[0].get("start_time", "08:30")
    last_end = pairs_sorted[-1].get("end_time", "17:00")

    if now_hm < first_start:
        diff_min = (datetime.strptime(first_start, "%H:%M") - datetime.strptime(now_hm, "%H:%M")).seconds // 60
        first_p = pairs_sorted[0]
        return f"⏳ До начала 1 пары ({first_p['subject_name']}) осталось ~{diff_min} мин"

    if now_hm > last_end:
        return "✅ На сегодня все пары завершены! Отличного вечера."

    for p in pairs_sorted:
        st = p.get("start_time", "08:30")
        et = p.get("end_time", "10:00")
        if st <= now_hm <= et:
            return f"🔴 Идёт {p['pair_number']} пара: {p['subject_name']} ({p['lesson_type']}) • ауд. {p['room']} (до {et})"

    # Если мы между парами (перемена)
    for i in range(len(pairs_sorted) - 1):
        et_curr = pairs_sorted[i].get("end_time", "")
        st_next = pairs_sorted[i+1].get("start_time", "")
        if et_curr <= now_hm <= st_next:
            diff_min = (datetime.strptime(st_next, "%H:%M") - datetime.strptime(now_hm, "%H:%M")).seconds // 60
            next_p = pairs_sorted[i+1]
            return f"☕ Перемена! До следующей {next_p['pair_number']} пары ({next_p['subject_name']}) ~{diff_min} мин"

    return "📅 Учебный день в процессе"

class PairIn(BaseModel):
    group_name: str | None = None
    day: str # ПН..СБ
    pair_number: int # 1..6
    subject_name: str
    lesson_type: str = "пр."
    room: str = ""
    teacher: str = ""
    start_time: str = ""
    end_time: str = ""
    status: str = "normal"
    replacement_note: str | None = None

class WeekScheduleIn(BaseModel):
    group_name: str | None = None
    pairs: list[PairIn]

@router.get("")
async def get_schedule(
    week: str = "current",
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)

    current_week = await get_current_academic_week(db)
    target_week = current_week if week == "current" else (int(week) if week.isdigit() else current_week)

    # Запрашиваем пары целевой группы или общепоточные 'all'
    stmt = (
        select(ScheduleItem)
        .where(
            ScheduleItem.week_num == target_week,
            ScheduleItem.group_name.in_(scope_names(target_group))
        )
        .order_by(ScheduleItem.pair_number)
    )
    items = (await db.execute(stmt)).scalars().all()

    days_map = {"ПН": [], "ВТ": [], "СР": [], "ЧТ": [], "ПТ": [], "СБ": []}
    for item in items:
        slot_times = PAIR_SLOTS.get(item.pair_number, ("08:30", "10:00"))
        st = item.start_time or slot_times[0]
        et = item.end_time or slot_times[1]

        p_data = {
            "id": item.id,
            "pair_number": item.pair_number,
            "subject_name": item.subject_name,
            "lesson_type": item.lesson_type,
            "teacher": item.teacher,
            "room": item.room,
            "start_time": st,
            "end_time": et,
            "time_str": f"{st}–{et}",
            "status": item.status,
            "replacement_note": item.replacement_note,
            "previous_room": getattr(item, "previous_room", None),
            "group_name": item.group_name
        }
        if item.day in days_map:
            days_map[item.day].append(p_data)

    day_notices, day_dates, holiday_days = await _week_notice_bundle(db, target_group, target_week)

    # Сегодняшний день для виджета статуса
    weekday_ru = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    today_day_code = weekday_ru[su_now().weekday()]
    today_pairs = days_map.get(today_day_code, [])
    live_status = get_live_status(today_pairs)
    today_notice = day_notices.get(today_day_code) if target_week == current_week else None
    if today_notice and is_holiday_text(today_notice):
        live_status = f"🏖 {today_notice}"

    return {
        "group_name": target_group,
        "current_week": current_week,
        "displayed_week": target_week,
        "is_even": (target_week % 2 == 0),
        "live_status": live_status,
        "today_day_code": today_day_code,
        "days": days_map,
        "day_notices": day_notices,
        "day_dates": day_dates,
        "holiday_days": holiday_days,
    }


async def _week_notice_bundle(db: AsyncSession, group_name: str, week_num: int):
    day_notices: dict[str, str] = {}
    day_dates: dict[str, str] = {}
    holiday_days: list[str] = []
    for day in ("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ"):
        day_iso = week_day_iso(week_num, day)
        if not day_iso:
            continue
        day_dates[day] = day_iso
        text = await notice_text_on(db, group_name, day_iso)
        if text:
            day_notices[day] = text
            if is_holiday_text(text):
                holiday_days.append(day)
    return day_notices, day_dates, holiday_days

_weeks_payload: dict | None = None
_weeks_payload_at: float = 0.0
_WEEKS_TTL_SEC = 120.0


def invalidate_weeks_cache() -> None:
    global _weeks_payload, _weeks_payload_at
    _weeks_payload = None
    _weeks_payload_at = 0.0


@router.get("/weeks")
async def get_schedule_weeks(
    db: AsyncSession = Depends(get_db)
):
    """Список недель семестра. Меняется редко — отдаём из памяти, без пересчёта на каждый заход."""
    import time

    global _weeks_payload, _weeks_payload_at
    now_m = time.monotonic()
    if _weeks_payload is not None and (now_m - _weeks_payload_at) < _WEEKS_TTL_SEC:
        # current_week может смениться в полночь — пересчитываем дёшево из уже прогретого кэша настроек
        cur = await get_current_academic_week(db)
        if cur == _weeks_payload.get("current_week"):
            return _weeks_payload
    cur_week = await get_current_academic_week(db)
    total = await _su_total_weeks(db)
    first_monday = week1_bounds()[0]  # тот же якорь FIRST_WEEK_START, что и в schedule_utils
    payload = {
        "current_week": cur_week,
        "total_weeks": total,
        "weeks": list(range(1, total + 1)),
        "first_monday": first_monday.isoformat(),
        "min_weeks": MIN_TOTAL_WEEKS,
        "max_weeks": MAX_TOTAL_WEEKS,
    }
    _weeks_payload = payload
    _weeks_payload_at = time.monotonic()
    return payload


class TotalWeeksPayload(BaseModel):
    total_weeks: int


@router.put("/total-weeks")
async def put_total_weeks(
    payload: TotalWeeksPayload,
    user: User = Depends(require_roles(["admin"])),
    db: AsyncSession = Depends(get_db),
):
    """Число учебных недель семестра (для редактора расписания и выбора недель)."""
    total = await _su_set_total_weeks(db, payload.total_weeks)
    invalidate_weeks_cache()
    return {
        "total_weeks": total,
        "weeks": list(range(1, total + 1)),
        "min_weeks": MIN_TOTAL_WEEKS,
        "max_weeks": MAX_TOTAL_WEEKS,
    }

@router.get("/week/{week_num}")
async def get_week_schedule_endpoint(
    week_num: int,
    group: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group)

    stmt = (
        select(ScheduleItem)
        .where(
            ScheduleItem.week_num == week_num,
            ScheduleItem.group_name.in_(scope_names(target_group))
        )
        .order_by(ScheduleItem.pair_number)
    )
    items = (await db.execute(stmt)).scalars().all()

    days_map = {"ПН": [], "ВТ": [], "СР": [], "ЧТ": [], "ПТ": [], "СБ": []}
    for item in items:
        slot_times = PAIR_SLOTS.get(item.pair_number, ("08:30", "10:00"))
        p_data = {
            "id": item.id,
            "pair_number": item.pair_number,
            "subject_name": item.subject_name,
            "lesson_type": item.lesson_type,
            "teacher": item.teacher,
            "room": item.room,
            "start_time": item.start_time or slot_times[0],
            "end_time": item.end_time or slot_times[1],
            "status": item.status,
            "replacement_note": item.replacement_note,
            "previous_room": getattr(item, "previous_room", None),
            "group_name": item.group_name
        }
        if item.day in days_map:
            days_map[item.day].append(p_data)

    day_notices, day_dates, holiday_days = await _week_notice_bundle(db, target_group, week_num)
    return {
        "week": week_num,
        "group": target_group,
        "days": days_map,
        "day_notices": day_notices,
        "day_dates": day_dates,
        "holiday_days": holiday_days,
    }

class WeekPairsPayload(BaseModel):
    pairs: list[dict] = []
    group_name: str | None = None

@router.put("/week/{week_num}")
async def put_week_schedule(
    week_num: int,
    payload: WeekPairsPayload,
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, payload.group_name or group, write=True)
    _notices, _dates, holiday_days = await _week_notice_bundle(db, target_group, week_num)
    holiday_set = set(holiday_days)

    old_items = (await db.execute(
        select(ScheduleItem).where(
            ScheduleItem.week_num == week_num,
            ScheduleItem.group_name == target_group,
        )
    )).scalars().all()
    old_rooms = {(it.day, it.pair_number): (it.room or "", getattr(it, "previous_room", None)) for it in old_items}

    # Удаляем существующие пары для этой группы и недели
    await db.execute(
        delete(ScheduleItem).where(
            ScheduleItem.week_num == week_num,
            ScheduleItem.group_name == target_group
        )
    )

    room_changes: list[tuple[str, int, str, str, str]] = []
    for p in payload.pairs:
        subj = (p.get("subject_name") or "").strip()
        if not subj:
            continue
        day = p.get("day", "ПН")
        if day in holiday_set:
            continue
        p_num = int(p.get("pair_number", 1))
        slot_times = PAIR_SLOTS.get(p_num, ("08:30", "10:00"))
        st = p.get("start_time") or slot_times[0]
        et = p.get("end_time") or slot_times[1]

        teacher = (p.get("teacher") or "").strip()
        if not teacher and subj.lower() in SUBJECT_DEFAULTS:
            teacher = SUBJECT_DEFAULTS[subj.lower()]["teacher"]

        room = (p.get("room") or "415").strip()
        prev_room = (p.get("previous_room") or "").strip() or None
        old_room, old_prev = old_rooms.get((day, p_num), ("", None))
        if prev_room and prev_room != room:
            room_changes.append((day, p_num, subj, prev_room, room))
        elif old_room and old_room != room and p.get("room_changed"):
            prev_room = old_room
            room_changes.append((day, p_num, subj, old_room, room))
        elif old_prev and not prev_room:
            prev_room = old_prev

        item = ScheduleItem(
            week_num=week_num,
            group_name=target_group,
            day=day,
            pair_number=p_num,
            start_time=st,
            end_time=et,
            lesson_type=p.get("lesson_type", "пр."),
            subject_name=subj,
            teacher=teacher,
            room=room,
            previous_room=prev_room,
            status=p.get("status", "normal"),
            replacement_note=p.get("replacement_note")
        )
        db.add(item)

    await db.commit()
    if room_changes:
        await _notify_room_changes(db, target_group, week_num, room_changes)
    return {"status": "ok", "week": week_num, "group": target_group}


async def _notify_room_changes(
    db: AsyncSession,
    group_name: str,
    week_num: int,
    changes: list[tuple[str, int, str, str, str]],
) -> None:
    from app.services.notify import notify_user

    students = (await db.execute(
        select(User).where(
            User.group_name == group_name,
            User.role.in_(("student", "vip", "starosta", "zam_starosta")),
            User.is_blocked.is_(False),
        )
    )).scalars().all()
    lines = [f"🏫 <b>Смена аудитории</b> · неделя {week_num} · {group_name}"]
    for day, pair_no, subj, old, new in changes:
        lines.append(f"• {day}, {pair_no} пара, {subj}: ауд. <s>{old}</s> → <b>{new}</b>")
    text = "\n".join(lines)
    for student in students:
        try:
            await notify_user(student, text)
        except Exception:
            continue

@router.post("/week/{target_week}/copy-from/{src_week}")
async def copy_week_schedule(
    target_week: int,
    src_week: int,
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, group, write=True)

    src_items = (await db.execute(
        select(ScheduleItem).where(
            ScheduleItem.week_num == src_week,
            ScheduleItem.group_name == target_group
        )
    )).scalars().all()

    if not src_items:
        raise HTTPException(status_code=404, detail="Неделя источник пуста")

    # Удаляем целевую неделю
    await db.execute(
        delete(ScheduleItem).where(
            ScheduleItem.week_num == target_week,
            ScheduleItem.group_name == target_group
        )
    )

    for item in src_items:
        new_item = ScheduleItem(
            week_num=target_week,
            group_name=target_group,
            day=item.day,
            pair_number=item.pair_number,
            start_time=item.start_time,
            end_time=item.end_time,
            lesson_type=item.lesson_type,
            subject_name=item.subject_name,
            teacher=item.teacher,
            room=item.room,
            status="normal",
            replacement_note=None
        )
        db.add(new_item)

    await db.commit()
    return {"status": "copied", "from": src_week, "to": target_week, "group": target_group}

@router.post("")
async def save_week_schedule(
    payload: WeekScheduleIn,
    week: int = Query(...),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    target_group = resolve_scope(user, payload.group_name, write=True)

    await db.execute(
        delete(ScheduleItem).where(
            ScheduleItem.week_num == week,
            ScheduleItem.group_name == target_group
        )
    )

    for p in payload.pairs:
        subj_clean = p.subject_name.strip().lower()
        teacher = p.teacher.strip()
        if not teacher and subj_clean in SUBJECT_DEFAULTS:
            teacher = SUBJECT_DEFAULTS[subj_clean]["teacher"]

        slot_times = PAIR_SLOTS.get(p.pair_number, ("08:30", "10:00"))
        st = p.start_time or slot_times[0]
        et = p.end_time or slot_times[1]

        item = ScheduleItem(
            week_num=week,
            group_name=target_group,
            day=p.day,
            pair_number=p.pair_number,
            start_time=st,
            end_time=et,
            lesson_type=p.lesson_type,
            subject_name=p.subject_name.strip(),
            teacher=teacher,
            room=p.room.strip(),
            status=p.status,
            replacement_note=p.replacement_note
        )
        db.add(item)

    await db.commit()
    return {"status": "saved", "week": week, "group": target_group}

# --- Ближайшие пары дисциплины (выбор срока ДЗ, окно «когда следующая пара») ---------------------------

@router.get("/upcoming")
async def get_upcoming_lessons(
    subject_id: int | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=100),
    group: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=40),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Будущие пары выбранной дисциплины у группы: из списка можно выбрать срок ДЗ или просто посмотреть даты."""
    target_group = resolve_scope(user, group)
    name = (subject or "").strip()
    if subject_id is not None:
        subj = await db.get(Subject, subject_id)
        if not subj or subj.group_name not in scope_names(target_group):
            raise HTTPException(status_code=404, detail="Дисциплина не найдена")
        name = subj.name
    if not name:
        raise HTTPException(status_code=400, detail="Укажите subject_id или subject")
    lessons = await upcoming_lessons(db, target_group, name, limit=limit)
    return {"group_name": target_group, "subject": name, "items": lessons}


# --- Импорт расписания группы из фото / JSON ---------------------------------------------------------

MAX_SCHEDULE_PHOTO = 15 * 1024 * 1024


class ImportParseIn(BaseModel):
    group: str | None = None
    data: object | None = None   # уже разобранный JSON
    text: str | None = None      # или JSON строкой (вставка из буфера)


class ImportCommitIn(BaseModel):
    group: str | None = None
    pairs: list[dict]
    weeks: object = "all"        # "all" | [1, 2, 5…] — fallback, если у пар нет week/weeks (чёт/нечёт убраны)
    replace: bool = True


def _import_group(user: User, requested: str | None) -> str:
    """Расписание импортируется в одну КОНКРЕТНУЮ группу (не в тег потока) — так оно не затрагивает соседей."""
    target = resolve_scope(user, requested, write=True)
    if not group_exists(target):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу: расписание импортируется на группу, а не на весь поток")
    return target


def _preview(result: imp.ImportResult, extra: dict | None = None) -> dict:
    return {
        "pairs": result.pairs, "warnings": result.warnings, "unknown_subjects": result.unknown_subjects,
        "json": imp.result_to_json(result), **(extra or {}),
    }


@router.get("/import/status")
async def import_status(user: User = Depends(require_roles(["admin", "starosta"]))):
    return {"ai": imp.ai_available(), "pair_slots": {str(k): list(v) for k, v in PAIR_SLOTS.items()}}


@router.post("/import/scan")
async def import_scan(
    file: UploadFile = File(...),
    group: str | None = Form(None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Фото расписания → предпросмотр (ничего не записывается, запись — через /import/commit)."""
    target = _import_group(user, group)
    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Нужен файл-изображение (JPG/PNG)")
    data = await file.read(MAX_SCHEDULE_PHOTO + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(data) > MAX_SCHEDULE_PHOTO:
        raise HTTPException(status_code=413, detail="Фото слишком большое (максимум 15 МБ)")
    try:
        result, model = await imp.scan_photo(db, target, data, file.content_type)
    except imp.ImportUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return _preview(result, {"group_name": target, "model": model})


@router.post("/import/parse")
async def import_parse(
    payload: ImportParseIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Готовый JSON → проверка и предпросмотр (без AI)."""
    target = _import_group(user, payload.group)
    source = payload.data if payload.data is not None else payload.text
    if source is None or source == "":
        raise HTTPException(status_code=400, detail="Передайте data или text")
    known, teachers = await imp.group_subject_info(db, target)
    try:
        result = imp.normalize_import(source, known, teachers)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=422, detail=f"Не удалось разобрать расписание: {e}")
    return _preview(result, {"group_name": target})


@router.post("/import/commit")
async def import_commit(
    payload: ImportCommitIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Записывает подтверждённое расписание в выбранную группу. Пары проверяются заново — клиенту не доверяем."""
    target = _import_group(user, payload.group)
    known, teachers = await imp.group_subject_info(db, target)
    try:
        result = imp.normalize_import(payload.pairs, known, teachers)
        outcome = await imp.apply_import(db, target, result.pairs, payload.weeks, payload.replace)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"status": "ok", **outcome, "warnings": result.warnings}


# --- Импорт УМО (.xls / .xlsx) → date_iso -------------------------------------------------

MAX_UMO_BYTES = 25 * 1024 * 1024


class UmoCommitIn(BaseModel):
    groups: list[dict]
    replace: bool = True


@router.post("/import/umo/parse")
async def umo_parse(
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["admin", "uch_otdel", "director", "founder"])),
):
    """Excel УМО → предпросмотр по существующим группам (unknown sheets → skipped)."""
    from app.services import umo_schedule_xls as umo

    data = await file.read(MAX_UMO_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(data) > MAX_UMO_BYTES:
        raise HTTPException(status_code=413, detail="Файл слишком большой (макс. 25 МБ)")
    name = file.filename or "schedule.xls"
    if not (name.lower().endswith(".xls") or name.lower().endswith(".xlsx")):
        raise HTTPException(status_code=415, detail="Нужен файл .xls или .xlsx")
    try:
        result = umo.parse_umo_bytes(data, name)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Не удалось разобрать Excel: {e}") from e
    return {
        "year": result.year,
        "skipped_sheets": result.skipped_sheets,
        "warnings": result.warnings,
        "groups": [
            {
                "group_name": g.group_name,
                "matched": g.matched,
                "sheet_name": g.sheet_name,
                "pairs": g.pairs,
                "warnings": g.warnings,
            }
            for g in result.groups
        ],
    }


@router.post("/import/umo/commit")
async def umo_commit(
    payload: UmoCommitIn,
    user: User = Depends(require_roles(["admin", "uch_otdel", "director", "founder"])),
    db: AsyncSession = Depends(get_db),
):
    """Запись точечного расписания (date_iso) только в существующие группы из preview."""
    from app.services import umo_schedule_xls as umo

    if not payload.groups:
        raise HTTPException(status_code=400, detail="Нет групп для записи")
    # только группы из реестра + доступ админа
    clean = []
    for g in payload.groups:
        name = g.get("group_name") or g.get("group")
        if not name or not group_exists(name):
            continue
        if not verify_group_access(user, name):
            raise HTTPException(status_code=403, detail=f"Нет доступа к группе {name}")
        pairs = g.get("pairs") or []
        clean.append({"group_name": name, "pairs": pairs})
    if not clean:
        raise HTTPException(status_code=400, detail="Нет известных групп")
    results = await umo.apply_umo_import(db, clean, replace=payload.replace)
    return {"status": "ok", "results": results}


class WeekBreakIn(BaseModel):
    """Отмена пар / метка каникул на неделю или диапазон дат."""
    group: str | None = None
    week_num: int | None = None
    text: str = ""
    date_from: str | None = None  # YYYY-MM-DD
    date_to: str | None = None
    cancel_pairs: bool = True
    all_groups: bool = False


class ClearWeekIn(BaseModel):
    group: str | None = None
    week_num: int
    all_groups: bool = False


class BreakRangeIn(BaseModel):
    group: str | None = None
    text: str = ""
    date_from: str
    date_to: str
    all_groups: bool = False
    new_date_from: str | None = None
    new_date_to: str | None = None
    new_text: str | None = None


def _break_targets(user: User, group: str | None, all_groups: bool) -> list[str]:
    target = resolve_scope(user, group, write=True)
    if not all_groups:
        if not group_exists(target):
            raise HTTPException(status_code=400, detail="Выберите конкретную группу")
        return [target]
    sid = stream_id_of(target)
    names = groups_of_stream(sid) if sid is not None else []
    if not names:
        raise HTTPException(status_code=400, detail="Нет групп потока")
    out = []
    for name in names:
        if verify_group_access(user, name) or is_global_admin(user):
            out.append(name)
    if not out:
        raise HTTPException(status_code=403, detail="Нет прав на группы потока")
    return out


def _parse_range(date_from: str | None, date_to: str | None, week_num: int | None) -> list[date]:
    days: list[date] = []
    if date_from and date_to:
        try:
            d0 = date.fromisoformat(date_from)
            d1 = date.fromisoformat(date_to)
        except ValueError as e:
            raise HTTPException(status_code=400, detail="Даты: YYYY-MM-DD") from e
        if d1 < d0:
            d0, d1 = d1, d0
        cur = d0
        while cur <= d1:
            days.append(cur)
            cur += timedelta(days=1)
        return days
    if week_num:
        monday, sunday = week_bounds(int(week_num))
        cur = monday
        while cur <= sunday:
            days.append(cur)
            cur += timedelta(days=1)
        return days
    raise HTTPException(status_code=400, detail="Укажите week_num или date_from+date_to")


async def _cancel_pairs_on_days(db: AsyncSession, group_name: str, days: list[date], text: str) -> int:
    from app.core.config import WEEKDAYS_RU

    canceled = 0
    want = {d.isoformat() for d in days}
    rows = (
        await db.execute(
            select(ScheduleItem).where(ScheduleItem.group_name.in_(scope_names(group_name)))
        )
    ).scalars().all()
    monday1 = week1_bounds()[0]
    for row in rows:
        try:
            if row.date_iso:
                day_iso = row.date_iso
            else:
                if not row.day or row.week_num is None or row.day not in WEEKDAYS_RU:
                    continue
                day_iso = (monday1 + timedelta(days=7 * (row.week_num - 1) + WEEKDAYS_RU.index(row.day))).isoformat()
        except (ValueError, TypeError):
            continue
        if day_iso in want and row.status != "canceled":
            row.status = "canceled"
            row.replacement_note = text[:255]
            canceled += 1
    return canceled


@router.post("/week-break")
async def post_week_break(
    payload: WeekBreakIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    """Ставит метки дня (DayNotice) и опционально отменяет пары сетки на учебной неделе."""
    targets = _break_targets(user, payload.group, payload.all_groups)
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Укажите комментарий (например: каникулы)")
    if len(text) > 300:
        raise HTTPException(status_code=400, detail="Комментарий — не длиннее 300 символов")

    days = _parse_range(payload.date_from, payload.date_to, payload.week_num)

    notices = 0
    canceled = 0
    for target in targets:
        for d in days:
            iso = d.isoformat()
            existing = (
                await db.execute(
                    select(DayNotice).where(
                        DayNotice.date_iso == iso,
                        DayNotice.group_name == target,
                        DayNotice.text == text,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                continue
            db.add(DayNotice(date_iso=iso, group_name=target, text=text))
            notices += 1
        if payload.cancel_pairs:
            canceled += await _cancel_pairs_on_days(db, target, days, text)

    await db.commit()
    return {
        "status": "ok",
        "group_name": targets[0],
        "groups": targets,
        "days": len(days),
        "notices_added": notices,
        "pairs_canceled": canceled,
    }


@router.get("/breaks")
async def list_breaks(
    group: str | None = Query(default=None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    target = resolve_scope(user, group, write=True)
    rows = await notices_for_group(db, target)
    # редактор видит метки своей группы и общие потока
    return {"group_name": target, "breaks": collapse_notice_ranges(rows)}


@router.put("/breaks")
async def update_break(
    payload: BreakRangeIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    targets = _break_targets(user, payload.group, payload.all_groups)
    old_days = _parse_range(payload.date_from, payload.date_to, None)
    new_from = payload.new_date_from or payload.date_from
    new_to = payload.new_date_to or payload.date_to
    new_days = _parse_range(new_from, new_to, None)
    text = (payload.text or "").strip()
    new_text = (payload.new_text if payload.new_text is not None else text).strip()
    if not new_text:
        raise HTTPException(status_code=400, detail="Укажите комментарий")
    old_isos = {d.isoformat() for d in old_days}
    removed = 0
    added = 0
    for target in targets:
        rows = (
            await db.execute(
                select(DayNotice).where(
                    DayNotice.group_name == target,
                    DayNotice.date_iso.in_(sorted(old_isos)),
                    DayNotice.text == text if text else DayNotice.text.is_not(None),
                )
            )
        ).scalars().all()
        for row in rows:
            if text and row.text != text:
                continue
            await db.delete(row)
            removed += 1
        await db.flush()
        for d in new_days:
            iso = d.isoformat()
            existing = (
                await db.execute(
                    select(DayNotice).where(
                        DayNotice.date_iso == iso,
                        DayNotice.group_name == target,
                        DayNotice.text == new_text,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                continue
            db.add(DayNotice(date_iso=iso, group_name=target, text=new_text))
            added += 1
        if is_holiday_text(new_text):
            await _cancel_pairs_on_days(db, target, new_days, new_text)
    await db.commit()
    return {"status": "ok", "removed": removed, "added": added}


@router.delete("/breaks")
async def delete_break(
    payload: BreakRangeIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    targets = _break_targets(user, payload.group, payload.all_groups)
    days = _parse_range(payload.date_from, payload.date_to, None)
    isos = {d.isoformat() for d in days}
    text = (payload.text or "").strip()
    removed = 0
    for target in targets:
        stmt = select(DayNotice).where(
            DayNotice.group_name == target,
            DayNotice.date_iso.in_(sorted(isos)),
        )
        if text:
            stmt = stmt.where(DayNotice.text == text)
        rows = (await db.execute(stmt)).scalars().all()
        for row in rows:
            await db.delete(row)
            removed += 1
    await db.commit()
    return {"status": "ok", "removed": removed}


@router.post("/clear-week")
async def clear_week_schedule(
    payload: ClearWeekIn,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db),
):
    targets = _break_targets(user, payload.group, payload.all_groups)
    week_num = int(payload.week_num)
    deleted = 0
    for target in targets:
        res = await db.execute(
            delete(ScheduleItem).where(
                ScheduleItem.week_num == week_num,
                ScheduleItem.group_name == target,
            )
        )
        deleted += res.rowcount or 0
    await db.commit()
    return {"status": "ok", "week": week_num, "groups": targets, "deleted": deleted}


@router.delete("/{item_id}")
async def delete_schedule_item(
    item_id: int,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    item = (await db.execute(select(ScheduleItem).where(ScheduleItem.id == item_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Пара не найдена")

    if not verify_group_access(user, item.group_name):
        raise HTTPException(status_code=403, detail="Нельзя удалять пару чужой группы")

    await db.delete(item)
    await db.commit()
    return {"status": "deleted"}