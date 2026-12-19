"""Справочник дисциплин и копирование шаблона потока в группу.
Запуск: python test_structure.py"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_STRUCTURE"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import tempfile

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/structure_test.db"
cfg.IS_POSTGRES = False

import asyncio

from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import Group, Stream, Subject, User
from app.services.structure import (
    ensure_group_subject_copies,
    prefer_group_subjects,
    seed_catalog_from_subjects,
    sync_stream_templates_to_groups,
    upsert_scope_subjects,
)


async def main():
    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        stream = (await s.execute(select(Stream).order_by(Stream.id))).scalars().first()
        teacher = User(full_name="Препод Тест", fio_norm="препод тест", group_name=stream.shared_tag,
                       role="teacher", code="TCH001")
        s.add(teacher)
        await s.flush()
        await upsert_scope_subjects(s, stream.shared_tag, [
            {"name": "Физика", "teacher_user_id": teacher.id},
        ])
        g = Group(name="Р 26-T", stream_id=stream.id)
        s.add(g)
        await s.flush()
        await load_registry(s)
        copied = await ensure_group_subject_copies(s, "Р 26-T")
        assert copied == 1, copied
        own = (await s.execute(select(Subject).where(Subject.group_name == "Р 26-T"))).scalars().all()
        assert len(own) == 1 and own[0].name == "Физика"
        assert own[0].teacher_user_id == teacher.id
        mixed = (await s.execute(select(Subject))).scalars().all()
        visible = prefer_group_subjects(list(mixed), "Р 26-T")
        names = [(x.group_name, x.name) for x in visible if x.name == "Физика"]
        assert ("Р 26-T", "Физика") in names
        assert (stream.shared_tag, "Физика") not in names
        own[0].teacher_user_id = None
        own[0].teacher = ""
        await sync_stream_templates_to_groups(
            s, stream, previous={"физика": ("Препод Тест", teacher.id)},
        )
        await s.refresh(own[0])
        # группа уже сменила преподавателя на пусто — шаблон потока её не перетирает? 
        # empty teacher считается «ещё не назначали», поэтому шаблон применится.
        await seed_catalog_from_subjects(s)
        await s.commit()
    print("ok")


if __name__ == "__main__":
    asyncio.run(main())
