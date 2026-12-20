"""Unit smoke for UMO xls parser (fragment Р 26-1)."""
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook

from app.core.groups import StreamInfo, registry
from app.services.umo_schedule_xls import (
    parse_umo_bytes,
    match_registry_group,
    _pair_from_slot,
    _is_ito_mark,
    _parse_lesson_cell,
)


def test_match_group_normalize():
    registry.set_streams([StreamInfo(1, "t", "all", ("Р 26-1", "Р 26-2"))])
    assert match_registry_group("Р 26-1") == "Р 26-1"
    assert match_registry_group("Р-26-1") == "Р 26-1"
    assert match_registry_group("РП 26-1") is None


def test_double_slot():
    assert _pair_from_slot("08:30", "11:40") == [1, 2]
    assert _pair_from_slot("08:30", "10:00") == [1]


def test_lesson_prefix_not_surname():
    assert _parse_lesson_cell("пр.Литература") == ("пр.", "Литература")
    assert _parse_lesson_cell("лек. Математика") == ("лек.", "Математика")
    kind, subj = _parse_lesson_cell("Пронина А.В.")
    assert subj == "Пронина А.В."


def test_ito_mark():
    assert _is_ito_mark("ИТО")
    assert _is_ito_mark(" ито ")
    assert _is_ito_mark("И.Т.О.")
    assert not _is_ito_mark("Иванова Т.А.")
    assert not _is_ito_mark("Итого")


def _xlsx_bytes(rows: list[list[str]], sheet: str = "Р 26-1") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_ito_is_comment_not_teacher():
    registry.set_streams([StreamInfo(1, "t", "all", ("Р 26-1", "Р 26-2"))])
    data = _xlsx_bytes([
        ["", "", "Расписание занятий", "17 неделя"],
        ["Дни", "Часы", "Р 26-1", ""],
        ["21.12\nПН", "13.50-15.20", "пр.Литература", "417"],
        ["", "", "ИТО", ""],
        ["", "", "Пронина А.В.", ""],
        ["22.12\nВТ", "08.30-10.00", "пр.Физика", "417"],
        ["", "", "Апарин Л.А.", ""],
        ["25.12\nПТ", "08.30-11.40", "пр.Математика", "412"],
        ["", "", "ИТО", ""],
        ["", "", "Панина Т.Н.", ""],
    ])
    result = parse_umo_bytes(data, "week.xlsx")
    g = {x.group_name: x for x in result.groups}["Р 26-1"]
    lit = [p for p in g.pairs if p["subject_name"] == "Литература"][0]
    assert lit["teacher"] == "Пронина А.В."
    assert lit["replacement_note"] == "ИТО"
    phys = [p for p in g.pairs if p["subject_name"] == "Физика"][0]
    assert phys["teacher"] == "Апарин Л.А."
    assert not phys.get("replacement_note")
    math = [p for p in g.pairs if p["subject_name"] == "Математика"]
    assert {p["pair_number"] for p in math} == {1, 2}
    assert all(p["teacher"] == "Панина Т.Н." and p["replacement_note"] == "ИТО" for p in math)


def test_parse_spo_sample():
    registry.set_streams([StreamInfo(1, "t", "all", ("Р 26-1", "Р 26-2"))])
    path = Path(r"C:\Users\mirav\Downloads\Telegram Desktop\17н СПО с 2112.xls")
    if not path.exists():
        path = Path(r"C:\Users\mirav\Downloads\Telegram Desktop\16н СПО с 1412.xls")
    if not path.exists():
        return  # skip without sample file
    result = parse_umo_bytes(path.read_bytes(), path.name)
    assert result.year == 2026
    by = {g.group_name: g for g in result.groups}
    assert "Р 26-1" in by
    g = by["Р 26-1"]
    assert len(g.pairs) >= 10
    first = g.pairs[0]
    assert first["subject_name"]
    assert first["teacher"]
    assert first["teacher"] != "ИТО"
    ito = [p for p in g.pairs if (p.get("replacement_note") or "") == "ИТО"]
    if path.name.startswith("17н"):
        assert first["date_iso"] == "2026-12-21"
        assert first["pair_number"] == 2
        assert ito
        assert all(p["teacher"] and p["teacher"] != "ИТО" for p in g.pairs)
        lit = [p for p in g.pairs if "Литература" in p["subject_name"] and p["date_iso"] == "2026-12-21"]
        assert lit and lit[0]["teacher"] == "Пронина А.В." and lit[0]["replacement_note"] == "ИТО"
    else:
        assert first["date_iso"] == "2026-12-14"
        assert first["pair_number"] == 1
    # unknown sheets skipped
    assert any("РП" in s or "ОИБ" in s for s in result.skipped_sheets)


if __name__ == "__main__":
    test_match_group_normalize()
    test_double_slot()
    test_lesson_prefix_not_surname()
    test_ito_mark()
    test_ito_is_comment_not_teacher()
    test_parse_spo_sample()
    print("ok")
