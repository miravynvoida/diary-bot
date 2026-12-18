"""Сайтовый логин: активация (логин+код один раз), пароль, OTP-путь не трогаем здесь.
Запуск: .venv/Scripts/python.exe test_web_login.py
"""
from __future__ import annotations

import os
import tempfile

os.environ["BOT_TOKEN"] = "123456:TEST_WEB_LOGIN"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["WEB_LOGIN_ENABLED"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import asyncio

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/web_login_test.db"
cfg.IS_POSTGRES = False
cfg.WEB_LOGIN_ENABLED = True

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.auth import router as auth_router
from app.api.student import router as student_router
from app.core.crypto import hash_password, needs_password, verify_password
from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.entry_code import check_and_consume, code_already_used
from app.core.login_gen import login_base_from_fio, new_unique_login, safe_excel_filename, validate_login_format
from app.core.seed_data import normalize_fio, new_unique_code
from app.models.models import User
from sqlalchemy import select


async def main() -> None:
    assert validate_login_format("ab") is not None
    assert validate_login_format("good_login1") is None
    assert validate_login_format("admin") is not None
    assert login_base_from_fio("Иванов Иван Иванович") == "ivanov_ii"
    assert safe_excel_filename("Р 26-1") == "Р_26-1.xlsx"
    assert safe_excel_filename("Р26-1") == "Р_26-1.xlsx"
    h = hash_password("mypassword1")
    assert verify_password("mypassword1", h)

    await init_db_and_migrate()
    async with AsyncSessionLocal() as db:
        code = await new_unique_code(db)
        login = await new_unique_login(db, "Сидоров Пётр Алексеевич")
        u = User(
            full_name="Сидоров Пётр Алексеевич",
            fio_norm=normalize_fio("Сидоров Пётр Алексеевич"),
            code=code,
            login=login,
            group_name="Р 26-1",
            role="student",
        )
        db.add(u)
        await db.commit()
        plain_code, plain_login = code, login
        assert needs_password(u)
        assert not code_already_used(u, "web")

    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(student_router)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Активация: логин + код
        r = await client.post(
            "/api/auth/web/activate",
            json={"login": plain_login, "code": plain_code},
        )
        assert r.status_code == 200, r.text
        token = r.json()["token"]
        assert r.json()["user"]["needs_password"] is True

        # Повторная активация тем же кодом — запрещена
        r_dup = await client.post(
            "/api/auth/web/activate",
            json={"login": plain_login, "code": plain_code},
        )
        assert r_dup.status_code == 403, r_dup.text

        # set-password
        r3 = await client.post(
            "/api/auth/web/set-password",
            json={"password": "supersecret"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r3.status_code == 200, r3.text

        # login + password
        r4 = await client.post(
            "/api/auth/web/login",
            json={"login": plain_login, "password": "supersecret"},
        )
        assert r4.status_code == 200, r4.text

        token2 = r4.json()["token"]
        me = await client.get("/api/me", headers={"Authorization": f"Bearer {token2}"})
        assert me.status_code == 200, me.text
        assert me.json()["login"] == plain_login
        assert me.json()["needs_password"] is False

        # Смена логина
        new_login = plain_login + "x"
        r_login = await client.post(
            "/api/auth/web/change-login",
            json={"login": new_login},
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert r_login.status_code == 200, r_login.text
        assert r_login.json()["login"] == new_login

        # Смена пароля (со старым)
        r_pw = await client.post(
            "/api/auth/web/change-password",
            json={"old_password": "supersecret", "new_password": "newsecret1"},
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert r_pw.status_code == 200, r_pw.text
        assert (
            await client.post(
                "/api/auth/web/login",
                json={"login": new_login, "password": "newsecret1"},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/api/auth/web/login",
                json={"login": new_login, "password": "supersecret"},
            )
        ).status_code == 401

        # Сброс пароля (как делает admin endpoint): очистить hash + code_used_web
        async with AsyncSessionLocal() as db:
            u = (await db.execute(select(User).where(User.login == new_login))).scalar_one()
            u.password_hash = None
            u.code_used_web = False
            await db.commit()

        r_reset_login = await client.post(
            "/api/auth/web/activate",
            json={"login": new_login, "code": plain_code},
        )
        assert r_reset_login.status_code == 200, r_reset_login.text
        assert r_reset_login.json()["user"]["needs_password"] is True
        tok3 = r_reset_login.json()["token"]
        assert (
            await client.post(
                "/api/auth/web/set-password",
                json={"password": "afterreset1"},
                headers={"Authorization": f"Bearer {tok3}"},
            )
        ).status_code == 200

        # Код на telegram ещё можно (флаги независимы)
        async with AsyncSessionLocal() as db:
            u = (await db.execute(select(User).where(User.login == new_login))).scalar_one()
            assert code_already_used(u, "web")
            assert not code_already_used(u, "telegram")
            assert check_and_consume(u, plain_code, "telegram") is None
            await db.commit()

    print("✅ web activate / password / change-login / change-password / reset OK")


if __name__ == "__main__":
    asyncio.run(main())
