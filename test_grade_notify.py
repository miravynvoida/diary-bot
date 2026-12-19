"""Мгновенные уведомления об оценках (notification_mode=instant).
Запуск: python test_grade_notify.py"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_GRADE_NOTIFY"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import tempfile

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/grade_notify.db"
cfg.IS_POSTGRES = False

import asyncio

from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import Grade, Lesson, Subject, User
from app.services import grade_notify


async def _setup():
    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        instant = User(full_name="Инстант Тест", fio_norm="инстант тест", group_name="Р 26-1", role="student",
                       tg_id=910001, notification_mode="instant", code="INST01")
        batch = User(full_name="Батч Тест", fio_norm="батч тест", group_name="Р 26-1", role="student",
                     tg_id=910002, notification_mode="batch_3h", code="BATC01")
        off = User(full_name="Офф Тест", fio_norm="офф тест", group_name="Р 26-1", role="student",
                   tg_id=910003, notification_mode="off", code="OFFF01")
        subj = Subject(name="Математика", group_name="Р 26-1")
        s.add_all([instant, batch, off, subj])
        await s.flush()
        lesson = Lesson(subject_id=subj.id, group_name="Р 26-1", date_str="19.12", lesson_type="Практика", topic="t")
        s.add(lesson)
        await s.flush()
        for st, val in ((instant, "5"), (batch, "4"), (off, "3")):
            s.add(Grade(student_id=st.id, lesson_id=lesson.id, value=val, is_notified=False))
        await s.commit()
        return instant.id, batch.id, off.id, lesson.id


async def main():
    instant_id, batch_id, off_id, lesson_id = await _setup()
    sent: list[tuple[int, str]] = []

    async def fake_notify(user, text, **_kw):
        sent.append((user.id, text))
        return ["telegram"]

    orig = grade_notify.notify_user
    grade_notify.notify_user = fake_notify  # type: ignore[assignment]
    try:
        n = await grade_notify.flush_pending_grade_notifications()
    finally:
        grade_notify.notify_user = orig  # type: ignore[assignment]

    assert n == 1, n
    assert len(sent) == 1 and sent[0][0] == instant_id
    assert "5" in sent[0][1]

    async with AsyncSessionLocal() as s:
        grades = {
            g.student_id: g
            for g in (await s.execute(select(Grade).where(Grade.lesson_id == lesson_id))).scalars().all()
        }
        assert grades[instant_id].is_notified is True
        assert grades[batch_id].is_notified is False, "сводка 3ч не должна забирать instant-flush"
        assert grades[off_id].is_notified is True, "выключенные уведомления не копятся"

    print("ok")


if __name__ == "__main__":
    asyncio.run(main())
