"""Campus tools: изоляция free/search/materials между потоками.
Запуск: python3 test_campus.py
"""
import os
import sys

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_CAMPUS"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["CAMPUS_ROOMS"] = "A-101,A-102,B-201"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from urllib.parse import urlencode

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/campus_test.db"
cfg.IS_POSTGRES = False
cfg.CAMPUS_ROOMS = ["A-101", "A-102", "B-201"]

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry, stream_id_of
from app.core.seed_data import seed_initial_data
from app.models.models import User, Subject, ScheduleItem, SubjectMaterial
from app.api.student import router as student_router
from app.api.materials import router as materials_router
from app.api.admin import router as admin_router
from app.api.groups import router as groups_router
from app.api.campus import router as campus_router
from app.services import campus_schedule as campus
from app.services import schedule_utils as su

ADMIN = 8411029132
A_STUD, A_TEACH = 720000001, 720000002
B_STUD, B_TEACH = 720000011, 720000012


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
        if not studs:
            u = User(
                full_name="Кампус Студент А",
                fio_norm="кампус студент а",
                group_name="Р 26-1",
                role="student",
                code="CAST01",
            )
            s.add(u)
            await s.flush()
            studs = [u]
        studs[0].tg_id = A_STUD
        t_a = User(
            full_name="Смирнов Алексей",
            fio_norm="смирнов алексей",
            group_name="all",
            role="teacher",
            tg_id=A_TEACH,
            code="TCA001",
        )
        s.add(t_a)
        await s.commit()

    app = FastAPI()
    for r in (student_router, materials_router, admin_router, groups_router, campus_router):
        app.include_router(r)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        adm = sign(ADMIN)

        r = await c.post("/api/admin/streams", json={"name": "Кампус-поток Б"}, headers=adm)
        assert r.status_code == 200, r.text
        stream = r.json()["stream"]
        tag = stream["shared_tag"]
        sid_b = stream["id"]

        assert (await c.post("/api/admin/groups", json={"name": "К 1", "stream_id": sid_b}, headers=adm)).status_code == 200
        assert (await c.post("/api/admin/groups", json={"name": "К 2", "stream_id": sid_b}, headers=adm)).status_code == 200
        r = await c.post("/api/admin/groups/К 1/students/bulk", json={"names": ["Кузнецов Кирилл"]}, headers=adm)
        assert r.status_code == 200, r.text

        async with AsyncSessionLocal() as s:
            await load_registry(s)
            b1 = (await s.execute(select(User).where(User.group_name == "К 1"))).scalars().first()
            b1.tg_id = B_STUD
            t_b = User(
                full_name="Орлова Ольга",
                fio_norm="орлова ольга",
                group_name=tag,
                role="teacher",
                tg_id=B_TEACH,
                code="TCB001",
            )
            s.add(t_b)
            # расписание потока А (Р 26-1) и Б (К 1) на одну дату
            day = "2026-11-23"  # понедельник
            s.add(
                ScheduleItem(
                    group_name="Р 26-1",
                    week_num=1,
                    day="ПН",
                    date_iso=day,
                    pair_number=1,
                    subject_name="Математика",
                    teacher="Смирнов А.И.",
                    room="A-101",
                )
            )
            s.add(
                ScheduleItem(
                    group_name="К 1",
                    week_num=1,
                    day="ПН",
                    date_iso=day,
                    pair_number=1,
                    subject_name="Физика Б",
                    teacher="Орлова О.В.",
                    room="A-101",
                )
            )
            s.add(
                ScheduleItem(
                    group_name="К 1",
                    week_num=1,
                    day="ПН",
                    date_iso=day,
                    pair_number=2,
                    subject_name="Физика Б",
                    teacher="Орлова О.В.",
                    room="B-201",
                )
            )
            # предмет для библиотеки потока Б
            subj = Subject(name="Физика Б", emoji="⚛️", group_name=tag)
            s.add(subj)
            await s.flush()
            s.add(
                SubjectMaterial(
                    subject_id=subj.id,
                    title="Секретный конспект Б",
                    description="только поток Б",
                    group_name=tag,
                    uploaded_by=t_b.id,
                )
            )
            await s.commit()
            subj_b_id = subj.id

        a_stud, a_teach = sign(A_STUD), sign(A_TEACH)
        b_stud, b_teach = sign(B_STUD), sign(B_TEACH)

        # --- free rooms: чужой поток недоступен ---
        r = await c.get("/api/campus/rooms/free", params={"date": day, "pair": 1, "group": "К 1"}, headers=a_teach)
        assert r.status_code == 403, r.text

        r = await c.get("/api/campus/rooms/free", params={"date": day, "pair": 1}, headers=b_teach)
        assert r.status_code == 200, r.text
        free_b = r.json()
        assert "A-101" in [o["room"] for o in free_b["occupied"]], free_b
        assert "A-101" not in free_b["free"]
        assert "text" in free_b and "Свободн" in free_b["text"]

        # поток А: A-101 занята у Р 26-1, но A-102 свободна
        r = await c.get("/api/campus/rooms/free", params={"date": day, "pair": 1, "group": "Р 26-1"}, headers=a_teach)
        assert r.status_code == 200, r.text
        free_a = r.json()
        assert "A-101" not in free_a["free"]
        assert "A-102" in free_a["free"]

        # студент потока А не видит пары преподавателя потока Б
        day_d = su.parse_iso(day)
        search_week = max(1, (day_d - su.week_bounds(1)[0]).days // 7 + 1)
        r = await c.get("/api/campus/teachers/search", params={"q": "Орлова", "week": search_week}, headers=a_stud)
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 0, r.text

        r = await c.get("/api/campus/teachers/search", params={"q": "Орлова", "week": search_week}, headers=b_stud)
        assert r.status_code == 200 and r.json()["count"] >= 1, r.text
        assert all(i["group_name"] in ("К 1", "К 2", tag) for i in r.json()["items"]), r.text
        assert all(i.get("date_iso") == day for i in r.json()["items"]), r.text

        # поиск аудитории: A-101 в потоке Б только К 1
        r = await c.get("/api/campus/rooms/search", params={"q": "A-101", "week": 1}, headers=b_teach)
        assert r.status_code == 200, r.text
        rooms_b = r.json()["items"]
        assert rooms_b and all(i["group_name"] == "К 1" for i in rooms_b), rooms_b

        r = await c.get("/api/campus/rooms/search", params={"q": "A-101", "week": 1, "group": "К 1"}, headers=a_stud)
        assert r.status_code == 403

        # неделя группы
        r = await c.get("/api/campus/groups/К 1/week", params={"week": 1}, headers=b_teach)
        assert r.status_code == 200 and r.json()["group_name"] == "К 1", r.text
        assert (await c.get("/api/campus/groups/К 1/week", params={"week": 1}, headers=a_teach)).status_code == 403
        assert (await c.get("/api/campus/groups/Р 26-2/week", params={"week": 1}, headers=a_teach)).status_code == 200
        assert (await c.get("/api/campus/groups/Р 26-2/week", params={"week": 1}, headers=a_stud)).status_code == 403

        # date_iso перекрывает шаблон: сервис occupancy видит занятую A-101
        async with AsyncSessionLocal() as s:
            await load_registry(s)
            occ = await campus.day_occupancy(s, day, 1, sid_b)
            assert any(campus.norm_room(o["room"]) == campus.norm_room("A-101") for o in occ), occ
            # без date_iso на другой день слот шаблона не обязан совпасть — проверяем parse
            assert su.parse_iso(day).weekday() == 0

        # --- материалы: общая библиотека, поиск доступен студентам обоих потоков ---
        r = await c.get("/api/materials/search", params={"q": "Секретный"}, headers=a_stud)
        assert r.status_code == 200 and r.json()["count"] == 1, r.text

        r = await c.get("/api/materials/search", params={"q": "Секретный"}, headers=b_stud)
        assert r.status_code == 200 and r.json()["count"] == 1, r.text

        r = await c.post(
            "/api/materials",
            json={
                "subject_id": subj_b_id,
                "title": "Лекция от Орловой",
                "group_name": "all",
                "author_name": "Орлова Ольга",
                "courses": [1],
            },
            headers=b_teach,
        )
        assert r.status_code == 200, r.text
        async with AsyncSessionLocal() as s:
            mats = (
                await s.execute(
                    select(SubjectMaterial).where(SubjectMaterial.title == "Лекция от Орловой")
                )
            ).scalars().all()
            assert len(mats) == 1 and mats[0].group_name == "all" and mats[0].uploaded_by is not None

        r = await c.get("/api/materials/search", params={"q": "Орловой"}, headers=a_stud)
        assert r.json()["count"] >= 1
        r = await c.get("/api/materials/search", params={"q": "Орловой"}, headers=b_stud)
        assert r.json()["count"] >= 1

        # «Мои пары»: ФИО в сетке важнее общей дисциплины; лекция двум группам — одна карточка
        A_IVAN, A_KVAS = 720000003, 720000004
        async with AsyncSessionLocal() as s:
            await load_registry(s)
            ivanova = User(
                full_name="Иванова Татьяна Александровна",
                fio_norm="иванова татьяна александровна",
                group_name="all",
                role="teacher",
                tg_id=A_IVAN,
                code="TCIV01",
            )
            kvasova = User(
                full_name="Квасова Анна Сергеевна",
                fio_norm="квасова анна сергеевна",
                group_name="all",
                role="teacher",
                tg_id=A_KVAS,
                code="TCKV01",
            )
            s.add_all([ivanova, kvasova])
            await s.flush()
            s.add(Subject(name="Математика", emoji="📐", group_name="Р 26-1", teacher_user_id=ivanova.id))
            s.add(Subject(name="Математика", emoji="📐", group_name="Р 26-2", teacher_user_id=ivanova.id))
            for grp in ("Р 26-1", "Р 26-2"):
                s.add(
                    ScheduleItem(
                        group_name=grp,
                        week_num=1,
                        day="ПН",
                        pair_number=2,
                        subject_name="Математика",
                        lesson_type="лек.",
                        teacher="Иванова Т.А.",
                        room="A-102",
                    )
                )
            s.add(
                ScheduleItem(
                    group_name="Р 26-1",
                    week_num=1,
                    day="ПН",
                    pair_number=3,
                    subject_name="Математика",
                    lesson_type="пр.",
                    teacher="Иванова Т.А.",
                    room="A-101",
                )
            )
            s.add(
                ScheduleItem(
                    group_name="Р 26-1",
                    week_num=1,
                    day="ПН",
                    pair_number=4,
                    subject_name="Математика",
                    lesson_type="пр.",
                    teacher="Квасова А.С.",
                    room="B-201",
                )
            )
            await s.commit()

        ivan, kvas = sign(A_IVAN), sign(A_KVAS)
        r = await c.get("/api/campus/teachers/me/week", params={"week": 1}, headers=ivan)
        assert r.status_code == 200, r.text
        mon = r.json()["days"]["ПН"]
        math_ivan = [p for p in mon if p["subject_name"] == "Математика"]
        teachers_seen = {p["teacher"] for p in math_ivan}
        assert "Квасова А.С." not in teachers_seen, math_ivan
        joint = [p for p in math_ivan if p["pair_number"] == 2]
        assert len(joint) == 1, joint
        assert set(joint[0].get("groups") or []) == {"Р 26-1", "Р 26-2"}, joint[0]
        assert any(p["pair_number"] == 3 and p["teacher"] == "Иванова Т.А." for p in math_ivan)

        r = await c.get("/api/campus/teachers/me/week", params={"week": 1}, headers=kvas)
        assert r.status_code == 200, r.text
        mon_k = r.json()["days"]["ПН"]
        math_k = [p for p in mon_k if p["subject_name"] == "Математика"]
        assert math_k and all(p["teacher"] == "Квасова А.С." for p in math_k), math_k
        assert not any(p["pair_number"] == 2 for p in math_k), math_k

        # поиск: совместная лекция двух групп — одна строка по аудитории и времени
        r = await c.get("/api/campus/teachers/search", params={"q": "Иванова", "week": 1}, headers=a_stud)
        assert r.status_code == 200, r.text
        found = [p for p in r.json()["items"] if p["pair_number"] == 2]
        assert len(found) == 1, found
        assert set(found[0].get("groups") or []) == {"Р 26-1", "Р 26-2"}, found[0]

        merged_rooms = campus.merge_joint_teacher_pairs([
            {"date_iso": "2026-09-07", "pair_number": 2, "room": "ауд. 404", "group_name": "Р 26-1",
             "subject_name": "Математика", "teacher": "Иванова Т.А.", "status": "normal"},
            {"date_iso": "2026-09-07", "pair_number": 2, "room": "404", "group_name": "Р 26-2",
             "subject_name": "Математика", "teacher": "Иванова Т.А.", "status": "normal",
             "start_time": "10:15", "end_time": "11:45"},
        ])
        assert len(merged_rooms) == 1, merged_rooms
        assert set(merged_rooms[0].get("groups") or []) == {"Р 26-1", "Р 26-2"}, merged_rooms[0]

        merged_empty = campus.merge_joint_teacher_pairs([
            {"date_iso": "2026-09-07", "pair_number": 3, "room": "", "group_name": "Р 26-1",
             "subject_name": "Физика", "teacher": "Иванова Т.А.", "status": "normal"},
            {"date_iso": "2026-09-07", "pair_number": 3, "room": "", "group_name": "Р 26-2",
             "subject_name": "Физика", "teacher": "Иванова Т.А.", "status": "normal"},
        ])
        assert len(merged_empty) == 1, merged_empty
        assert set(merged_empty[0].get("groups") or []) == {"Р 26-1", "Р 26-2"}, merged_empty[0]

    print("✅ Campus isolation (free/search/teachers/materials) — OK")


asyncio.run(main())
