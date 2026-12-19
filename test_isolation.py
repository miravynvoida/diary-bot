"""Изоляция потоков/групп и нумерация тикетов.
Запуск: python3 test_isolation.py   (временная SQLite, боевой режим подписи initData)."""
import os
import sys

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_ISOLATION"
os.environ["ADMIN_IDS"] = "8411029132"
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

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/iso_test.db"
cfg.IS_POSTGRES = False

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry, scope_names, is_shared_tag
from app.core.seed_data import seed_initial_data
from app.models.models import User, Subject, StoredFile, SubjectMaterial, Prank
from app.services.file_store import FILES_ROOT
from app.api.student import router as student_router
from app.api.schedule import router as schedule_router
from app.api.homework import router as homework_router
from app.api.announcements import router as announcements_router
from app.api.materials import router as materials_router
from app.api.journal import router as journal_router
from app.api.tickets import router as tickets_router
from app.api.admin import router as admin_router
from app.api.groups import router as groups_router
from app.api.files import router as files_router

ADMIN = 8411029132
A_STUD, A_STAR = 710000001, 710000002   # поток по умолчанию, Р 26-1
B_STUD, B_STAR, B_TEACH = 710000011, 710000012, 710000013  # новый поток, группа «Б 1»


def sign(user_id: int) -> dict:
    data = {"auth_date": str(int(time.time())), "query_id": "AAA",
            "user": json.dumps({"id": user_id}, separators=(",", ":"))}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", cfg.BOT_TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return {"X-Tg-Init-Data": urlencode(data)}


async def main():
    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        studs = (await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student"))).scalars().all()
        while len(studs) < 2:
            n = len(studs) + 1
            u = User(
                full_name=f"Изоляция Студент {n}",
                fio_norm=f"изоляция студент {n}",
                group_name="Р 26-1",
                role="student",
                code=f"ISOT0{n}",
            )
            s.add(u)
            await s.flush()
            studs.append(u)
        studs[0].tg_id = A_STUD
        studs[1].tg_id, studs[1].role = A_STAR, "starosta"
        await s.commit()

    app = FastAPI()
    for r in (student_router, schedule_router, homework_router, announcements_router, materials_router,
              journal_router, tickets_router, admin_router, groups_router, files_router):
        app.include_router(r)

    async with AsyncSessionLocal() as s:
        pass

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        adm = sign(ADMIN)

        # --- создание потока и групп ---
        r = await c.post("/api/admin/streams", json={"name": "2 курс ВВФ"}, headers=adm)
        assert r.status_code == 200, r.text
        stream = r.json()["stream"]
        tag = stream["shared_tag"]
        assert is_shared_tag(tag) and tag != "all"
        assert (await c.post("/api/admin/streams", json={"name": "2 курс ВВФ"}, headers=adm)).status_code == 409

        r = await c.post("/api/admin/groups", json={"name": "Б 1", "stream_id": stream["id"]}, headers=adm)
        assert r.status_code == 200, r.text
        assert (await c.post("/api/admin/groups", json={"name": "Б 2", "stream_id": stream["id"]}, headers=adm)).status_code == 200
        assert (await c.post("/api/admin/groups", json={"name": "Р 26-1", "stream_id": stream["id"]}, headers=adm)).status_code == 409, "имя группы глобально уникально"
        assert (await c.post("/api/admin/groups", json={"name": "all", "stream_id": stream["id"]}, headers=adm)).status_code == 400, "служебное имя"

        # студенты (одинаковое ФИО в разных группах допустимо — различаются группой и кодом)
        r = await c.post("/api/admin/groups/Б 1/students/bulk", json={"names": ["Иванов Иван", "Петров Пётр", "Иванов Иван"]}, headers=adm)
        assert r.status_code == 200 and len(r.json()["created"]) == 2 and len(r.json()["skipped"]) == 1, r.text
        r = await c.post("/api/admin/groups/Б 2/students/bulk", json={"names": ["Иванов Иван"]}, headers=adm)
        assert len(r.json()["created"]) == 1
        async with AsyncSessionLocal() as s:
            allc = (await s.execute(select(User.code).where(User.code.isnot(None)))).scalars().all()
            assert len(allc) == len(set(allc)), "коды входа должны быть уникальны"
            b1 = (await s.execute(select(User).where(User.group_name == "Б 1").order_by(User.id))).scalars().all()
            b1[0].tg_id = B_STUD
            b1[1].tg_id, b1[1].role = B_STAR, "starosta"
            t = User(full_name="Преподаватель Б", fio_norm="преподаватель б", group_name=tag, role="teacher", tg_id=B_TEACH, code="TEACH1")
            s.add(t)
            await s.commit()

        # староста/студент не могут управлять потоками и группами
        a_star, b_star, a_stud, b_stud, b_teach = sign(A_STAR), sign(B_STAR), sign(A_STUD), sign(B_STUD), sign(B_TEACH)
        for h in (a_star, a_stud, b_teach):
            assert (await c.post("/api/admin/streams", json={"name": "Хак"}, headers=h)).status_code == 403
            assert (await c.post("/api/admin/groups", json={"name": "Хак", "stream_id": stream["id"]}, headers=h)).status_code == 403

        # --- дисциплины: общая для потока Б и личная для группы ---
        r = await c.post("/api/admin/subjects", json={"name": "Физика Б", "group_name": "all"}, headers=adm)
        assert r.status_code == 200 and r.json()["subject"]["group_name"] == "all", "админ: 'all' — поток по умолчанию"
        r = await c.post("/api/admin/subjects", json={"name": "Матан Б", "group_name": tag}, headers=adm)
        assert r.status_code == 200, r.text
        subj_b = r.json()["subject"]["id"]
        r = await c.post("/api/admin/subjects", json={"name": "Матан Б", "group_name": tag}, headers=adm)
        assert r.status_code == 409
        # староста Б не может создать предмет для чужого потока/группы
        assert (await c.post("/api/admin/subjects", json={"name": "X", "group_name": "Р 26-1"}, headers=b_star)).status_code == 403
        assert (await c.post("/api/admin/subjects", json={"name": "X", "group_name": "all"}, headers=a_star)).status_code in (200, 403)
        async with AsyncSessionLocal() as s:
            x = (await s.execute(select(Subject).where(Subject.name == "X"))).scalars().first()
            if x:  # 'all' у старосты = тег ЕГО потока, не чужого
                assert x.group_name == "all", x.group_name

        # --- ДЗ: изоляция ---
        r = await c.post("/api/homework", json={"subject_id": subj_b, "title": "Секрет Б", "task_text": "t", "group_name": "Б 1"}, headers=b_star)
        assert r.status_code == 200, r.text
        r = await c.post("/api/homework", json={"subject_id": subj_b, "title": "Общее Б", "task_text": "t", "group_name": "all"}, headers=b_star)
        assert r.status_code == 200, r.text  # 'all' → тег потока Б
        titles = lambda r: {i["title"] for i in r.json()["items"]}
        r = await c.get("/api/homework", headers=b_stud)
        assert {"Секрет Б", "Общее Б"} <= titles(r), r.text
        r = await c.get("/api/homework", headers=a_stud)
        assert not ({"Секрет Б", "Общее Б"} & titles(r)), "студент потока А видит ДЗ потока Б!"
        assert (await c.get("/api/homework", params={"group": "Б 1"}, headers=a_stud)).status_code == 403
        assert (await c.get("/api/homework", params={"group": tag}, headers=a_stud)).status_code == 403
        # ДЗ группы Б 1 не видит Б 2
        async with AsyncSessionLocal() as s:
            b2 = (await s.execute(select(User).where(User.group_name == "Б 2"))).scalars().first()
            b2.tg_id = 710000021
            await s.commit()
        r = await c.get("/api/homework", headers=sign(710000021))
        assert "Секрет Б" not in titles(r) and "Общее Б" in titles(r), "Б 2 видит общее, но не личное Б 1"
        # староста Б не может писать в чужую группу/поток
        assert (await c.post("/api/homework", json={"subject_id": subj_b, "title": "x", "task_text": "t", "group_name": "Р 26-1"}, headers=b_star)).status_code == 403
        assert (await c.post("/api/homework", json={"subject_id": subj_b, "title": "x", "task_text": "t", "group_name": "Б 2"}, headers=b_star)).status_code == 403
        # предмет чужого потока нельзя использовать
        async with AsyncSessionLocal() as s:
            a_subj = (await s.execute(select(Subject).where(Subject.group_name == "all", Subject.name != "Физика Б"))).scalars().first()
        assert (await c.post("/api/homework", json={"subject_id": a_subj.id, "title": "x", "task_text": "t", "group_name": "Б 1"}, headers=b_star)).status_code in (400, 403, 404)

        # --- объявления ---
        r = await c.post("/api/announcements", json={"title": "Новость Б", "text": "t", "group_name": "all"}, headers=b_star)
        assert r.status_code == 200, r.text
        r = await c.get("/api/announcements", headers=a_stud)
        assert "Новость Б" not in {i["title"] for i in r.json()}, "новость потока Б видна потоку А"
        r = await c.get("/api/announcements", headers=b_stud)
        assert "Новость Б" in {i["title"] for i in r.json()}

        # --- расписание / предметы / материалы ---
        r = await c.get("/api/subjects", headers=a_stud)
        assert "Матан Б" not in {i["name"] for i in r.json()}, "предметы потока Б видны потоку А"
        r = await c.get("/api/subjects", headers=b_stud)
        assert "Матан Б" in {i["name"] for i in r.json()}
        assert (await c.get("/api/subjects")).status_code == 401
        r = await c.post("/api/materials", json={"subject_id": subj_b, "title": "Методичка Б", "group_name": "all"}, headers=b_star)
        assert r.status_code == 200, r.text
        r = await c.get("/api/materials", headers=a_stud)
        assert "Методичка Б" not in {i["title"] for i in r.json()}
        r = await c.get(f"/api/materials/{subj_b}", headers=a_stud)
        assert r.status_code in (403, 404) or "Методичка Б" not in {i["title"] for i in r.json()}, r.text
        assert (await c.get("/api/schedule", params={"group": "Б 1"}, headers=a_stud)).status_code == 403

        # --- журнал: чужой предмет/группа ---
        r = await c.post("/api/lessons", json={"subject_id": subj_b, "date_str": "01.10.2026", "group_name": "Б 1"}, headers=a_star)
        assert r.status_code in (403, 404), r.text
        r = await c.post("/api/lessons", json={"subject_id": subj_b, "date_str": "01.10.2026", "group_name": "Б 1"}, headers=b_star)
        assert r.status_code == 200, r.text
        r = await c.get(f"/api/journal/{subj_b}", params={"group": "Б 1"}, headers=a_star)
        assert r.status_code in (403, 404), r.text

        # --- студенты в админке ---
        r = await c.get("/api/admin/students", params={"group": "Б 1"}, headers=a_star)
        assert r.status_code == 403
        r = await c.get("/api/admin/students", params={"group": "Б 1"}, headers=b_star)
        assert r.status_code == 200 and r.json()["group_name"] == "Б 1" and len(r.json()["students"]) == 2, r.text
        # общий тег потока — это контент, не список людей: там живёт преподаватель, и староста не должен видеть его код
        assert (await c.get("/api/admin/students", params={"group": "all"}, headers=b_star)).status_code == 400
        assert (await c.get("/api/admin/students", params={"group": tag}, headers=b_star)).status_code == 400
        async with AsyncSessionLocal() as s:
            teacher = (await s.execute(select(User).where(User.tg_id == B_TEACH))).scalar_one()
            pupil = (await s.execute(select(User).where(User.tg_id == B_STUD))).scalar_one()
            teacher_id, pupil_id, teacher_code = teacher.id, pupil.id, teacher.code
        assert (await c.put(f"/api/admin/student/{teacher_id}", json={"code": "HACKED"}, headers=b_star)).status_code == 403
        assert (await c.post("/api/admin/set-vip", json={"user_id": teacher_id, "is_vip": True}, headers=b_star)).status_code == 403
        assert (await c.post("/api/admin/toggle-block", json={"user_id": teacher_id, "is_blocked": True}, headers=b_star)).status_code == 403
        assert (await c.get("/api/student/overview", params={"user_id": teacher_id}, headers=b_star)).status_code == 403
        assert (await c.put(f"/api/admin/student/{pupil_id}", json={"code": "OKCODE1"}, headers=b_star)).status_code == 200
        async with AsyncSessionLocal() as s:
            teacher = await s.get(User, teacher_id)
            assert teacher.code == teacher_code and teacher.role == "teacher" and not teacher.is_blocked

        # файл VIP и файл прикола не скачиваются перебором /api/files/{id}
        async with AsyncSessionLocal() as s:
            pub = StoredFile(storage_path="iso_pub.txt", original_name="a.txt", mime="text/plain", size=2, group_name="Б 1")
            vipf = StoredFile(storage_path="iso_vip.txt", original_name="v.txt", mime="text/plain", size=2, group_name="Б 1")
            prankf = StoredFile(storage_path="iso_prank.txt", original_name="p.txt", mime="text/plain", size=2, group_name="Б 1")
            s.add_all([pub, vipf, prankf])
            await s.flush()
            s.add(SubjectMaterial(
                subject_id=subj_b, title="VIP секрет", group_name="Б 1", is_vip_only=True,
                storage_file_id=vipf.id, files="[]", tags="[]", author_name="",
            ))
            s.add(Prank(
                target_user_id=pupil_id, storage_file_id=prankf.id, kind="image",
                duration_sec=5, caption="", created_by=teacher_id,
            ))
            await s.commit()
            pub_id, vip_id, prank_id = pub.id, vipf.id, prankf.id
        written = []
        try:
            for name in ("iso_pub.txt", "iso_vip.txt", "iso_prank.txt"):
                path = FILES_ROOT / name
                path.write_text("ok", encoding="utf-8")
                written.append(path)
            assert (await c.get(f"/api/files/{pub_id}", headers=b_stud)).status_code == 200
            assert (await c.get(f"/api/files/{pub_id}", headers=a_stud)).status_code == 403
            assert (await c.get(f"/api/files/{vip_id}", headers=b_stud)).status_code == 403
            assert (await c.get(f"/api/files/{prank_id}", headers=b_stud)).status_code == 404
            assert (await c.get(f"/api/files/{vip_id}", headers=adm)).status_code == 200
        finally:
            for path in written:
                path.unlink(missing_ok=True)

        # --- /api/me ---
        me = (await c.get("/api/me", headers=b_stud)).json()
        assert me["group_name"] == "Б 1" and "Р 26-1" not in me["allowed_groups"], me
        me = (await c.get("/api/me", headers=b_teach)).json()
        assert set(me["allowed_groups"]) == {"Б 1", "Б 2"}, me
        me = (await c.get("/api/me", headers=adm)).json()
        assert {"Б 1", "Б 2", "Р 26-1", "Р 26-2"} <= set(me["allowed_groups"])

        # --- тикеты: номера ---
        nums = []
        for h, subj in ((a_stud, "А1"), (b_stud, "Б1"), (a_stud, "А2")):
            r = await c.post("/api/tickets", json={"category": "other", "subject": subj, "message": "msg"}, headers=h)
            assert r.status_code == 200 and "number" in r.json(), r.text
            nums.append(r.json()["number"])
        assert nums == sorted(nums) and len(set(nums)) == 3 and nums[1] == nums[0] + 1, nums
        r = await c.get("/api/tickets", headers=a_stud)
        assert [t["subject"] for t in r.json()["tickets"]] == ["А2", "А1"] and all(t["number"] for t in r.json()["tickets"])
        r = await c.get("/api/tickets", headers=b_star)
        assert {t["subject"] for t in r.json()["tickets"]} == {"Б1"}, "староста Б видит только тикеты своей группы"
        r = await c.get("/api/tickets", headers=a_star)
        assert {t["subject"] for t in r.json()["tickets"]} == {"А1", "А2"}

        # --- удаление: нельзя удалить непустое ---
        assert (await c.delete("/api/admin/groups/Б 1", headers=adm)).status_code == 409
        assert (await c.delete(f"/api/admin/streams/{stream['id']}", headers=adm)).status_code == 409

        # --- портальные настройки единые на все группы ---
        r = await c.post("/api/admin/attestation-mode", json={"mode": "active", "group_name": "Б 1"}, headers=adm)
        assert r.status_code == 200, r.text
        assert (await c.get("/api/me", headers=b_stud)).json()["attestation_mode"] == "active"
        assert (await c.get("/api/me", headers=a_stud)).json()["attestation_mode"] == "active", "аттестация должна быть общей"
        # сброс, чтобы не мешать другим проверкам
        assert (await c.post("/api/admin/attestation-mode", json={"mode": "none"}, headers=adm)).status_code == 200

    # scope_names (инвариант сводки посещаемости в jobs: не or_(…=="all"))
    assert scope_names("Б 1") == ["Б 1", tag] and scope_names(tag) == [tag] or set(scope_names(tag)) >= {tag}
    assert "all" not in scope_names("Б 1") and "all" in scope_names("Р 26-1")
    # staff scope для сводки: тег чужого потока не пересекается с default "all"
    assert set(scope_names("Б 1")).isdisjoint({"all", "Р 26-1", "Р 26-2"})
    assert "all" in scope_names("Р 26-1") and tag in scope_names("Б 1")
    print("✅ Изоляция потоков/групп, права на создание и нумерация тикетов — OK")


asyncio.run(main())
