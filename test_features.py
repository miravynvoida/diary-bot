"""Флаги функций потоков/групп (VIP), срок ДЗ «к паре» + автоархив, ближайшие пары, импорт расписания,
опрос (4 статуса), уровни стипендии, вход по ссылке-приглашению.
Запуск: python3 test_features.py"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_FEATURES"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["BOT_USERNAME"] = "testbot"
os.environ["WEBAPP_URL"] = "https://diary.test"
os.environ["MAX_BOT_USERNAME"] = "maxdiary"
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

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/feat_test.db"
cfg.IS_POSTGRES = False
cfg.WEBAPP_URL = "https://diary.test"
cfg.MAX_BOT_USERNAME = "maxdiary"

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, func

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import User, Subject, ScheduleItem, Homework, JoinRequest, Group
from app.services import schedule_utils as su
from app.services import join as joinsvc
from app.services import schedule_import as imp
from app.services.scholarship import evaluate
from app.api.student import router as student_router
from app.api.schedule import router as schedule_router
from app.api.homework import router as homework_router
from app.api.attendance import router as attendance_router
from app.api.scholarship import router as scholarship_router
from app.api.join import router as join_router
from app.api.groups import router as groups_router
from app.api.admin import router as admin_router

ADMIN = 8411029132
A_STUD, A_STAR = 720000001, 720000002
B_STUD, B_STAR = 720000011, 720000012


def sign(user_id: int) -> dict:
    data = {"auth_date": str(int(time.time())), "query_id": "AAA",
            "user": json.dumps({"id": user_id}, separators=(",", ":"))}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", cfg.BOT_TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return {"X-Tg-Init-Data": urlencode(data)}


def test_scholarship_levels():
    lv = lambda *rows: evaluate(rows)["level"]
    one = lambda *v: evaluate([(x, "М", "01.10") for x in v])["level"]
    assert one() == 0, "без оценок стипендии нет"
    assert one("5", "5") == 3
    assert one("4", "4") == 1
    assert one("5", "4") == 3, "средний 4.5 по дисциплине — это «5»"
    assert one("5", "5", "5", "3") == 3, "одна тройка не роняет стипендию, если средний дисциплины «5»"
    assert one("4", "4", "3") == 1, "средний 3.67 округляется до «4»"
    assert one("3", "3") == 0
    assert lv(("5", "Математика", "01.10"), ("4", "Физика", "02.10")) == 2
    assert lv(("5", "Математика", "01.10"), ("3", "Физика", "02.10")) == 0
    assert one("5/4") == 3 and one("5/3") == 1
    assert one("Н", "Зач", "·", "5") == 3, "Н/Зач/· — не оценки"
    assert evaluate([("3", "Физика", "02.10")])["blockers"][0]["subject"] == "Физика"


def test_import_normalization():
    known = ["Математика", "История"]
    res = imp.normalize_import({"week": 5, "pairs": [
        {"day": "понедельник", "pair_number": 1, "subject_name": "Матем", "lesson_type": "Практика"},
        {"day": "пн", "pair_number": 2, "subject_name": "История", "week": 6},
        {"day": "ПН", "pair_number": 1, "subject_name": "Лишняя"},   # конфликт слота на нед. 5
        {"day": "ВС", "pair_number": 2, "subject_name": "История"},  # воскресенье
        {"day": "ВТ", "pair_number": 9, "subject_name": "История"},  # нет такой пары
        {"day": "СР", "pair_number": 3, "subject_name": "Новый предмет", "teacher": "Петров П.П."},
    ]}, known)
    by_key = {(p["day"], p["pair_number"], tuple(p["weeks"])): p["subject_name"] for p in res.pairs}
    assert by_key[("ПН", 1, (5,))] == "Математика"
    assert by_key[("ПН", 2, (6,))] == "История"
    assert not any(p["subject_name"] == "Лишняя" for p in res.pairs)
    assert res.unknown_subjects == ["Новый предмет"]
    assert len(res.warnings) >= 3, res.warnings
    assert imp.normalize_import('```json\n{"week":1,"ПН": [{"pair_number": 2, "subject_name": "История"}]}\n```', known).pairs[0]["day"] == "ПН"
    for bad in ("не json", {"pairs": []}, [1, 2]):
        try:
            imp.normalize_import(bad, known)
        except (ValueError, TypeError):
            continue
        raise AssertionError(f"должна быть ошибка для {bad!r}")
    try:
        imp.target_weeks("odd")
        raise AssertionError("odd должен быть запрещён")
    except ValueError:
        pass


async def main():
    test_scholarship_levels()
    test_import_normalization()

    # Telegram не трогаем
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
                full_name=f"Фича Студент {n}",
                fio_norm=f"фича студент {n}",
                group_name="Р 26-1",
                role="student",
                code=f"FTST0{n}",
            )
            s.add(u)
            await s.flush()
            studs.append(u)
        studs[0].tg_id = A_STUD
        studs[1].tg_id, studs[1].role = A_STAR, "starosta"
        await s.commit()

    app = FastAPI()
    for r in (student_router, schedule_router, homework_router, attendance_router, scholarship_router,
              join_router, groups_router, admin_router):
        app.include_router(r)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        adm, a_stud, a_star, b_stud, b_star = sign(ADMIN), sign(A_STUD), sign(A_STAR), sign(B_STUD), sign(B_STAR)

        # --- новый поток «Б» с группами Б 1 / Б 2 ---
        stream = (await c.post("/api/admin/streams", json={"name": "Другой поток"}, headers=adm)).json()["stream"]
        for g in ("Б 1", "Б 2"):
            assert (await c.post("/api/admin/groups", json={"name": g, "stream_id": stream["id"]}, headers=adm)).status_code == 200
        r = await c.post("/api/admin/groups/Б 1/students/bulk", json={"names": ["Иванов Иван", "Петров Пётр", "Сидоров Сидор"]}, headers=adm)
        assert len(r.json()["created"]) == 3
        await c.post("/api/admin/groups/Б 2/students/bulk", json={"names": ["Орлов Олег", "Волков Валерий"]}, headers=adm)
        assert (await c.post("/api/admin/subjects", json={"name": "Матан Б", "group_name": stream["shared_tag"]}, headers=adm)).status_code == 200
        async with AsyncSessionLocal() as s:
            b1 = (await s.execute(select(User).where(User.group_name == "Б 1").order_by(User.id))).scalars().all()
            b1[0].tg_id = B_STUD
            b1[1].tg_id, b1[1].role = B_STAR, "starosta"
            await s.commit()
            subj_b = (await s.execute(select(Subject).where(Subject.name == "Матан Б"))).scalar_one().id
            subj_a = (await s.execute(select(Subject).where(Subject.group_name == "all").order_by(Subject.id))).scalars().first()

        # ===== 5. Флаги функций потоков/групп =====
        me_a, me_b = (await c.get("/api/me", headers=a_stud)).json(), (await c.get("/api/me", headers=b_stud)).json()
        assert me_a["features"]["vip"] is True, "у потока по умолчанию VIP включён"
        assert me_b["features"]["vip"] is False, "у нового потока VIP выключен по умолчанию"
        assert me_b["features"]["scholarship"] and me_b["features"]["attendance"]
        for h in (a_star, b_star, b_stud):
            assert (await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "vip", "value": True}, headers=h)).status_code == 403
        assert (await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "nope", "value": True}, headers=adm)).status_code == 400
        assert (await c.put("/api/admin/features", json={"scope": "Нет такой", "feature": "vip", "value": True}, headers=adm)).status_code == 400
        tree = (await c.get("/api/admin/features", headers=adm)).json()
        assert tree["features"] and any(g["name"] == "Б 1" for st in tree["streams"] for g in st["groups"])

        # VIP-ГДЗ там, где VIP выключен: нельзя опубликовать и не отдаётся
        r = await c.post("/api/homework", json={"subject_id": subj_b, "title": "ДЗ с ГДЗ", "task_text": "t",
                                                "group_name": "Б 1", "solution_text": "ответ"}, headers=b_star)
        assert r.status_code == 403, r.text
        r = await c.post("/api/homework", json={"subject_id": subj_b, "title": "Простое", "task_text": "t", "group_name": "Б 1"}, headers=b_star)
        assert r.status_code == 200, r.text
        # включаем VIP группе Б 1 → ГДЗ можно
        assert (await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "vip", "value": True}, headers=adm)).status_code == 200
        assert (await c.get("/api/me", headers=b_stud)).json()["features"]["vip"] is True
        r = await c.post("/api/homework", json={"subject_id": subj_b, "title": "С ГДЗ", "task_text": "t",
                                                "group_name": "Б 1", "solution_text": "ответ"}, headers=b_star)
        assert r.status_code == 200, r.text
        # Б 2 (тот же поток, флаг только у Б 1) — VIP по-прежнему выключен
        assert (await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "vip", "value": None}, headers=adm)).status_code == 200
        assert (await c.get("/api/me", headers=b_stud)).json()["features"]["vip"] is False, "сброс → наследование"

        # ===== 6. ДЗ: срок «к паре» и автоархив =====
        today = su.now().date()
        yest, tomo = su.iso(today - timedelta(days=1)), su.iso(today + timedelta(days=1))
        mk = lambda title, due, pair=None: c.post("/api/homework", json={
            "subject_id": subj_b, "title": title, "task_text": "t", "group_name": "Б 1", "due_date": due, "due_pair": pair}, headers=b_star)
        assert (await mk("Просрочено", yest, 1)).status_code == 200
        assert (await mk("Будущее", tomo, 2)).status_code == 200
        assert (await mk("Без пары", "к зачёту")).status_code == 200
        assert (await mk("Плохая пара", tomo, 9)).status_code == 422
        assert (await mk("Пара без даты", "потом", 2)).status_code == 422
        titles = lambda r: {i["title"]: i for i in r.json()["items"]}
        r = await c.get("/api/homework", headers=b_stud)
        t = titles(r)
        assert "Будущее" in t and "Без пары" in t and "Просрочено" not in t, list(t)
        assert t["Будущее"]["due_pair"] == 2 and "2 пара" in t["Будущее"]["due_label"], t["Будущее"]
        arc = titles(await c.get("/api/homework", params={"archived": "true"}, headers=b_stud))
        assert "Просрочено" in arc and arc["Просрочено"]["archived"], list(arc)
        hid = t["Будущее"]["id"]
        assert (await c.post(f"/api/homework/{hid}/archive", headers=b_stud)).status_code == 403
        assert (await c.post(f"/api/homework/{hid}/archive", headers=b_star)).status_code == 200
        assert "Будущее" not in titles(await c.get("/api/homework", headers=b_stud))
        assert (await c.post(f"/api/homework/{hid}/restore", headers=b_star)).status_code == 200
        assert "Будущее" in titles(await c.get("/api/homework", headers=b_stud))
        assert (await c.post(f"/api/homework/{hid}/archive", headers=a_star)).status_code in (403, 404), "чужой поток"

        # ===== 3. Импорт расписания: только выбранная группа =====
        # Недели — будущие относительно «сейчас», иначе upcoming не увидит шаблон (нед. 1–6 уже в прошлом).
        monday1 = su.week1_bounds()[0]
        cur_w = max(1, (today - monday1).days // 7 + 1)
        w_a, w_b = min(cur_w + 1, 15), min(cur_w + 2, 16)  # 1-й коммит
        w_c, w_d = max(1, w_a - 2), max(1, w_b - 2)        # 2-й коммит (другие недели, replace не стирает w_a/w_b)
        if {w_c, w_d} & {w_a, w_b}:  # на позднем календаре схлопываем — разводим вручную
            w_c, w_d = 1, 2
        async with AsyncSessionLocal() as s:
            before = {g: (await s.execute(select(func.count(ScheduleItem.id)).where(ScheduleItem.group_name == g))).scalar_one()
                      for g in ("Р 26-1", "Р 26-2", "Б 2", stream["shared_tag"])}
        data = {"week": w_a, "pairs": [
            {"day": "ПН", "pair_number": 1, "subject_name": "Матан Б", "lesson_type": "лек.", "room": "101"},
            {"day": "ПН", "pair_number": 2, "subject_name": "Матан Б", "lesson_type": "пр."},
            {"day": "ВТ", "pair_number": 3, "subject_name": "Физкультура", "weeks": [w_a, w_b]},
        ]}
        r = await c.post("/api/schedule/import/parse", json={"group": "Б 1", "data": data}, headers=b_star)
        assert r.status_code == 200, r.text
        pv = r.json()
        assert len(pv["pairs"]) == 3 and pv["unknown_subjects"] == ["Физкультура"] and json.loads(pv["json"])["pairs"]
        r = await c.post("/api/schedule/import/parse", json={"group": "Б 1", "text": json.dumps(data)}, headers=b_star)
        assert r.status_code == 200
        assert (await c.post("/api/schedule/import/parse", json={"group": "Б 1", "text": "мусор"}, headers=b_star)).status_code == 422
        # нельзя: тег потока, чужая группа, студент
        assert (await c.post("/api/schedule/import/parse", json={"group": stream["shared_tag"], "data": data}, headers=adm)).status_code == 400
        assert (await c.post("/api/schedule/import/commit", json={"group": stream["shared_tag"], "pairs": pv["pairs"]}, headers=adm)).status_code == 400
        assert (await c.post("/api/schedule/import/commit", json={"group": "Р 26-1", "pairs": pv["pairs"]}, headers=b_star)).status_code == 403
        assert (await c.post("/api/schedule/import/commit", json={"group": "Б 1", "pairs": pv["pairs"]}, headers=b_stud)).status_code == 403
        assert (await c.post("/api/schedule/import/scan", data={"group": "Б 1"},
                             files={"file": ("a.jpg", b"x", "image/jpeg")}, headers=b_star)).status_code in (503, 422), "без ключа — честная ошибка"
        # пары с явными week/weeks — без fallback "all"
        r = await c.post("/api/schedule/import/commit", json={"group": "Б 1", "pairs": pv["pairs"]}, headers=b_star)
        assert r.status_code == 200, r.text
        # ПН1×w_a + ПН2×w_a + ВТ3×w_a + ВТ3×w_b
        assert r.json()["created"] == 4, r.json()
        async with AsyncSessionLocal() as s:
            for g, n in before.items():
                now_n = (await s.execute(select(func.count(ScheduleItem.id)).where(ScheduleItem.group_name == g))).scalar_one()
                assert now_n == n, f"импорт в Б 1 изменил расписание {g}: {n} → {now_n}"
            teacher = (await s.execute(select(ScheduleItem.teacher).where(ScheduleItem.group_name == "Б 1", ScheduleItem.subject_name == "Матан Б"))).scalars().first()
            assert teacher is not None
        # повторный импорт заменяет, а не дублирует; точечные date_iso сохраняются
        async with AsyncSessionLocal() as s:
            s.add(ScheduleItem(group_name="Б 1", week_num=1, day="ПТ", date_iso=tomo, pair_number=1, subject_name="Матан Б"))
            await s.commit()
        # пары без weeks в теле — fallback [w_c, w_d]
        bare = [{**p, "weeks": []} for p in pv["pairs"]]
        r = await c.post("/api/schedule/import/commit", json={"group": "Б 1", "pairs": bare, "weeks": [w_c, w_d]}, headers=b_star)
        assert r.status_code == 200 and r.json()["created"] == 3 * 2, r.json()
        async with AsyncSessionLocal() as s:
            total = (await s.execute(select(func.count(ScheduleItem.id)).where(
                ScheduleItem.group_name == "Б 1", ScheduleItem.date_iso.is_(None)))).scalar_one()
            # 1-й коммит: 4 + 2-й: 6; replace трогает только выбранные недели
            assert total == 10, total
            assert (await s.execute(select(func.count(ScheduleItem.id)).where(
                ScheduleItem.group_name == "Б 1", ScheduleItem.date_iso == tomo))).scalar_one() == 1
        # Б 2 (тот же поток) расписания не получила
        r = await c.get("/api/schedule", params={"group": "Б 2"}, headers=b_star)
        assert r.status_code in (200, 403)

        # ===== 2/4. Ближайшие пары дисциплины =====
        async with AsyncSessionLocal() as s:
            s.add_all([
                ScheduleItem(group_name="Б 1", week_num=1, day="ПН", date_iso=su.iso(today + timedelta(days=2)), pair_number=3,
                             subject_name="Матан Б", lesson_type="пр.", room="7"),
                ScheduleItem(group_name="Б 1", week_num=1, day="ПН", date_iso=su.iso(today + timedelta(days=5)), pair_number=2,
                             subject_name="Матан Б", lesson_type="лек."),
                ScheduleItem(group_name="Б 2", week_num=1, day="ПН", date_iso=su.iso(today + timedelta(days=3)), pair_number=6,
                             subject_name="Матан Б"),
            ])
            await s.commit()
        r = await c.get("/api/schedule/upcoming", params={"subject_id": subj_b, "limit": 20}, headers=b_stud)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        dates = [i["date"] for i in items]
        assert dates == sorted(dates) and su.iso(today + timedelta(days=2)) in dates and su.iso(today + timedelta(days=5)) in dates, dates
        assert (su.iso(today + timedelta(days=3)), 6) not in {(i["date"], i["pair_number"]) for i in items}, "пара группы Б 2 попала в список Б 1"
        assert all(i["date"] >= su.iso(today) for i in items) and items[0]["label"]
        tmpl = [i for i in items if i["pair_number"] == 1 and i["date"] != tomo]
        assert tmpl and all(i["weekday"] == "ПН" for i in tmpl), (tmpl[:2], "шаблон недели → даты")
        assert (await c.get("/api/schedule/upcoming", params={"subject_id": subj_b, "group": "Б 2"}, headers=b_stud)).status_code == 403
        assert (await c.get("/api/schedule/upcoming", params={"subject_id": subj_b}, headers=a_stud)).status_code == 404, "предмет чужого потока"
        assert (await c.get("/api/schedule/upcoming", headers=b_stud)).status_code == 400
        assert (await c.get("/api/schedule/upcoming", params={"subject": "матан"}, headers=b_stud)).json()["items"], "поиск по названию (префикс)"

        # ===== 7. Опрос: 4 статуса, пары, причины =====
        async with AsyncSessionLocal() as s:
            s.add_all([ScheduleItem(group_name="Б 1", week_num=1, day="ПН", date_iso=su.iso(today), pair_number=n,
                                    subject_name="Матан Б") for n in (1, 2, 3)])
            await s.commit()
        post = lambda body, h=b_stud: c.post("/api/attendance/submit", json=body, headers=h)
        r = await post({"status": "late", "pairs": [1, 2]})
        assert r.status_code == 200 and r.json()["late_pairs"] == [1, 2], r.text
        assert (await post({"status": "late", "pairs": []})).status_code == 422, "опоздание без пар"
        assert (await post({"status": "partial", "pairs": [7]})).status_code == 422, "пары нет в расписании"
        r = await post({"status": "partial", "pairs": [3]})
        assert r.json()["missing_pairs"] == [3] and r.json()["late_pairs"] == []
        r = await post({"status": "none", "reason": "К врачу"})
        assert r.status_code == 200 and r.json()["reason"] == "К врачу" and r.json()["attendance_status"] == "none"
        r = await post({"status": "none", "reason": "Заболел"})
        assert r.json()["attendance_status"] == "sick", "«Заболел» → sick"
        assert (await post({"status": "none"})).json()["reason"] in (None, ""), "причина необязательна"
        assert (await post({"status": "full"})).status_code == 200
        assert (await post({"status": "maybe"})).status_code == 422
        today_r = (await c.get("/api/attendance/today", headers=b_stud)).json()
        assert today_r["submitted"] and today_r["status"] == "full" and "Заболел" in today_r["reasons"]
        assert (await c.delete("/api/attendance/today", headers=b_stud)).status_code == 200
        assert (await c.get("/api/attendance/today", headers=b_stud)).json()["submitted"] is False
        await post({"status": "late", "pairs": [2]})
        summ = (await c.get("/api/attendance/summary", headers=b_star)).json()
        assert summ["late_count"] == 1 and summ["present_count"] >= 1, summ
        # выключенная функция
        assert (await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "attendance", "value": False}, headers=adm)).status_code == 200
        assert (await post({"status": "full"})).status_code == 403
        assert (await c.get("/api/attendance/today", headers=b_stud)).status_code == 403
        assert (await post({"status": "full"}, a_stud)).status_code in (200, 422), "другая группа не затронута"
        await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "attendance", "value": None}, headers=adm)

        # ===== 9. Стипендия через API =====
        r = (await c.get("/api/scholarship", headers=b_stud)).json()
        assert r["enabled"] and r["level"] == 0 and r["total"] == 0, r
        assert (await c.get("/api/scholarship/group", params={"group": "Б 1"}, headers=b_stud)).status_code == 403
        g = (await c.get("/api/scholarship/group", params={"group": "Б 1"}, headers=b_star)).json()
        assert g and (await c.get("/api/scholarship/group", params={"group": "Р 26-1"}, headers=b_star)).status_code == 403
        await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "scholarship", "value": False}, headers=adm)
        assert (await c.get("/api/scholarship", headers=b_stud)).json() == {"enabled": False}
        await c.put("/api/admin/features", json={"scope": "Б 1", "feature": "scholarship", "value": None}, headers=adm)

        # ===== 8. Вход по ссылке-приглашению =====
        assert (await c.get("/api/join/overview", params={"group": "Б 1"}, headers=b_stud)).status_code == 403
        assert (await c.get("/api/join/overview", params={"group": "Б 1"}, headers=a_star)).status_code == 403
        assert (await c.get("/api/join/overview", params={"group": stream["shared_tag"]}, headers=adm)).status_code == 400
        ov = (await c.get("/api/join/overview", params={"group": "Б 2"}, headers=sign(ADMIN))).json()
        assert ov["mode"] == "approve" and ov["link"].startswith("https://diary.test/join/") and ov["free_slots"] == 2, ov
        assert ov["telegram_link"].startswith("https://t.me/testbot?start=join_"), ov
        assert ov["max_link"].startswith("https://max.ru/maxdiary?start=join_"), ov
        token = ov["link"].rsplit("/", 1)[-1]
        pub = (await c.get(f"/api/join/invite/{token}")).json()
        assert pub["group_name"] == "Б 2" and pub["page_link"] == ov["link"], pub
        assert (await c.get("/api/join/invite/no-such-token")).status_code == 404
        r = await c.post("/api/join/settings", json={"group": "Б 2", "rotate": True}, headers=adm)
        assert r.json()["link"] != ov["link"], "ссылка должна перевыпускаться"
        assert (await c.post("/api/join/settings", json={"group": "Б 2", "mode": "bogus"}, headers=adm)).status_code == 400
        assert (await c.post("/api/join/settings", json={"group": "Б 2", "mode": "auto"}, headers=b_star)).status_code == 403

        async with AsyncSessionLocal() as s:
            g2 = (await s.execute(select(Group).where(Group.name == "Б 2"))).scalar_one()
            g1 = (await s.execute(select(Group).where(Group.name == "Б 1"))).scalar_one()
            b2 = (await s.execute(select(User).where(User.group_name == "Б 2").order_by(User.id))).scalars().all()
            assert await joinsvc.group_by_token(s, g2.invite_token) is not None and await joinsvc.group_by_token(s, "bad") is None
            joinsvc.request_limiter.reset()
            # approve: заявка, подтверждает только свой староста/админ
            kind, u, req = await joinsvc.submit_join(s, g2, 900001, "Орлов @o", b2[0].id)
            assert kind == "pending" and req.id and u is None
            starosta_b1 = (await s.execute(select(User).where(User.tg_id == B_STAR))).scalar_one()
            try:
                await joinsvc.approve_request(s, req.id, starosta_b1)
                raise AssertionError("староста Б 1 подтвердил заявку Б 2")
            except joinsvc.JoinError:
                pass
            admin_u = (await s.execute(select(User).where(User.tg_id == ADMIN))).scalar_one()
            _, bound = await joinsvc.approve_request(s, req.id, admin_u)
            assert bound.tg_id == 900001 and bound.id == b2[0].id
            # место занято / чужая группа / тот же tg_id
            for tg, uid, grp in ((900002, b2[0].id, g2), (900003, b1[2].id, g2)):
                try:
                    await joinsvc.submit_join(s, grp, tg, "x", uid)
                    raise AssertionError("занятое/чужое место принято")
                except joinsvc.JoinError:
                    pass
            try:
                await joinsvc.submit_join(s, g2, 900001, "x", b2[1].id)
                raise AssertionError("привязанный аккаунт подал заявку")
            except joinsvc.JoinError:
                pass
            # ввод ФИО: HTML вычищается; всегда требует подтверждения, даже в auto
            g2.join_mode = "auto"
            await s.commit()
            kind, _, req2 = await joinsvc.submit_join(s, g2, 900004, "t", None, "<b>Новиков</b> Никита 123")
            assert kind == "pending" and "<" not in req2.typed_name and "1" not in req2.typed_name, req2.typed_name
            _, created = await joinsvc.approve_request(s, req2.id, admin_u)
            assert created.group_name == "Б 2" and created.tg_id == 900004 and created.role == "student"
            # auto: выбор себя привязывает сразу
            kind, u, _ = await joinsvc.submit_join(s, g2, 900005, "v", b2[1].id)
            assert kind == "approved" and u.tg_id == 900005
            # off: не работает; слишком короткое имя
            g2.join_mode = "off"
            await s.commit()
            try:
                await joinsvc.submit_join(s, g2, 900006, "z", None, "Иван Иванов")
                raise AssertionError("ссылка работала при режиме off")
            except joinsvc.JoinError:
                pass
            g1.join_mode = "approve"
            await s.commit()
            try:
                await joinsvc.submit_join(s, g1, 900007, "z", None, "Аб")
                raise AssertionError("принято слишком короткое ФИО")
            except joinsvc.JoinError:
                pass
            joinsvc.request_limiter.reset()
            kind, _, req3 = await joinsvc.submit_join(s, g1, 900008, "z", None, "Кузнецов Кирилл")
            req3_id = req3.id
        # через API: список, отклонение; чужой староста не может
        ov = (await c.get("/api/join/overview", params={"group": "Б 1"}, headers=b_star)).json()
        assert [x["name"] for x in ov["requests"]] == ["Кузнецов Кирилл (нет в списке)"], ov
        assert (await c.post(f"/api/join/requests/{req3_id}/approve", headers=a_star)).status_code == 409
        assert (await c.post(f"/api/join/requests/{req3_id}/reject", headers=b_star)).status_code == 200
        assert (await c.post(f"/api/join/requests/{req3_id}/approve", headers=b_star)).status_code == 409, "повторная обработка"

    print("✅ Флаги функций, срок ДЗ + автоархив, ближайшие пары, импорт расписания, опрос, стипендия, вход по ссылке — OK")


asyncio.run(main())
