"""Бета-режим (BETA_TEST): доступ, сдвиг часов, демо-данные и их удаление, тестовые действия.
Запуск: python3 test_beta.py"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_BETA"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["BETA_TEST"] = "on"
os.environ["BETA_TESTERS"] = "730000002"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from datetime import timedelta
from urllib.parse import urlencode

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/beta_test.db"
cfg.IS_POSTGRES = False

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, func

from app.core import beta as core_beta
from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import User, Homework, Announcement, Grade, Lesson, ScheduleItem
from app.services import beta as svc
from app.services import schedule_utils as su
from app.api.student import router as student_router
from app.api.beta import router as beta_router

ADMIN, TESTER, STUDENT = 8411029132, 730000002, 730000001


def sign(user_id: int) -> dict:
    data = {"auth_date": str(int(time.time())), "query_id": "AAA",
            "user": json.dumps({"id": user_id}, separators=(",", ":"))}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", cfg.BOT_TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return {"X-Tg-Init-Data": urlencode(data)}


async def main():
    sent: list[tuple[int, str]] = []

    async def fake_send(tg_id, text, **kw):
        sent.append((tg_id, text))
    svc._send = fake_send  # type: ignore[assignment]
    from app.bot.loader import bot

    async def _noop(*a, **k):
        return None
    bot.send_message = _noop  # type: ignore[assignment]

    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        studs = (await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student"))).scalars().all()
        while len(studs) < 2:
            n = len(studs) + 1
            u = User(
                full_name=f"Бета Студент {n}",
                fio_norm=f"бета студент {n}",
                group_name="Р 26-1",
                role="student",
                code=f"BTST0{n}",
            )
            s.add(u)
            await s.flush()
            studs.append(u)
        studs[0].tg_id = STUDENT
        studs[1].tg_id = TESTER
        await s.commit()
        await svc.load_clock(s)

    app = FastAPI()
    app.include_router(student_router)
    app.include_router(beta_router)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        adm, tst, stu = sign(ADMIN), sign(TESTER), sign(STUDENT)

        # --- доступ: студент не видит панель (404, а не 403), тестировщик и админ — видят ---
        assert (await c.get("/api/beta/state", headers=stu)).status_code == 404
        assert (await c.post("/api/beta/seed", json={}, headers=stu)).status_code == 404
        assert (await c.get("/api/beta/state")).status_code == 401
        me = (await c.get("/api/me", headers=stu)).json()
        assert me["beta"] == {"enabled": True, "tester": False}, me.get("beta")
        assert (await c.get("/api/me", headers=tst)).json()["beta"]["tester"] is True
        assert (await c.get("/api/me", headers=adm)).json()["beta"]["tester"] is True

        st = (await c.get("/api/beta/state", headers=tst)).json()
        assert st["clock"]["shifted"] is False and st["group"] == "Р 26-1" and "run_tick" in st["actions"], st

        # --- сдвиг часов ---
        real = su.now()
        clk = (await c.post("/api/beta/clock", json={"shift_minutes": 1440}, headers=tst)).json()["clock"]
        assert clk["shifted"] and abs(clk["offset_minutes"] - 1440) <= 1, clk
        assert (su.now() - real) > timedelta(hours=23), "su.now() должен учитывать сдвиг"
        clk = (await c.post("/api/beta/clock", json={"today_at": "0730"}, headers=tst)).json()["clock"]
        assert clk["now"].endswith("07:30") or "07:30" in clk["now"], clk
        bad = await c.post("/api/beta/clock", json={"shift_minutes": 10**7}, headers=tst)
        assert bad.status_code == 400, "слишком большой сдвиг должен отклоняться"
        # сдвиг переживает «рестарт» (хранится в БД)
        saved = core_beta.clock_offset_seconds()
        core_beta.set_clock_offset_seconds(0)
        async with AsyncSessionLocal() as s:
            await svc.load_clock(s)
        assert core_beta.clock_offset_seconds() == saved and saved != 0, "сдвиг должен восстановиться из БД"
        clk = (await c.post("/api/beta/clock", json={"reset": True}, headers=tst)).json()["clock"]
        assert clk["shifted"] is False and core_beta.clock_offset_seconds() == 0
        assert abs((su.now() - real).total_seconds()) < 60

        # --- демо-данные: создаются только в группе тестировщика, повтор не дублирует, purge чистит ---
        r = await c.post("/api/beta/seed", json={}, headers=tst)
        assert r.status_code == 200, r.text
        demo = r.json()["demo"]
        assert demo["homework"] == 3 and demo["announcements"] == 2 and demo["schedule"] == 6 and demo["lessons"] == 2, demo
        await c.post("/api/beta/seed", json={}, headers=tst)
        st = (await c.get("/api/beta/state", headers=tst)).json()
        assert st["demo"]["homework"] == 3, "повторный seed не должен дублировать"
        assert len(st["today_lessons"]) == 3 and st["today_lessons"][0]["subject"].startswith("[BETA]"), st["today_lessons"]
        # чужая группа недоступна студенту/старосте — а у тестировщика-студента это 403 (resolve_scope)
        other = await c.post("/api/beta/seed", json={"group": "Р 26-2"}, headers=tst)
        assert other.status_code in (400, 403), other.status_code

        # --- действия ---
        for action in ("poll_me", "push_pair_me", "push_tomorrow_me", "push_hw_me"):
            sent.clear()
            r = (await c.post("/api/beta/action", json={"action": action}, headers=tst)).json()
            assert r["ok"] and r["message"], (action, r)
        assert (await c.post("/api/beta/action", json={"action": "rm_rf"}, headers=tst)).status_code == 400
        r = (await c.post("/api/beta/action", json={"action": "run_tick"}, headers=tst)).json()
        assert r["ok"], r
        assert (await c.post("/api/beta/action", json={"action": "reset_dedup"}, headers=tst)).status_code == 200
        assert (await c.post("/api/beta/action", json={"action": "reset_my_attendance"}, headers=tst)).status_code == 200

        # --- purge: демо ушло, реальные данные не тронуты ---
        async with AsyncSessionLocal() as s:
            real_hw = Homework(subject_id=(await s.execute(select(Homework.subject_id).limit(1))).scalar() or 1,
                               group_name="Р 26-1", title="Настоящее ДЗ", task_text="x")
            from app.models.models import Subject
            subj = (await s.execute(select(Subject).limit(1))).scalars().first()
            real_hw.subject_id = subj.id
            s.add(real_hw)
            await s.commit()
        r = (await c.post("/api/beta/purge", headers=tst)).json()
        assert r["deleted"]["homework"] == 3, r
        async with AsyncSessionLocal() as s:
            titles = [t for (t,) in (await s.execute(select(Homework.title))).all()]
            assert "Настоящее ДЗ" in titles and not any(t.startswith("[BETA]") for t in titles), titles
            for model, col in ((Announcement, Announcement.title), (Lesson, Lesson.topic),
                               (ScheduleItem, ScheduleItem.subject_name)):
                assert (await s.execute(select(func.count()).select_from(model).where(col.like("[BETA]%")))).scalar() == 0
            assert (await s.execute(select(func.count()).select_from(Grade).where(Grade.comment == "[BETA]"))).scalar() == 0

        # --- «войти как»: /api/me отдаёт target, бета-API и tester остаются у настоящего ---
        async with AsyncSessionLocal() as s:
            stud = (await s.execute(select(User).where(User.tg_id == STUDENT))).scalar_one()
            tester = (await s.execute(select(User).where(User.tg_id == TESTER))).scalar_one()
            stud_id, tester_id = stud.id, tester.id
        people = (await c.get("/api/beta/people", headers=tst)).json()
        assert any(p["id"] == stud_id for p in people["people"])
        r = await c.post("/api/beta/as", json={"user_id": stud_id}, headers=tst)
        assert r.status_code == 200 and r.json()["as_user"]["id"] == stud_id, r.text
        me = (await c.get("/api/me", headers=tst)).json()
        assert me["id"] == stud_id and me["role"] == "student", me
        assert me["beta"]["tester"] is True and me["beta"]["as_user"]["id"] == stud_id, me["beta"]
        # бета-панель всё ещё доступна настоящему тестировщику
        assert (await c.get("/api/beta/state", headers=tst)).status_code == 200
        # студент без BETA_TESTERS не может «войти как»
        assert (await c.post("/api/beta/as", json={"user_id": tester_id}, headers=stu)).status_code == 404
        assert (await c.post("/api/beta/as", json={"user_id": None}, headers=tst)).status_code == 200
        me = (await c.get("/api/me", headers=tst)).json()
        assert me["id"] == tester_id and "as_user" not in me["beta"], me.get("beta")

    print("✅ Бета-режим: доступ, часы, демо, действия, purge, «войти как» — OK")


asyncio.run(main())
