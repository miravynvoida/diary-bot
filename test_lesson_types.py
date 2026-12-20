"""Синонимы типов журнала: пр. == Практика, лек. == Лекция, лаб. == Лабораторная."""
from app.services.lesson_types import normalize_journal_lesson_type, same_journal_lesson_type


def test_practice_aliases():
    for raw in ("пр.", "пр", "Практика", "практика", " ПР. "):
        assert normalize_journal_lesson_type(raw) == "Практика"
    assert same_journal_lesson_type("пр.", "Практика")


def test_lecture_and_lab_aliases():
    assert normalize_journal_lesson_type("лек.") == "Лекция"
    assert normalize_journal_lesson_type("Лекция") == "Лекция"
    assert normalize_journal_lesson_type("лаб.") == "Лабораторная"
    assert normalize_journal_lesson_type("Лабораторная") == "Лабораторная"
    assert not same_journal_lesson_type("лек.", "пр.")


def test_other_types_kept():
    assert normalize_journal_lesson_type("Контрольная") == "Контрольная"
    assert normalize_journal_lesson_type("Тетрадь") == "Тетрадь"
    assert normalize_journal_lesson_type("") == "Практика"


if __name__ == "__main__":
    test_practice_aliases()
    test_lecture_and_lab_aliases()
    test_other_types_kept()
    print("ok")
