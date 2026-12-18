"""Пресеты тем писем по каналам почты."""
from __future__ import annotations

# (id, label, category|None) — category только для канала starosta
SUBJECT_PRESETS: dict[str, list[tuple[str, str, str | None]]] = {
    "starosta": [
        ("grades", "Оценки и журнал", "grades"),
        ("schedule", "Расписание", "schedule"),
        ("attendance", "Посещаемость", "other"),
        ("homework", "Домашние задания", "other"),
        ("other", "Другое", "other"),
    ],
    "admin": [
        ("docs", "Справки и документы", None),
        ("transfer", "Перевод / отчисление", None),
        ("scholarship", "Стипендия", None),
        ("other", "Другое", None),
    ],
    "teacher": [
        ("grade", "Вопрос по оценке", None),
        ("hw", "Вопрос по ДЗ", None),
        ("consult", "Консультация", None),
        ("other", "Другое", None),
    ],
    "tech": [
        ("login", "Не могу войти", None),
        ("bug", "Ошибка в дневнике", None),
        ("bot", "Проблема с ботом", None),
        ("other", "Другое", None),
    ],
    "student": [
        ("notice", "Уведомление", None),
        ("grades", "По оценкам", None),
        ("attendance", "По посещаемости", None),
        ("other", "Другое", None),
    ],
}


def presets_for(channel: str) -> list[dict]:
    ch = "starosta" if channel == "group" else channel
    rows = SUBJECT_PRESETS.get(ch) or SUBJECT_PRESETS["starosta"]
    return [{"id": i, "label": lab, "category": cat} for i, lab, cat in rows]


def resolve_subject(channel: str, subject_id: str | None, custom: str | None) -> tuple[str, str | None]:
    """Вернуть (subject_text, category_or_None)."""
    ch = "starosta" if channel == "group" else channel
    rows = SUBJECT_PRESETS.get(ch) or SUBJECT_PRESETS["starosta"]
    by_id = {i: (lab, cat) for i, lab, cat in rows}
    sid = (subject_id or "").strip()
    if sid and sid != "other" and sid in by_id:
        lab, cat = by_id[sid]
        return lab, cat
    text = (custom or "").strip()
    if not text and sid == "other":
        text = "Другое"
    if not text:
        text = "Без темы"
    cat = by_id.get("other", (None, "other"))[1] if ch == "starosta" else None
    return text[:150], cat
