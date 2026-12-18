"""Проверки серверной аутентификации (подпись initData, неподписанный tg_id) и техработ.
Запуск: USE_SQLITE=1 python3 test_security.py
BOT_TOKEN задаётся ниже ДО импорта приложения — включается боевой (строгий) режим."""
import os
import sys

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_SECURITY_CHECKS"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)
os.environ.pop("DEV_ADMIN_FALLBACK", None)

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from urllib.parse import urlencode

import app.core.config as cfg

# отдельная БД, чтобы не трогать diary.db
cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/sec_test.db"
cfg.IS_POSTGRES = False

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.seed_data import seed_initial_data
from app.models.models import User, SystemSetting
from app.api.student import router as student_router
from app.api.schedule import router as schedule_router
from app.api.homework import router as homework_router
from app.api.announcements import router as announcements_router

ADMIN = 8411029132
STUDENT_TG = 700000001
STAROSTA_TG = 700000002


def sign(user_id: int, age: int = 0, token: str | None = None) -> str:
    token = token or cfg.BOT_TOKEN
    data = {
        "auth_date": str(int(time.time()) - age),
        "query_id": "AAA",
        "user": json.dumps({"id": user_id}, separators=(",", ":")),
    }
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


async def set_setting(key: str, value: str):
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(SystemSetting).where(SystemSetting.key == key))).scalar_one_or_none()
        if row:
            row.value = value
        else:
            s.add(SystemSetting(key=key, value=value))
        await s.commit()


async def main():
    assert not cfg.ALLOW_UNSIGNED_TG_ID, "в строгом режиме неподписанный tg_id должен быть выключен"

    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        g1 = (await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student"))).scalars().first()
        g2 = (await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student", User.id != g1.id))).scalars().first()
        g1.tg_id, g1.role = STUDENT_TG, "student"
        g2.tg_id, g2.role = STAROSTA_TG, "starosta"
        await s.commit()

    app = FastAPI()
    for r in (student_router, schedule_router, homework_router, announcements_router):
        app.include_router(r)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        H = lambda uid, **kw: {"X-Tg-Init-Data": sign(uid, **kw)}

        # --- аутентификация ---
        r = await c.get("/api/me", params={"tg_id": ADMIN})
        assert r.status_code == 401, f"неподписанный tg_id админа должен отклоняться: {r.status_code}"
        r = await c.get("/api/me", params={"admin_tg_id": ADMIN})
        assert r.status_code == 401
        r = await c.get("/api/me")
        assert r.status_code == 401, "без подписи НЕ должно быть фолбэка на ADMIN_IDS[0]"
        r = await c.get("/api/me", headers={"X-Tg-Init-Data": sign(ADMIN, token="999:OTHER")})
        assert r.status_code == 401, "подпись чужим токеном"
        r = await c.get("/api/me", headers={"X-Tg-Init-Data": sign(ADMIN, age=10 * 86400)})
        assert r.status_code == 401, "устаревшая подпись"
        # невалидная подпись + tg_id админа — не откатываемся на tg_id
        r = await c.get("/api/me", params={"tg_id": ADMIN}, headers={"X-Tg-Init-Data": "hash=bad&user=%7B%22id%22%3A1%7D"})
        assert r.status_code == 401
        # подпись студента + чужой tg_id админа в query → остаётся студентом
        r = await c.get("/api/me", params={"tg_id": ADMIN, "admin_tg_id": ADMIN}, headers=H(STUDENT_TG))
        assert r.status_code == 200 and r.json()["role"] == "student" and not r.json()["is_admin"], r.text
        r = await c.get("/api/me", headers=H(ADMIN))
        assert r.status_code == 200 and r.json()["is_admin"] is True
        r = await c.post("/api/track-visit", params={"tg_id": STUDENT_TG})
        assert r.status_code == 401, "track-visit без подписи"
        r = await c.post("/api/track-visit", headers=H(STUDENT_TG))
        assert r.status_code == 200
        print("✅ Аутентификация: только подписанный initData, tg_id/admin_tg_id и фолбэк админа закрыты.")

        # --- техработы ---
        s_h, st_h, a_h = H(STUDENT_TG), H(STAROSTA_TG), H(ADMIN)
        await set_setting("maintenance", "false")
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=s_h)).status_code == 200

        # весь сайт
        await set_setting("maintenance", "true")
        await set_setting("maint_targets", "fullSite")
        await set_setting("maint_message", "Обновляем журнал")
        await set_setting("maint_until", "до 18:00")
        r = await c.get("/api/homework", params={"group": "Р 26-1"}, headers=s_h)
        assert r.status_code == 503 and r.json()["detail"]["error_code"] == "ERR_MAINTENANCE_ACTIVE", r.text
        assert "Обновляем журнал" in r.json()["detail"]["message"] and "до 18:00" in r.json()["detail"]["message"]
        assert (await c.get("/api/announcements", params={"group": "Р 26-1"}, headers=s_h)).status_code == 503
        assert (await c.get("/api/schedule", headers=s_h)).status_code == 503
        me = await c.get("/api/me", headers=s_h)
        assert me.status_code == 200 and me.json()["maintenance_mode"] is True, "/api/me должен работать в техработы"
        assert (await c.post("/api/track-visit", headers=s_h)).status_code == 200
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=st_h)).status_code == 200, "староста в обходе"
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=a_h)).status_code == 200, "админ в обходе"
        print("✅ Техработы (весь сайт): студент получает 503, /api/me, староста и админ — проходят.")

        # только отдельные модули
        await set_setting("maint_targets", "homework,grades")
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=s_h)).status_code == 503
        assert (await c.get("/api/student/overview", params={"user_id": 1}, headers=s_h)).status_code == 503
        assert (await c.get("/api/schedule", headers=s_h)).status_code == 200, "расписание не закрыто"
        assert (await c.get("/api/announcements", params={"group": "Р 26-1"}, headers=s_h)).status_code == 200
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=a_h)).status_code == 200
        print("✅ Техработы (по модулям): закрыты только выбранные разделы.")

        await set_setting("maintenance", "false")
        assert (await c.get("/api/homework", params={"group": "Р 26-1"}, headers=s_h)).status_code == 200
        print("✅ Техработы выключены — доступ восстановлен.")

    print("\n🎉 test_security: ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")


if __name__ == "__main__":
    asyncio.run(main())
