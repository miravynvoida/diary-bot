"""Unit smoke for UMO xls parser (fragment Р 26-1)."""
from pathlib import Path

from app.core.groups import StreamInfo, registry
from app.services.umo_schedule_xls import parse_umo_bytes, match_registry_group, _pair_from_slot


def test_match_group_normalize():
    registry.set_streams([StreamInfo(1, "t", "all", ("Р 26-1", "Р 26-2"))])
    assert match_registry_group("Р 26-1") == "Р 26-1"
    assert match_registry_group("Р-26-1") == "Р 26-1"
    assert match_registry_group("РП 26-1") is None


def test_double_slot():
    assert _pair_from_slot("08:30", "11:40") == [1, 2]
    assert _pair_from_slot("08:30", "10:00") == [1]


def test_parse_spo_sample():
    registry.set_streams([StreamInfo(1, "t", "all", ("Р 26-1", "Р 26-2"))])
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
    assert first["date_iso"] == "2026-12-14"
    assert first["pair_number"] == 1
    assert "Русский" in first["subject_name"] or first["subject_name"]
    assert first["teacher"]
    # unknown sheets skipped
    assert any("РП" in s or "ОИБ" in s for s in result.skipped_sheets)


if __name__ == "__main__":
    test_match_group_normalize()
    test_double_slot()
    test_parse_spo_sample()
    print("ok")
