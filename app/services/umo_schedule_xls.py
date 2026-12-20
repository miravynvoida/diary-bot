"""Парсер расписания УМО (.xls / .xlsx) → точечные date_iso-пары по существующим группам."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.core.config import FIRST_WEEK_START, PAIR_SLOTS, WEEKDAYS_RU
from app.core.groups import all_group_names, group_exists
from app.services.schedule_import import detect_soft_conflicts

_WEEK_RE = re.compile(r"(\d+)\s*недел", re.I)
_YEAR_RE = re.compile(r"(20\d{2})")
_DATE_DAY_RE = re.compile(
    r"^\s*(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\s*(?:\n|\s+)?([А-ЯA-Z]{2})?\s*$",
    re.I | re.M,
)
_TIME_RE = re.compile(r"(\d{1,2})[.:](\d{2})\s*[-–—]\s*(\d{1,2})[.:](\d{2})")
# «пр.Литература» / «лек. Математика»; не фамилии вроде «Пронина А.В.»
_LESSON_RE = re.compile(
    r"^\s*(лек|пр|лаб|сем)(?:\.\s*|\s+)(.+?)\s*$",
    re.I,
)
# В сетке СПО «ИТО» — итоговая контрольная, не ФИО преподавателя.
_ITO_RE = re.compile(r"^И\.?\s*Т\.?\s*О\.?$", re.I)
ITO_NOTE = "ИТО"
_DAY_MAP = {
    "ПН": "ПН", "ВТ": "ВТ", "СР": "СР", "ЧТ": "ЧТ", "ПТ": "ПТ", "СБ": "СБ", "ВС": "ВС",
    "ПО": "ПН", "MON": "ПН", "TUE": "ВТ", "WED": "СР", "THU": "ЧТ", "FRI": "ПТ", "SAT": "СБ",
}


def _norm_group(name: str) -> str:
    s = " ".join((name or "").replace("\xa0", " ").split())
    s = re.sub(r"\s*-\s*", "-", s)
    # «Р-26-1» / «Р  26-1» → сравниваем с реестром
    return s


def _group_key(name: str) -> str:
    return re.sub(r"[\s\-]+", "", _norm_group(name)).upper()


def match_registry_group(sheet_name: str) -> str | None:
    """Сопоставить имя листа с Group.name из реестра (нормализация пробелов/дефисов)."""
    raw = _norm_group(sheet_name)
    if group_exists(raw):
        return raw
    key = _group_key(raw)
    for g in all_group_names():
        if _group_key(g) == key:
            return g
    return None


def _hm(h: int, m: int) -> str:
    return f"{h:02d}:{m:02d}"


def _pair_from_slot(start: str, end: str) -> list[int]:
    """Один слот или сдвоенный (08:30-11:40 → пары 1+2)."""
    matches: list[int] = []
    for n, (a, b) in sorted(PAIR_SLOTS.items()):
        # точное совпадение начала
        if a == start:
            matches.append(n)
            # если конец дальше одной пары — добавить следующие, пока не покроем
            if b == end:
                return matches
    if matches:
        # сдвоенный: от первой пары пока end не достигнут
        first = matches[0]
        out = [first]
        cur_end = PAIR_SLOTS[first][1]
        for n in range(first + 1, max(PAIR_SLOTS) + 1):
            if cur_end >= end or PAIR_SLOTS[n][0] > end:
                break
            # конец слота предыдущей ≈ начало следующей (с допуском 10 мин)
            out.append(n)
            cur_end = PAIR_SLOTS[n][1]
            if cur_end == end or cur_end > end:
                break
        return out
    # фолбэк: ближайшее начало
    best = None
    best_d = 9999
    sh, sm = map(int, start.split(":"))
    start_m = sh * 60 + sm
    for n, (a, _b) in PAIR_SLOTS.items():
        ah, am = map(int, a.split(":"))
        d = abs(ah * 60 + am - start_m)
        if d < best_d:
            best_d = d
            best = n
    return [best] if best else [1]


def _parse_lesson_cell(raw: str) -> tuple[str, str]:
    s = " ".join((raw or "").replace("\xa0", " ").split())
    m = _LESSON_RE.match(s)
    if m:
        kind = m.group(1).lower().rstrip(".")
        if not kind.endswith("."):
            kind += "."
        if kind.startswith("сем"):
            kind = "пр."
        subj = m.group(2).strip()
        return kind, subj
    return "пр.", s


def _is_ito_mark(raw: str) -> bool:
    s = " ".join((raw or "").replace("\xa0", " ").split()).strip(" .")
    if not s:
        return False
    compact = s.replace(" ", "").replace(".", "")
    return compact.upper() == "ИТО" or bool(_ITO_RE.match(s))


def _apply_teacher(pairs: list[dict], teacher: str) -> None:
    for p in pairs:
        p["teacher"] = teacher


def _apply_note(pairs: list[dict], note: str) -> None:
    for p in pairs:
        prev = (p.get("replacement_note") or "").strip()
        if note and note not in prev:
            p["replacement_note"] = f"{prev}; {note}".strip("; ") if prev else note


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if v == int(v):
            return str(int(v))
        return str(v)
    return str(v).strip()


def _detect_year(sheet_rows: list[list[Any]], default: int) -> int:
    for row in sheet_rows[:20]:
        for c in row:
            s = _cell_str(c)
            m = _YEAR_RE.search(s)
            if m:
                y = int(m.group(1))
                if 2020 <= y <= 2040:
                    return y
    return default


def _detect_week_num(sheet_rows: list[list[Any]]) -> int | None:
    for row in sheet_rows[:20]:
        for c in row:
            m = _WEEK_RE.search(_cell_str(c))
            if m:
                return int(m.group(1))
    return None


@dataclass
class UmoGroupResult:
    sheet_name: str
    group_name: str | None
    matched: bool
    pairs: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class UmoParseResult:
    groups: list[UmoGroupResult] = field(default_factory=list)
    skipped_sheets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    year: int = 2026


def _iter_sheet_rows_xls(book, sheet_index: int) -> tuple[str, list[list[Any]]]:
    sh = book.sheet_by_index(sheet_index)
    rows = []
    for r in range(sh.nrows):
        rows.append([sh.cell_value(r, c) for c in range(sh.ncols)])
    return sh.name, rows


def _iter_sheet_rows_xlsx(wb) -> list[tuple[str, list[list[Any]]]]:
    out = []
    for name in wb.sheetnames:
        ws = wb[name]
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append(list(row))
        out.append((name, rows))
    return out


def _parse_sheet(sheet_name: str, rows: list[list[Any]], year: int) -> UmoGroupResult:
    matched_name = match_registry_group(sheet_name)
    result = UmoGroupResult(
        sheet_name=sheet_name,
        group_name=matched_name,
        matched=bool(matched_name),
    )
    if not matched_name:
        result.warnings.append(f"Лист «{sheet_name}» не найден в реестре групп — пропуск")
        return result

    week_num = _detect_week_num(rows) or 1
    year = _detect_year(rows, year)

    cur_date: date | None = None
    cur_day: str = ""
    pending_pairs: list[dict] = []
    pairs: list[dict] = []

    for row in rows:
        # pad
        cells = [_cell_str(c) for c in (row + [None, None, None, None])[:4]]
        c0, c1, c2, c3 = cells[0], cells[1], cells[2], cells[3]

        # teacher / ИТО на следующей строке после пары
        if pending_pairs and c2 and not c1 and not _TIME_RE.search(c1 or ""):
            # не дата и не время
            if not _DATE_DAY_RE.match(c0.replace("\n", " ") if c0 else "") and not _LESSON_RE.match(c2):
                if _is_ito_mark(c2):
                    _apply_note(pending_pairs, ITO_NOTE)
                else:
                    _apply_teacher(pending_pairs, c2)
                continue

        date_blob = c0.replace("\r\n", "\n") if c0 else ""
        dm = None
        if date_blob:
            # «14.12\nПН» или «14.12 ПН»
            first_line = date_blob.split("\n", 1)[0].strip()
            rest = date_blob[len(first_line):].strip()
            dm = _DATE_DAY_RE.match(date_blob.replace("\n", " "))
            if not dm:
                dm = _DATE_DAY_RE.match(first_line + (" " + rest if rest else ""))

        if dm:
            dd, mm = int(dm.group(1)), int(dm.group(2))
            yy = int(dm.group(3)) if dm.group(3) else year
            if yy < 100:
                yy += 2000
            try:
                cur_date = date(yy, mm, dd)
            except ValueError:
                result.warnings.append(f"Некорректная дата {dd}.{mm}.{yy} на листе {sheet_name}")
                cur_date = None
            day_code = (dm.group(4) or "").upper()
            if day_code in _DAY_MAP:
                cur_day = _DAY_MAP[day_code]
            elif cur_date:
                cur_day = WEEKDAYS_RU[cur_date.weekday()]

        tm = _TIME_RE.search(c1 or "")
        if not tm or not cur_date:
            # возможно только ФИО или метка ИТО
            if pending_pairs and c2 and not tm:
                if _is_ito_mark(c2):
                    _apply_note(pending_pairs, ITO_NOTE)
                elif not _LESSON_RE.match(c2):
                    _apply_teacher(pending_pairs, c2)
            continue

        start = _hm(int(tm.group(1)), int(tm.group(2)))
        end = _hm(int(tm.group(3)), int(tm.group(4)))
        if not c2:
            continue
        lesson_type, subject = _parse_lesson_cell(c2)
        if not subject:
            continue
        room = c3 or ""
        pair_nums = _pair_from_slot(start, end)
        created: list[dict] = []
        for pn in pair_nums:
            slot_a, slot_b = PAIR_SLOTS.get(pn, (start, end))
            row_p = {
                "date_iso": cur_date.isoformat(),
                "day": cur_day or WEEKDAYS_RU[cur_date.weekday()],
                "pair_number": pn,
                "start_time": slot_a if len(pair_nums) > 1 else start,
                "end_time": slot_b if len(pair_nums) > 1 else end,
                "lesson_type": lesson_type,
                "subject_name": subject,
                "teacher": "",
                "room": room,
                "week_num": week_num,
                "replacement_note": "",
            }
            pairs.append(row_p)
            created.append(row_p)
        pending_pairs = created

    # soft conflicts within group
    conflict_pairs = [
        {
            "day": p["date_iso"],
            "pair_number": p["pair_number"],
            "subject_name": p["subject_name"],
            "room": p.get("room"),
            "teacher": p.get("teacher"),
            "weeks": [p.get("week_num")],
        }
        for p in pairs
    ]
    # same-slot two subjects
    by_slot: dict[tuple, list[str]] = {}
    for p in pairs:
        key = (p["date_iso"], p["pair_number"])
        by_slot.setdefault(key, []).append(p["subject_name"])
    for (d, n), subjects in by_slot.items():
        if len(subjects) > 1:
            result.warnings.append(
                f"{matched_name}: два предмета в {d}, {n} пара — {', '.join(subjects)}"
            )
    result.warnings.extend(detect_soft_conflicts(conflict_pairs, group_name=matched_name))
    result.pairs = pairs
    return result


def parse_umo_bytes(data: bytes, filename: str = "") -> UmoParseResult:
    """Разобрать .xls/.xlsx УМО. Неизвестные листы → skipped + warning."""
    name = (filename or "").lower()
    default_year = FIRST_WEEK_START.year if FIRST_WEEK_START else date.today().year
    out = UmoParseResult(year=default_year)
    sheets: list[tuple[str, list[list[Any]]]] = []

    if name.endswith(".xlsx") or data[:2] == b"PK":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            sheets = _iter_sheet_rows_xlsx(wb)
        finally:
            wb.close()
    else:
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        for i in range(book.nsheets):
            sheets.append(_iter_sheet_rows_xls(book, i))

    # year from first sheet header
    if sheets:
        out.year = _detect_year(sheets[0][1], default_year)

    all_batch_pairs: list[dict] = []
    for sheet_name, rows in sheets:
        # служебные листы
        low = sheet_name.strip().lower()
        if low in ("", "лист1", "sheet1") or "утвержд" in low:
            out.skipped_sheets.append(sheet_name)
            continue
        gr = _parse_sheet(sheet_name, rows, out.year)
        if not gr.matched:
            out.skipped_sheets.append(sheet_name)
            out.warnings.extend(gr.warnings)
            continue
        out.groups.append(gr)
        out.warnings.extend(gr.warnings)
        for p in gr.pairs:
            all_batch_pairs.append({
                "day": p["date_iso"],
                "pair_number": p["pair_number"],
                "subject_name": f"{gr.group_name}:{p['subject_name']}",
                "room": p.get("room"),
                "teacher": p.get("teacher"),
                "weeks": [p.get("week_num")],
            })

    # cross-group soft conflicts (room/teacher)
    out.warnings.extend(detect_soft_conflicts(all_batch_pairs))
    return out


async def apply_umo_import(
    db,
    groups_payload: list[dict],
    *,
    replace: bool = True,
) -> list[dict]:
    """Записать date_iso-пары. replace — удалить пары на затронутых датах в группе."""
    from sqlalchemy import delete, select
    from app.models.models import ScheduleItem

    results = []
    for g in groups_payload:
        group = g.get("group_name") or g.get("group")
        pairs = g.get("pairs") or []
        if not group or not group_exists(group):
            results.append({"group": group or "?", "created": 0, "deleted": 0, "error": "unknown group"})
            continue
        dates = sorted({p.get("date_iso") for p in pairs if p.get("date_iso")})
        deleted = 0
        if replace and dates:
            res = await db.execute(
                delete(ScheduleItem).where(
                    ScheduleItem.group_name == group,
                    ScheduleItem.date_iso.in_(dates),
                )
            )
            deleted = res.rowcount or 0
        created = 0
        for p in pairs:
            date_iso = p.get("date_iso")
            if not date_iso:
                continue
            pn = int(p.get("pair_number") or 0)
            if pn not in PAIR_SLOTS:
                continue
            slot_a, slot_b = PAIR_SLOTS[pn]
            week_num = int(p.get("week_num") or 1)
            db.add(ScheduleItem(
                group_name=group,
                week_num=week_num,
                day=p.get("day") or "",
                date_iso=date_iso,
                pair_number=pn,
                start_time=p.get("start_time") or slot_a,
                end_time=p.get("end_time") or slot_b,
                lesson_type=p.get("lesson_type") or "пр.",
                subject_name=(p.get("subject_name") or "")[:100],
                teacher=(p.get("teacher") or "")[:100],
                room=(p.get("room") or "")[:30],
                status="normal",
                replacement_note=((p.get("replacement_note") or "").strip()[:255] or None),
            ))
            created += 1
        results.append({"group": group, "created": created, "deleted": deleted})
    await db.commit()
    return results
