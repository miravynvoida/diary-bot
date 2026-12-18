"""Мульти-платформа (Telegram / сайт) и статистика создателей.
Запуск: python3 test_platforms.py   (временная SQLite, боевой режим подписей)."""
import os

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_PLATFORMS"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["OWNER_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)
os.environ.pop("WEB_LOGIN_ENABLED", None)

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
from urllib.parse import urlencode

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/plat_test.db"
cfg.IS_POSTGRES = False

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.api.auth as auth_api
from app.api.auth import router as auth_router
from app.api.owner import router as owner_router
from app.api.student import router as student_router
from app.core import identity
from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.core.seed_data import seed_initial_data
from app.models.models import AuthSession, UsageEvent, User, UserIdentity
from app.services.usage import record_bot_event

OWNER = 8411029132
TG_A, TG_B, TG_STAR, TG_ADM2 = 720000001, 720000002, 720000003, 720000004
UA_PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
UA_DESKTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def tg_headers(uid: int) -> dict:
    data = {"auth_date": str(int(time.time())), "query_id": "A", "user": json.dumps({"id": uid}, separators=(",", ":"))}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", cfg.BOT_TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return {"X-Tg-Init-Data": urlencode(data)}


async def main():
    # --- разбор User-Agent ---
    assert identity.parse_user_agent(UA_PHONE)[:2] == ("mobile", "iOS")
    assert identity.parse_user_agent(UA_DESKTOP) == ("desktop", "Windows", "Chrome")
    assert identity.parse_user_agent("")[0] == "unknown"
    assert identity.build_client_info("telegram", "", "android").device == "mobile"
    assert identity.build_client_info("telegram", "", "tdesktop").device == "desktop"
    assert identity.build_client_info("web", UA_DESKTOP).source == "site"

    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        await load_registry(s)
        g1 = (await s.execute(select(User).where(User.group_name == "Р 26-1", User.role == "student").order_by(User.id))).scalars().all()
        g2 = (await s.execute(select(User).where(User.group_name == "Р 26-2", User.role == "student").order_by(User.id))).scalars().all()
        a, b, star = g1[0], g1[1], g1[2]
        a.tg_id, b.tg_id = TG_A, TG_B
        star.tg_id, star.role = TG_STAR, "starosta"
        adm2 = User(full_name="Второй Админ", fio_norm="второй админ", group_name="all", role="admin", tg_id=TG_ADM2, code="ADM222")
        s.add(adm2)
        c, d = g2[0], g2[1]
        d.tg_id = 720000010
        await s.commit()
        ids = dict(a=a.id, b=b.id, c=c.id, d=d.id)
        a_fio, a_code = a.full_name, a.code
        c_fio, c_code = c.full_name, c.code
        b_obj_id = b.id

    app = FastAPI()
    for r in (auth_router, owner_router, student_router):
        app.include_router(r)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        # --- конфиг и выключенный вход на сайте ---
        cfgj = (await http.get("/api/auth/config")).json()
        assert cfgj["telegram"] and cfgj.get("max") is False and cfgj["web_login"] is False, cfgj
        assert "vk" not in cfgj
        r = await http.post("/api/auth/web/login", json={"fio": a_fio, "code": a_code})
        assert r.status_code == 403, "вход на сайте выключен по умолчанию"
        assert (await http.get("/api/me")).status_code == 401

        # --- вход на сайте: ФИО + код ---
        auth_api.WEB_LOGIN_ENABLED = True
        identity.login_limiter.reset()
        r = await http.post("/api/auth/web/login", json={"fio": a_fio, "code": "WRONG1"}, headers={"user-agent": UA_DESKTOP})
        assert r.status_code == 401 and "Неверное ФИО или код" in json.dumps(r.json(), ensure_ascii=False), r.text
        r = await http.post("/api/auth/web/login", json={"fio": a_fio.upper(), "code": a_code.lower()}, headers={"user-agent": UA_DESKTOP})
        assert r.status_code == 200, r.text
        token = r.json()["token"]
        web = {"Authorization": f"Bearer {token}", "user-agent": UA_DESKTOP}
        me = (await http.get("/api/me", headers=web)).json()
        assert me["id"] == ids["a"] and me["is_owner"] is False
        # токен в БД хранится только хэшем
        async with AsyncSessionLocal() as s:
            row = (await s.execute(select(AuthSession))).scalars().first()
            assert row.token_hash != token and len(row.token_hash) == 64
        assert (await http.get("/api/me", headers={"Authorization": "Bearer fake"})).status_code == 401
        # чужой код и чужое ФИО
        r = await http.post("/api/auth/web/login", json={"fio": a_fio, "code": c_code})
        assert r.status_code == 401
        # перебор кодов упирается в лимит
        identity.login_limiter.reset()
        codes = [await http.post("/api/auth/web/login", json={"fio": a_fio, "code": f"BAD{i:03d}"}) for i in range(10)]
        assert any(x.status_code == 429 for x in codes), "должен сработать лимит попыток"
        identity.login_limiter.reset()

        # --- одноразовый код из бота → сайт ---
        r = await http.post("/api/auth/link-code", headers=tg_headers(TG_B))
        assert r.status_code == 200 and len(r.json()["code"]) == 8, r.text
        code = r.json()["code"]
        r = await http.post("/api/auth/web/exchange", json={"code": code})
        assert r.status_code == 200 and r.json()["user"]["id"] == b_obj_id, r.text
        r = await http.post("/api/auth/web/exchange", json={"code": code})
        assert r.status_code == 401, "одноразовый код нельзя использовать повторно"
        # новый код гасит предыдущий
        c1 = (await http.post("/api/auth/link-code", headers=tg_headers(TG_B))).json()["code"]
        c2 = (await http.post("/api/auth/link-code", headers=tg_headers(TG_B))).json()["code"]
        assert (await http.post("/api/auth/web/exchange", json={"code": c1})).status_code == 401
        assert (await http.post("/api/auth/web/exchange", json={"code": c2})).status_code == 200

        # --- сессии: список, выход, отзыв ---
        ident = (await http.get("/api/auth/identities", headers=web)).json()
        assert ident["telegram"] is True and ident.get("max") is False and "vk" not in ident and len(ident["sessions"]) >= 1
        sid = ident["sessions"][0]["id"]
        other = {"Authorization": f"Bearer {(await http.post('/api/auth/web/exchange', json={'code': (await http.post('/api/auth/link-code', headers=tg_headers(TG_B))).json()['code']})).json()['token']}"}
        assert (await http.delete(f"/api/auth/sessions/{sid}", headers=other)).status_code == 404, "чужую сессию завершить нельзя"
        assert (await http.post("/api/auth/logout", headers=web)).status_code == 200
        assert (await http.get("/api/me", headers=web)).status_code == 401, "после выхода токен мёртв"

        # --- VK endpoints removed ---
        assert (await http.post("/api/auth/vk/link", json={"code": "12345678"})).status_code == 404
        assert (await http.delete("/api/auth/identities/vk", headers=tg_headers(TG_A))).status_code == 404

        # --- блокировка действует на всех платформах ---
        code = (await http.post("/api/auth/link-code", headers=tg_headers(TG_B))).json()["code"]
        blocked_web = {"Authorization": f"Bearer {(await http.post('/api/auth/web/exchange', json={'code': code})).json()['token']}"}
        async with AsyncSessionLocal() as s:
            (await s.get(User, b_obj_id)).is_blocked = True
            await s.commit()
        assert (await http.get("/api/me", headers=blocked_web)).status_code == 403
        async with AsyncSessionLocal() as s:
            (await s.get(User, b_obj_id)).is_blocked = False
            await s.commit()

        # --- статистика: наполняем события через реальные пути ---
        async with AsyncSessionLocal() as s:
            await s.execute(UsageEvent.__table__.delete())
            await s.commit()
        # студент A (Р 26-1): Telegram Mini App с телефона ×3, затем сайт с десктопа ×1
        for _ in range(3):
            assert (await http.post("/api/track-visit", params={"tg_platform": "android"}, headers={**tg_headers(TG_A), "user-agent": UA_PHONE})).status_code == 200
        r = await http.post("/api/auth/web/login", json={"fio": a_fio, "code": a_code}, headers={"user-agent": UA_DESKTOP})
        web_a = {"Authorization": f"Bearer {r.json()['token']}", "user-agent": UA_DESKTOP}
        assert (await http.post("/api/track-visit", headers=web_a)).status_code == 200
        # студент D (Р 26-2): только бот — 6 действий в одну сессию
        async with AsyncSessionLocal() as s:
            d_user = await s.get(User, ids["d"])
        for _ in range(6):
            await record_bot_event(d_user)
        async with AsyncSessionLocal() as s:
            bot_ev = (await s.execute(select(UsageEvent).where(UsageEvent.kind == "bot"))).scalars().all()
            assert len(bot_ev) == 6 and sum(e.is_session for e in bot_ev) == 1, "вход в боте = первое действие после паузы"
            assert all(e.group_name == "Р 26-2" for e in bot_ev)

        # --- доступ к статистике: только создатели ---
        for who, h in (("студент", tg_headers(TG_A)), ("староста", tg_headers(TG_STAR)), ("админ потока", tg_headers(TG_ADM2)), ("сайт", web_a)):
            r = await http.get("/api/owner/stats/overview", headers=h)
            assert r.status_code == 403, f"{who} не должен видеть статистику: {r.status_code}"
        assert (await http.get("/api/owner/stats/overview")).status_code == 401
        assert (await http.get("/api/me", headers=tg_headers(OWNER))).json()["is_owner"] is True

        ow = tg_headers(OWNER)
        ov = (await http.get("/api/owner/stats/overview", params={"days": 7}, headers=ow)).json()
        pl = {p["platform"]: p for p in ov["platforms"]}
        assert set(pl) == {"telegram", "max", "web"}
        assert "vk" not in pl
        assert pl["telegram"]["users"] == 2 and pl["telegram"]["entries"] == 3 + 1, pl["telegram"]  # A (miniapp) + D (бот)
        assert pl["web"]["users"] == 1 and pl["web"]["entries"] == 2, pl["web"]   # login + open
        assert pl["max"]["users"] == 0 and pl["max"]["entries"] == 0, pl["max"]
        assert ov["totals"]["active_users"] == 2 and ov["totals"]["inactive_users"] >= 1
        assert pl["telegram"]["exclusive_users"] == 1, "D сидит только в Telegram"
        assert ov["totals"]["linked"]["max"] == 0
        src = {(x["platform"], x["source"]): x for x in ov["by_source"]}
        assert ("telegram", "bot") in src and ("telegram", "miniapp") in src and ("web", "site") in src
        dev = {x["device"] for x in ov["devices"]}
        assert {"mobile", "desktop"} <= dev, ov["devices"]
        assert len(ov["daily"]) == 8 and sum(x["entries"] for x in ov["daily"]) == sum(p["entries"] for p in ov["platforms"])
        assert sum(ov["hours_msk"]) == sum(p["entries"] for p in ov["platforms"])
        assert ov["totals"]["dau"] == 2

        gr = (await http.get("/api/owner/stats/groups", headers=ow)).json()
        stream = gr["streams"][0]
        by_group = {g["group"]: g for g in stream["groups"]}
        assert by_group["Р 26-1"]["events"] == 3 + 2 and by_group["Р 26-1"]["bot_events"] == 0
        assert by_group["Р 26-2"]["events"] == 6 and by_group["Р 26-2"]["bot_events"] == 6
        assert stream["groups"][0]["group"] == "Р 26-1", "группы отсортированы по активности"
        assert by_group["Р 26-1"]["active_users"] == 1 and by_group["Р 26-1"]["by_platform"] == {"telegram": 1, "web": 1}
        assert by_group["Р 26-1"]["linked_max"] == 0
        assert "linked_vk" not in by_group["Р 26-1"]

        feed = (await http.get("/api/owner/stats/logins", params={"limit": 50}, headers=ow)).json()["items"]
        assert len(feed) == 6, len(feed)  # входы: A — 3 telegram + 2 сайт, D — 1 в боте
        assert {"user", "group", "platform", "source", "device", "os", "browser", "at"} <= set(feed[0])
        only_web = (await http.get("/api/owner/stats/logins", params={"platform": "web"}, headers=ow)).json()["items"]
        assert only_web and all(x["platform"] == "web" for x in only_web)
        all_ev = (await http.get("/api/owner/stats/logins", params={"only_entries": "false", "limit": 200}, headers=ow)).json()["items"]
        assert len(all_ev) == len(feed) + 5

        users = (await http.get("/api/owner/stats/users", params={"group": "Р 26-1"}, headers=ow)).json()
        assert users["items"][0]["full_name"] == a_fio and users["items"][0]["platforms"] == ["telegram", "web"]
        inactive = (await http.get("/api/owner/stats/users", params={"inactive_only": "true"}, headers=ow)).json()
        assert all(i["events"] == 0 for i in inactive["items"]) and inactive["total"] > 0

        # --- удаление студента убирает его доступы на других платформах ---
        from app.api.admin import delete_student
        async with AsyncSessionLocal() as s:
            s.add(UserIdentity(user_id=ids["c"], provider="max", external_id="999001"))
            await s.commit()
            assert (await s.execute(select(UserIdentity).where(UserIdentity.user_id == ids["c"]))).scalars().first()
            owner_user = (await s.execute(select(User).where(User.tg_id == OWNER))).scalar_one_or_none()
            await delete_student(student_id=ids["c"], user=owner_user, db=s)
            assert not (await s.execute(select(UserIdentity).where(UserIdentity.user_id == ids["c"]))).scalars().first()
    print("✅ Платформы (сайт/Telegram/MAX), привязка, сессии и статистика создателей — OK")


asyncio.run(main())
