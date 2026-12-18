"""Импорт расписания ГРУППЫ из фото/JSON.

Конвейер: фото → Gemini (структурированный JSON) | готовый JSON → `normalize_import` (проверка и приведение
к формату сетки) → предпросмотр → `apply_import` (запись в `schedules` только для одной группы).

Изоляция: пары пишутся с `group_name` = ровно эта группа (не тег потока), так что расписание соседних
групп и потока не меняется. Дисциплины сопоставляются только со списком этой группы (её + общие её потока).
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PAIR_SLOTS, WEEKDAYS_RU
from app.core.groups import scope_names
from app.models.models import ScheduleItem, Subject
from app.services.schedule_utils import (
    DEFAULT_TOTAL_WEEKS,
    MAX_TOTAL_WEEKS,
    get_total_weeks,
    norm_subject,
    parse_hm,
    same_subject,
)

# Верхняя граница при разборе week/weeks из JSON/фото (настройка семестра — отдельно).
TOTAL_WEEKS = MAX_TOTAL_WEEKS
MAX_PAIRS = 120
DAYS = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ"]

_DAY_ALIASES = {
    "пн": "ПН", "пон": "ПН", "понедельник": "ПН", "mon": "ПН", "monday": "ПН", "1": "ПН",
    "вт": "ВТ", "втор": "ВТ", "вторник": "ВТ", "tue": "ВТ", "tuesday": "ВТ", "2": "ВТ",
    "ср": "СР", "сре": "СР", "среда": "СР", "wed": "СР", "wednesday": "СР", "3": "СР",
    "чт": "ЧТ", "чет": "ЧТ", "четверг": "ЧТ", "thu": "ЧТ", "thursday": "ЧТ", "4": "ЧТ",
    "пт": "ПТ", "пят": "ПТ", "пятница": "ПТ", "fri": "ПТ", "friday": "ПТ", "5": "ПТ",
    "сб": "СБ", "суб": "СБ", "суббота": "СБ", "sat": "СБ", "saturday": "СБ", "6": "СБ",
}
_TYPE_ALIASES = {
    "лек": "лек.", "лекция": "лек.", "л": "лек.", "lecture": "лек.",
    "пр": "пр.", "практика": "пр.", "практ": "пр.", "практическое": "пр.", "семинар": "пр.", "сем": "пр.", "practice": "пр.",
    "лаб": "лаб.", "лабораторная": "лаб.", "лаб.р": "лаб.", "lab": "лаб.",
}
def _clean(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


def _day(v) -> str | None:
    key = str(v or "").strip().lower().rstrip(".")
    if key.upper() in DAYS:
        return key.upper()
    return _DAY_ALIASES.get(key)


def _lesson_type(v) -> str:
    raw = _clean(v, 20)
    key = raw.lower().rstrip(".")
    if not key:
        return "пр."
    return _TYPE_ALIASES.get(key, raw)


def _parse_weeks_field(v) -> list[int]:
    """week / weeks / week_num → список номеров 1..TOTAL_WEEKS. Пусто → []."""
    if v is None or v == "":
        return []
    if isinstance(v, bool):
        return []
    if isinstance(v, int):
        return [v] if 1 <= v <= TOTAL_WEEKS else []
    if isinstance(v, float) and v == int(v):
        n = int(v)
        return [n] if 1 <= n <= TOTAL_WEEKS else []
    if isinstance(v, (list, tuple)):
        out: list[int] = []
        for x in v:
            out.extend(_parse_weeks_field(x))
        return sorted(set(out))
    s = str(v).strip().lower().replace("неделя", " ").replace("н.", " ")
    # "1-4,7" / "1, 2, 5"
    found: list[int] = []
    for part in re.split(r"[,;/\s]+", s):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d{1,2})\s*[-–—]\s*(\d{1,2})$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            lo, hi = min(a, b), max(a, b)
            for n in range(lo, hi + 1):
                if 1 <= n <= TOTAL_WEEKS:
                    found.append(n)
            continue
        if part.isdigit():
            n = int(part)
            if 1 <= n <= TOTAL_WEEKS:
                found.append(n)
    return sorted(set(found))


# --- Схема и промпт для Gemini ---------------------------------------------------------------

SCHEDULE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "week": {"type": "INTEGER"},
        "weeks": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "pairs": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "day": {"type": "STRING"},
                    "pair_number": {"type": "INTEGER"},
                    "subject_name": {"type": "STRING"},
                    "lesson_type": {"type": "STRING"},
                    "room": {"type": "STRING"},
                    "teacher": {"type": "STRING"},
                    "start_time": {"type": "STRING"},
                    "end_time": {"type": "STRING"},
                    "week": {"type": "INTEGER"},
                    "weeks": {"type": "ARRAY", "items": {"type": "INTEGER"}},
                    "uncertain": {"type": "BOOLEAN"},
                },
                "required": ["day", "pair_number", "subject_name"],
            },
        },
        "notes": {"type": "STRING"},
    },
    "required": ["pairs"],
}


def build_schedule_prompt(group: str, known_subjects: list[str]) -> str:
    subj = "\n".join(f"• {s}" for s in known_subjects) or "(список пуст — пиши названия как на фото)"
    slots = "\n".join(f"{n} пара — {a}–{b}" for n, (a, b) in sorted(PAIR_SLOTS.items()))
    return f"""Ты оцифровываешь фото расписания занятий учебной группы {group} (колледж/вуз). Фото может быть
скриншотом, фотографией листа на стене или таблицы с телефона.

ДИСЦИПЛИНЫ ЭТОЙ ГРУППЫ В СИСТЕМЕ (если на фото то же название, пиши его в точности так; сокращения раскрывай):
{subj}

СЕТКА ЗВОНКОВ:
{slots}

ВАЖНО: расписание НЕ повторяется по чётным/нечётным неделям. У каждой сетки есть НОМЕР УЧЕБНОЙ НЕДЕЛИ
(1–{TOTAL_WEEKS}). Если на фото видно «неделя 5», «5 неделя», «Неделя №7» — запиши это в поле week (целое число)
на корне JSON и/или у каждой пары. Не используй числитель/знаменатель и не выдумывай чёт/нечёт.

ЗАДАЧА: вернуть ВСЕ занятия этой недели одним списком pairs. Для каждого занятия:
• day — день недели: ПН, ВТ, СР, ЧТ, ПТ или СБ;
• pair_number — номер пары 1–{max(PAIR_SLOTS)} (если указано время, определи номер по сетке звонков);
• subject_name — название дисциплины;
• lesson_type — «лек.», «пр.» или «лаб.» (если не указано — «пр.»);
• room — аудитория (как написано, иначе пустая строка);
• teacher — преподаватель (как написано, иначе пустая строка);
• start_time/end_time — только если на фото ВИДНО время, отличное от сетки (формат ЧЧ:ММ), иначе пустые;
• week — номер учебной недели 1–{TOTAL_WEEKS}, если он указан у этой строки; иначе можно опереться на корневой week;
• uncertain=true, если строку/слово плохо видно или ты не уверен.

ПРАВИЛА: не выдумывай занятия, которых нет на фото; пустые «окна» пропускай; воскресенье игнорируй; каждый день
читай отдельно и не путай соседние столбцы/строки; одинаковые занятия не дублируй. В notes напиши (по-русски),
если что-то мешало (обрезано, блики, непонятная легенда) или номер недели не удалось прочитать.

Верни JSON по заданной схеме и больше ничего."""


# --- Приведение к формату сетки --------------------------------------------------------------

@dataclass
class ImportResult:
    pairs: list[dict]
    warnings: list[str]
    unknown_subjects: list[str]


def _extract_pairs(data) -> list[dict]:
    """Принимает {"pairs": [...]}, просто список или {"ПН": [...], "ВТ": [...]}."""
    if isinstance(data, str):
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", data.strip(), flags=re.IGNORECASE))
    if isinstance(data, list):
        return [p for p in data if isinstance(p, dict)]
    if not isinstance(data, dict):
        raise ValueError("Ожидался JSON-объект с полем pairs или список пар")
    if isinstance(data.get("pairs"), list):
        return [p for p in data["pairs"] if isinstance(p, dict)]
    days = data.get("days") if isinstance(data.get("days"), dict) else data
    out: list[dict] = []
    for key, value in days.items():
        d = _day(key)
        if d and isinstance(value, list):
            for p in value:
                if isinstance(p, dict):
                    out.append({"day": d, **p})
    if not out:
        raise ValueError("В JSON не найдено ни одной пары (ожидается pairs или дни ПН…СБ)")
    return out


def _match_subject(name: str, known: list[str]) -> tuple[str, bool]:
    """(каноническое название, найдено ли в списке группы). Нечёткое совпадение — чтобы «Матем.» не плодило дубли."""
    for k in known:
        if same_subject(k, name):
            return k, True
    keys = {norm_subject(k): k for k in known}
    close = difflib.get_close_matches(norm_subject(name), list(keys), n=1, cutoff=0.82)
    if close:
        return keys[close[0]], True
    return name, False


def normalize_import(data, known_subjects: list[str], subject_teachers: dict[str, str] | None = None) -> ImportResult:
    """Проверка и приведение пар. Недели — явные номера (week/weeks), без чёт/нечёт."""
    doc_weeks: list[int] = []
    if isinstance(data, dict):
        doc_weeks = _parse_weeks_field(
            data.get("weeks") if data.get("weeks") not in (None, "") else data.get("week") or data.get("week_num")
        )
        if data.get("week_parity") not in (None, ""):
            # старое поле больше не поддерживаем
            pass

    raw_pairs = _extract_pairs(data)
    if len(raw_pairs) > MAX_PAIRS:
        raise ValueError(f"Слишком много пар ({len(raw_pairs)}), максимум {MAX_PAIRS}")
    warnings: list[str] = []
    unknown: list[str] = []
    out: list[dict] = []
    # занятость: (day, pair, week) — пустая неделя означает «неделя ещё не задана»
    seen: set[tuple[str, int, int | None]] = set()
    teachers = {norm_subject(k): v for k, v in (subject_teachers or {}).items()}

    for i, p in enumerate(raw_pairs, 1):
        day = _day(p.get("day"))
        subject = _clean(p.get("subject_name") or p.get("subject") or p.get("name"), 100)
        try:
            num = int(p.get("pair_number") or p.get("pair") or p.get("number"))
        except (TypeError, ValueError):
            num = 0
        if not day:
            warnings.append(f"Строка {i}: непонятный день «{p.get('day')}» — пропущена")
            continue
        if not subject:
            warnings.append(f"Строка {i} ({day}): нет названия дисциплины — пропущена")
            continue
        if not (1 <= num <= max(PAIR_SLOTS)):
            warnings.append(f"Строка {i} ({day}, {subject}): номер пары «{p.get('pair_number')}» вне 1–{max(PAIR_SLOTS)} — пропущена")
            continue

        if p.get("week_parity") not in (None, ""):
            warnings.append(
                f"Строка {i} ({day}, {subject}): week_parity больше не используется — укажите week/weeks (номер недели)"
            )

        pair_weeks = _parse_weeks_field(
            p.get("weeks") if p.get("weeks") not in (None, "") else p.get("week") or p.get("week_num")
        ) or list(doc_weeks)

        canon, found = _match_subject(subject, known_subjects)

        conflict = False
        check_weeks: list[int | None] = pair_weeks if pair_weeks else [None]
        for w in check_weeks:
            key = (day, num, w)
            if key in seen or ((day, num, None) in seen and w is not None) or (
                w is None and any(s[0] == day and s[1] == num for s in seen)
            ):
                warnings.append(f"{day}, {num} пара: уже есть другое занятие — «{canon}» пропущено")
                conflict = True
                break
        if conflict:
            continue

        for w in check_weeks:
            seen.add((day, num, w))
        if not found and canon not in unknown:
            unknown.append(canon)
        slot_start, slot_end = PAIR_SLOTS[num]
        st = parse_hm(str(p.get("start_time") or "")) or ""
        en = parse_hm(str(p.get("end_time") or "")) or ""
        teacher = _clean(p.get("teacher"), 100) or teachers.get(norm_subject(canon), "")
        out.append({
            "day": day, "pair_number": num, "subject_name": canon,
            "lesson_type": _lesson_type(p.get("lesson_type") or p.get("type")),
            "room": _clean(p.get("room"), 30), "teacher": teacher,
            "start_time": st if st and st != slot_start else "",
            "end_time": en if en and en != slot_end else "",
            "weeks": pair_weeks,
            "uncertain": bool(p.get("uncertain")),
            "known_subject": found,
        })

    out.sort(key=lambda r: (DAYS.index(r["day"]), r["pair_number"], r["weeks"][:1] or [0]))
    if not out:
        raise ValueError("Не удалось получить ни одной пары")
    warnings.extend(detect_soft_conflicts(out))
    return ImportResult(out, warnings, unknown)


def detect_soft_conflicts(pairs: list[dict], *, group_name: str | None = None) -> list[str]:
    """Мягкие предупреждения: одна аудитория / один преподаватель в один слот (в рамках батча)."""
    warnings: list[str] = []
    by_room: dict[tuple, list[str]] = {}
    by_teacher: dict[tuple, list[str]] = {}
    prefix = f"{group_name}: " if group_name else ""
    for p in pairs:
        day = p.get("day") or ""
        num = int(p.get("pair_number") or 0)
        weeks = p.get("weeks") or [None]
        subj = p.get("subject_name") or "?"
        room = (p.get("room") or "").strip().lower()
        teacher = (p.get("teacher") or "").strip().lower()
        for w in weeks if weeks else [None]:
            slot = (day, num, w)
            if room and room not in ("--", "—", "-", "\"--_\"", "\"\"--\""):
                by_room.setdefault(slot + (room,), []).append(subj)
            if teacher:
                by_teacher.setdefault(slot + (teacher,), []).append(subj)
    for key, subjects in by_room.items():
        if len(subjects) > 1:
            day, num, _w, room = key[0], key[1], key[2], key[3]
            warnings.append(
                f"{prefix}конфликт аудитории «{room}»: {day}, {num} пара — {', '.join(subjects)}"
            )
    for key, subjects in by_teacher.items():
        if len(subjects) > 1:
            day, num, _w, teacher = key[0], key[1], key[2], key[3]
            warnings.append(
                f"{prefix}конфликт преподавателя «{teacher}»: {day}, {num} пара — {', '.join(subjects)}"
            )
    return warnings


def target_weeks(weeks, total: int | None = None) -> list[int]:
    """'all' | [номера] | '1,2,5' → отсортированный список недель 1..total.
    Чёт/нечёт больше не поддерживаются."""
    n = int(total) if total and total > 0 else DEFAULT_TOTAL_WEEKS
    n = max(1, min(TOTAL_WEEKS, n))
    if weeks in (None, "", "all"):
        return list(range(1, n + 1))
    if weeks in ("odd", "even"):
        raise ValueError(
            "Чётные/нечётные недели убраны: укажите номера недель (например [5] или week: 5 в JSON)"
        )
    parsed = _parse_weeks_field(weeks)
    if parsed:
        return parsed
    raise ValueError(f"weeks: all | список номеров недель 1–{n} (например [5] или \"5,6\")")


async def group_subject_info(db: AsyncSession, group: str) -> tuple[list[str], dict[str, str]]:
    """Дисциплины, видимые ИМЕННО этой группе (её + общие её потока), и их преподаватели."""
    rows = (await db.execute(
        select(Subject).where(Subject.group_name.in_(scope_names(group))).order_by(Subject.id)
    )).scalars().all()
    names, teachers = [], {}
    for s in rows:
        if s.name not in names:
            names.append(s.name)
        if s.teacher:
            teachers[s.name] = s.teacher
    return names, teachers


async def apply_import(db: AsyncSession, group: str, pairs: list[dict], weeks="all", replace: bool = True) -> dict:
    """Записывает расписание в `schedules` для одной группы.

    У каждой пары свой список `weeks`. Если у пары weeks пуст — берётся fallback `weeks` с коммита.
    replace=True — шаблон выбранных недель (без date_iso) заменяется целиком."""
    total = await get_total_weeks(db)
    fallback = target_weeks(weeks, total=total)
    # Какие week_num реально будут затронуты
    touch: set[int] = set()
    resolved: list[tuple[dict, list[int]]] = []
    for p in pairs:
        wl = list(p.get("weeks") or []) or list(fallback)
        if not wl:
            raise ValueError(
                f"У пары {p.get('day')} {p.get('pair_number')} нет номера недели — "
                "укажите week/weeks в JSON или выберите недели при записи"
            )
        touch.update(wl)
        resolved.append((p, wl))

    week_list = sorted(touch)
    if replace:
        await db.execute(delete(ScheduleItem).where(
            ScheduleItem.group_name == group,
            ScheduleItem.week_num.in_(week_list),
            ScheduleItem.date_iso.is_(None),
        ))
        busy: set[tuple[int, str, int]] = set()
    else:
        existing = (await db.execute(select(ScheduleItem).where(
            ScheduleItem.group_name == group, ScheduleItem.week_num.in_(week_list), ScheduleItem.date_iso.is_(None),
        ))).scalars().all()
        busy = {(it.week_num, it.day, it.pair_number) for it in existing}

    created = skipped = 0
    for p, wl in resolved:
        for week in wl:
            key = (week, p["day"], p["pair_number"])
            if key in busy:
                skipped += 1
                continue
            slot_start, slot_end = PAIR_SLOTS[p["pair_number"]]
            db.add(ScheduleItem(
                group_name=group, week_num=week, day=p["day"], pair_number=p["pair_number"],
                start_time=p.get("start_time") or slot_start, end_time=p.get("end_time") or slot_end,
                lesson_type=p["lesson_type"], subject_name=p["subject_name"], teacher=p.get("teacher") or "",
                room=p.get("room") or "", status="normal",
            ))
            busy.add(key)
            created += 1
    await db.commit()
    return {"created": created, "skipped": skipped, "weeks": week_list, "group": group}


# --- Распознавание фото ------------------------------------------------------------------------

class ImportUnavailable(RuntimeError):
    """AI-распознавание не настроено (нет GEMINI_API_KEY)."""


def ai_available() -> bool:
    from app.api import ocr_diff
    return bool(ocr_diff.GEMINI_API_KEY)


async def scan_photo(db: AsyncSession, group: str, image_bytes: bytes, content_type: str | None) -> tuple[ImportResult, str]:
    """Фото → предпросмотр расписания группы. Ничего не записывает. Возвращает (результат, модель)."""
    from app.api import ocr_diff
    if not ocr_diff.GEMINI_API_KEY:
        raise ImportUnavailable("Распознавание не настроено: не задан GEMINI_API_KEY. Можно загрузить готовый JSON.")
    known, teachers = await group_subject_info(db, group)
    image, mime = ocr_diff.prepare_image(image_bytes, content_type)
    raw, model = await ocr_diff.call_gemini(build_schedule_prompt(group, known), image, mime, schema=SCHEDULE_SCHEMA)
    result = normalize_import(raw, known, teachers)
    if isinstance(raw, dict) and raw.get("notes"):
        result.warnings.insert(0, f"Заметка распознавателя: {_clean(raw['notes'], 300)}")
    return result, model


def result_to_json(result: ImportResult) -> str:
    """Чистый JSON для скачивания/редактирования — его же можно загрузить обратно."""
    pairs_out = []
    for p in result.pairs:
        row = {k: v for k, v in p.items() if k not in ("uncertain", "known_subject") and v not in ("", None, [])}
        weeks = p.get("weeks") or []
        if len(weeks) == 1:
            row.pop("weeks", None)
            row["week"] = weeks[0]
        elif weeks:
            row["weeks"] = weeks
        pairs_out.append(row)
    return json.dumps({"pairs": pairs_out}, ensure_ascii=False, indent=2)
