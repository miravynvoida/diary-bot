"""Почта: изоляция каналов tech/group/teacher.
Запуск: python3 test_mail.py
"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_MAIL"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["OWNER_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from urllib.parse import urlencode

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/mail_test.db"
cfg.IS_POSTGRES = False
cfg.OWNER_IDS = [8411029132]

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import User
from app.api.student import router as student_router
from app.api.tickets import router as tickets_router
from app.api.admin import router as admin_router
from app.api.groups import router as groups_router

ADMIN = 8411029132
STUD = 730000001
STAR = 730000002
TEACH = 730000003
OTHER = 730000004


def sign(user_id: int) -> dict:
    data = {
        "auth_date": str(int(time.time())),
        "query_id": "AAA",
        "user": json.dumps({"id": user_id}, separators=(",", ":")),
    }
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", cfg.BOT_TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return {"X-Tg-Init-Data": urlencode(data)}


async def main():
    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        studs = (
            await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student"))
        ).scalars().all()
        while len(studs) < 2:
            n = len(studs) + 1
            u = User(
                full_name=f"Почта Студент {n}",
                fio_norm=f"почта студент {n}",
                group_name="Р 26-1",
                role="student",
                code=f"MLST0{n}",
            )
            s.add(u)
            await s.flush()
            studs.append(u)
        studs[0].tg_id = STUD
        studs[1].tg_id, studs[1].role = STAR, "starosta"
        teach = User(
            full_name="Лекторов Лев",
            fio_norm="лекторов лев",
            group_name="all",
            role="teacher",
            tg_id=TEACH,
            code="MLT001",
        )
        other = User(
            full_name="Чужой Препод",
            fio_norm="чужой препод",
            group_name="all",
            role="teacher",
            tg_id=OTHER,
            code="MLT002",
        )
        s.add_all([teach, other])
        await s.commit()
        teach_id = teach.id
        other_id = other.id

    app = FastAPI()
    for r in (student_router, tickets_router, admin_router, groups_router):
        app.include_router(r)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        stud, star, teach_h, other_h, adm = sign(STUD), sign(STAR), sign(TEACH), sign(OTHER), sign(ADMIN)

        # recipients
        r = await c.get("/api/tickets/recipients", headers=stud)
        assert r.status_code == 200 and len(r.json()["teachers"]) >= 2, r.text

        # tech → только owner
        r = await c.post(
            "/api/tickets",
            json={"channel": "tech", "subject": "Баг", "message": "не грузится"},
            headers=stud,
        )
        assert r.status_code == 200, r.text
        tech_id = r.json()["id"]

        assert any(t["id"] == tech_id for t in (await c.get("/api/tickets", headers=adm)).json()["tickets"])
        assert not any(t["id"] == tech_id for t in (await c.get("/api/tickets", headers=star)).json()["tickets"])
        assert not any(t["id"] == tech_id for t in (await c.get("/api/tickets", headers=teach_h)).json()["tickets"])
        assert any(t["id"] == tech_id for t in (await c.get("/api/tickets", headers=stud)).json()["tickets"])

        # group → староста видит
        r = await c.post(
            "/api/tickets",
            json={"channel": "group", "category": "grades", "subject": "Оценка", "message": "спор"},
            headers=stud,
        )
        assert r.status_code == 200, r.text
        group_id = r.json()["id"]
        assert any(t["id"] == group_id for t in (await c.get("/api/tickets", headers=star)).json()["tickets"])
        assert not any(t["id"] == group_id for t in (await c.get("/api/tickets", headers=teach_h)).json()["tickets"])

        # teacher multi — только выбранный
        r = await c.post(
            "/api/tickets",
            json={
                "channel": "teacher",
                "subject": "Вопрос по лекции",
                "message": "когда консультация?",
                "teacher_ids": [teach_id],
            },
            headers=stud,
        )
        assert r.status_code == 200, r.text
        mail_id = r.json()["id"]
        assert any(t["id"] == mail_id for t in (await c.get("/api/tickets", headers=teach_h)).json()["tickets"])
        assert not any(t["id"] == mail_id for t in (await c.get("/api/tickets", headers=other_h)).json()["tickets"])
        assert not any(t["id"] == mail_id for t in (await c.get("/api/tickets", headers=star)).json()["tickets"])
        # owner видит
        assert any(t["id"] == mail_id for t in (await c.get("/api/tickets", headers=adm)).json()["tickets"])

        # teacher отвечает
        r = await c.post(f"/api/tickets/{mail_id}/reply", json={"text": "В пятницу"}, headers=teach_h)
        assert r.status_code == 200, r.text

    print("✅ Mail channels isolation — OK")


asyncio.run(main())
