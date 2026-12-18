"""OCR журнала: нормализация, сопоставление студентов, scan (Gemini замокан) → commit.
Запуск: python3 test_ocr.py"""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_OCR"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["GEMINI_API_KEY"] = "test-key"

import asyncio
import io
import tempfile

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/ocr_test.db"
cfg.IS_POSTGRES = False
cfg.ALLOW_UNSIGNED_TG_ID = True

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.ocr_diff as ocr
from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import User, Subject, Grade

ADMIN = 8411029132

GRADES = {"5": "5", "5+": "5", "4-": "4", "н": "Н", "H": "Н", "N": "Н", "4 5": "4/5", "4/5": "4/5", "5/н": "5/Н",
          "+": "+", "-": "-", "зач": "Зач", "abc": None, "6": None, "": "", "О": "О", "2-": "2", "4,5": "4/5",
          "  5 ": "5", "1": None, "0": None, "у": "У"}
DATES = {"7.9": "07.09", "07-09": "07.09", "2026-09-07": "07.09", "15,09": "15.09", "32.01": None, "1.13": None,
         "abc": None, "7 09": "07.09", "07.09.2026": "07.09", "": None}


def png_bytes() -> bytes:
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), "white").save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        return b"\x89PNG\r\n\x1a\n" + b"0" * 100


async def main():
    bad = [(k, ocr.normalize_grade(k), v) for k, v in GRADES.items() if ocr.normalize_grade(k) != v]
    assert not bad, f"normalize_grade: {bad}"
    bad = [(k, ocr.normalize_date(k), v) for k, v in DATES.items() if ocr.normalize_date(k) != v]
    assert not bad, f"normalize_date: {bad}"

    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        students = (await s.execute(
            select(User).where(User.group_name == "Р 26-1", User.role == "student").order_by(User.full_name)
        )).scalars().all()
        other = (await s.execute(select(User).where(User.group_name == "Р 26-2", User.role == "student"))).scalars().first()
        subj = (await s.execute(select(Subject).where(Subject.group_name == "all"))).scalars().first()
        st1, st2 = students[0], students[1]
        ids = dict(st1=st1.id, st2=st2.id, other=other.id, subj=subj.id)
        st2_surname = st2.full_name.split()[0]

    # --- build_scan_result на «грязном» ответе модели ---
    raw = {
        "detected_dates": ["15.09", "7.9", "07.09"],
        "cells": [
            {"student_id": ids["st1"], "date": "07.09", "value": "5+"},
            {"student_id": ids["st1"], "date": "15.09", "value": "н"},
            {"student_id": ids["st2"], "date": "07.09", "value": "4 5", "uncertain": True},
            {"student_id": ids["st2"], "date": "15.09", "value": "???"},          # нечитаемо → пусто + подсветка
            {"student_id": 999999, "student_name": st2_surname, "date": "05.10", "value": "3"},  # по фамилии, новая дата
            {"student_id": ids["other"], "date": "07.09", "value": "5"},          # студент ДРУГОЙ группы → отбросить
            {"student_id": ids["st1"], "date": "мусор", "value": "5"},            # битая дата → пропуск
        ],
        "notes": "блик справа",
    }
    async with AsyncSessionLocal() as s:
        group_students = (await s.execute(
            select(User).where(User.group_name == "Р 26-1", User.role != "teacher").order_by(User.full_name)
        )).scalars().all()
    res = ocr.build_scan_result(raw, group_students, "test-model")
    assert res["detected_dates"] == ["07.09", "15.09", "05.10"], res["detected_dates"]
    by = {r["student_id"]: r for r in res["students_grades"]}
    assert by[ids["st1"]]["grades"] == {"07.09": "5", "15.09": "Н"}
    assert by[ids["st2"]]["grades"] == {"07.09": "4/5", "05.10": "3"}
    assert set(by[ids["st2"]]["uncertain"]) == {"07.09", "15.09"}
    assert ids["other"] not in by, "студент другой группы не должен попасть в результат"
    assert any("блик" in w for w in res["warnings"]) and any("не удалось привязать" in w for w in res["warnings"])

    # --- эндпоинты (Gemini замокан) ---
    async def fake_gemini(prompt, image, mime):
        # в промпте — только студенты выбранной группы
        assert students[0].full_name in prompt and other.full_name not in prompt
        return raw, "mock-model"
    ocr.call_gemini = fake_gemini

    from app.api.ocr_diff import router
    app = FastAPI()
    app.include_router(router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        q = {"tg_id": ADMIN}
        r = await c.get("/api/ocr/status", params=q)
        assert r.status_code == 200 and r.json()["configured"] and r.json()["mode"] == "gemini", r.text

        files = {"file": ("j.png", png_bytes(), "image/png")}
        r = await c.post("/api/ocr/scan", params=q, files=files, data={"subject_id": ids["subj"], "group": "Р 26-1"})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["model"] == "mock-model" and j["detected_dates"][0] == "07.09"
        # неверный тип файла
        r = await c.post("/api/ocr/scan", params=q, files={"file": ("a.txt", b"x", "text/plain")},
                         data={"subject_id": ids["subj"], "group": "Р 26-1"})
        assert r.status_code == 415

        diffs = [{"student_id": ids["st1"], "date_str": "07.09", "value": "5"},
                 {"student_id": ids["other"], "date_str": "07.09", "value": "2"}]   # чужая группа → игнор
        r = await c.post("/api/ocr/commit", params=q, json={"subject_id": ids["subj"], "group_name": "Р 26-1", "diffs": diffs})
        assert r.status_code == 200 and r.json()["saved_count"] == 1, r.text
        r = await c.post("/api/ocr/commit", params=q, json={"subject_id": ids["subj"], "group_name": "Р 26-1", "diffs": diffs})
        assert r.json()["saved_count"] == 0 and r.json()["unchanged_count"] == 1, r.text
        bad = [{"student_id": ids["st1"], "date_str": "07.09", "value": "7"}]
        r = await c.post("/api/ocr/commit", params=q, json={"subject_id": ids["subj"], "group_name": "Р 26-1", "diffs": bad})
        assert r.status_code == 422
        async with AsyncSessionLocal() as s:
            assert not (await s.execute(select(Grade).where(Grade.student_id == ids["other"]))).scalars().all(), \
                "оценка записалась студенту другой группы"

    # без ключа и без OCR_ALLOW_MOCK — честная ошибка, а не выдуманные оценки
    ocr.GEMINI_API_KEY = ""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/ocr/scan", params={"tg_id": ADMIN}, files={"file": ("j.png", png_bytes(), "image/png")},
                         data={"subject_id": ids["subj"], "group": "Р 26-1"})
        assert r.status_code == 503, r.text
    print("✅ OCR: нормализация, сопоставление, изоляция группы, scan→commit — OK")


asyncio.run(main())
