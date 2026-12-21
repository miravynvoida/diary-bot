"""MAX не подменяет Telegram: подпись initData, привязка кодом, вебхук по секрету.
Запуск: .venv/bin/python3 test_max.py
"""
import os
import tempfile

os.environ["BOT_TOKEN"] = "123456:TEST_TOKEN_FOR_MAX"
os.environ["ADMIN_IDS"] = "8411029132"
os.environ["USE_SQLITE"] = "1"
os.environ["MAX_BOT_TOKEN"] = "max-test-token"
os.environ["MAX_WEBHOOK_SECRET"] = "max-test-secret"
os.environ.pop("ALLOW_UNSIGNED_TG_ID", None)

import asyncio
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import app.core.config as cfg

cfg.DB_URL = f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/max_test.db"
cfg.IS_POSTGRES = False
cfg.MAX_BOT_TOKEN = "max-test-token"
cfg.MAX_WEBHOOK_SECRET = "max-test-secret"

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.auth import router as auth_router
from app.api.max_bot import router as max_router, wait_background
from app.api.student import router as student_router
from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.core import identity
from app.core.seed_data import seed_initial_data
from app.models.models import User
from app.services import max_api

sent: list[tuple[int, str]] = []


async def _fake_send(user_id: int, text: str, *, open_app: bool = False) -> bool:
    sent.append((user_id, text))
    return True


async def _fake_send_message(user_id: int, text: str, *, attachments=None) -> bool:
    sent.append((user_id, text))
    return True


def sign_max(user_id: int, token: str = "max-test-token") -> str:
    data = {
        "auth_date": str(int(time.time())),
        "query_id": "max-1",
        "user": json.dumps({"id": user_id, "first_name": "Max"}, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


async def main():
    from app.services.max_svc.commands import command_token, is_auth_command

    assert command_token("/auth") == "/auth"
    assert command_token("/auth@BotName") == "/auth"
    assert command_token("/auth Получить код") == "/auth"
    assert command_token("/auth\u200b") == "/auth"
    assert command_token("  /AUTH  ") == "/auth"
    assert is_auth_command("/auth Описание команды")
    assert not is_auth_command("/out")
    assert not is_auth_command("/web")
    assert not is_auth_command("/max")
    assert not is_auth_command("/tg")
    assert not is_auth_command("/schedule")

    # open_app без web_app ломал всю клавиатуру (API 400 → silent strip)
    cfg.MAX_BOT_USERNAME = "testmaxbot"
    from app.services.max_svc.buttons import menu_keyboard, _open_diary_button
    open_btn = _open_diary_button()
    assert open_btn.get("type") == "open_app" and open_btn.get("web_app") == "testmaxbot", open_btn
    kb = menu_keyboard()
    assert kb and kb[0]["type"] == "inline_keyboard"
    flat = [c for row in kb[0]["payload"]["buttons"] for c in row]
    assert any(c.get("type") == "callback" and c.get("payload") == "max:sch" for c in flat), flat
    assert any(c.get("type") == "callback" and c.get("payload") == "max:tgcode" for c in flat), flat
    assert any(c.get("type") == "callback" and c.get("payload") == "max:hw" for c in flat), flat

    class _Teacher:
        role = "teacher"

    tkb = menu_keyboard(_Teacher())
    tflat = [c for row in tkb[0]["payload"]["buttons"] for c in row]
    assert any(c.get("payload") == "max:camp" for c in tflat), tflat
    assert not any(c.get("payload") in ("max:hw", "max:grades", "max:att") for c in tflat), tflat

    from app.services.max_svc.buttons import strip_open_app_buttons
    from app.services.notify import NotifyButton, html_to_max_text
    from app.services.max_svc.service import MaxService

    assert html_to_max_text("<b>Привет</b>") == "**Привет**"
    assert html_to_max_text("**уже**") == "**уже**"
    assert html_to_max_text("<b>a*b</b>") == "**a∗b**"
    assert len(html_to_max_text("x" * 5000)) == 5000
    parts = max_api.split_text("**пара**\n" * 600)
    assert len(parts) > 1
    assert all(len(p) <= 4000 and p.count("**") % 2 == 0 for p in parts), [len(p) for p in parts]

    saved_url = cfg.WEBAPP_URL
    cfg.WEBAPP_URL = "http://not-https.local"
    stripped = strip_open_app_buttons([{
        "type": "inline_keyboard",
        "payload": {"buttons": [
            [{"type": "callback", "text": "Расписание", "payload": "max:sch"}],
            [{"type": "open_app", "text": "Дневник", "web_app": "bot"}],
        ]},
    }])
    cfg.WEBAPP_URL = saved_url
    cells = [c for row in stripped[0]["payload"]["buttons"] for c in row]
    assert any(c.get("payload") == "max:sch" for c in cells), cells
    assert any(c.get("type") == "callback" and c.get("payload") == "max:diary" for c in cells), cells
    assert not any(c.get("type") == "open_app" for c in cells), cells

    class _Resp:
        def __init__(self, status, text="{}"):
            self.status_code = status
            self.text = text
            self.content = b""

    class _FakeHttp:
        is_closed = False

        def __init__(self):
            self.posts: list[dict] = []
            self.puts: list[dict] = []

        async def post(self, url, **kw):
            self.posts.append({"url": url, "json": kw.get("json"), "params": kw.get("params")})
            body = kw.get("json") or {}
            if "markdown-fail" in (body.get("text") or "") and body.get("format"):
                return _Resp(400, "markdown parse error")
            if "attachment-fail" in (kw.get("json") or {}).get("text", "") and (kw.get("json") or {}).get("attachments"):
                return _Resp(400, "attachment rejected")
            return _Resp(200, "ok")

        async def put(self, url, **kw):
            self.puts.append({"url": url, "json": kw.get("json"), "params": kw.get("params")})
            return _Resp(200, "ok")

    fake_http = _FakeHttp()
    max_api._HTTP = fake_http
    assert await max_api.send_message(7, "**hi**")
    assert fake_http.posts[0]["json"]["format"] == "markdown"
    assert fake_http.posts[0]["json"]["text"] == "**hi**"
    before = len(fake_http.posts)
    assert await max_api.send_message(7, "markdown-fail **x**")
    retry = fake_http.posts[before:]
    assert retry[0]["json"].get("format") == "markdown"
    assert "format" not in retry[1]["json"]
    bad_kb = [{
        "type": "inline_keyboard",
        "payload": {"buttons": [
            [{"type": "callback", "text": "Ок", "payload": "max:sch"}],
            [{"type": "open_app", "text": "Дневник", "web_app": "bot"}],
        ]},
    }]
    before = len(fake_http.posts)
    cfg.WEBAPP_URL = "http://not-https.local"
    assert await max_api.send_message(7, "attachment-fail", attachments=bad_kb)
    cfg.WEBAPP_URL = saved_url
    second = fake_http.posts[before + 1]["json"]
    kept = [c for row in second["attachments"][0]["payload"]["buttons"] for c in row]
    assert any(c.get("payload") == "max:sch" for c in kept), kept
    assert await max_api.edit_message("mid-1", "**правка**", attachments=menu_keyboard())
    assert fake_http.puts[0]["params"]["message_id"] == "mid-1"
    # С клавиатурой format убираем (иначе MAX часто 400) — звёздочки тоже
    assert "format" not in fake_http.puts[0]["json"]
    assert "**" not in fake_http.puts[0]["json"]["text"]
    max_api._HTTP = None

    merged: list = []

    async def _cap(user_id, text, attachments=None):
        merged.append(attachments)
        return True

    max_api.send_message = _cap
    merge_svc = MaxService()
    await merge_svc.send_message(
        5, "меню",
        buttons=[[NotifyButton(text="Расписание", callback="max:sch")]],
        open_app=True,
    )
    merged_cells = [c for row in merged[0][0]["payload"]["buttons"] for c in row]
    assert any(c.get("payload") == "max:sch" for c in merged_cells), merged_cells
    assert any(c.get("type") in ("open_app", "link", "callback") and "дневник" in (c.get("text") or "").lower()
               for c in merged_cells), merged_cells

    max_api.send_text = _fake_send
    max_api.send_message = _fake_send_message
    await init_db_and_migrate()
    async with AsyncSessionLocal() as s:
        await seed_initial_data(s)
        students = (await s.execute(select(User).where(User.role == "student").order_by(User.id))).scalars().all()
        student, other = students[0], students[1]
        code = await identity.create_link_code(s, student)
        fio, sid = student.full_name, student.id
        other_fio, other_code, other_id = other.full_name, other.code, other.id

    app = FastAPI()
    app.include_router(student_router)
    app.include_router(auth_router)
    app.include_router(max_router)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        init_data = sign_max(4242)
        r = await c.get("/api/me", headers={"X-Max-Init-Data": init_data})
        assert r.status_code == 401 and r.json()["detail"]["error_code"] == "ERR_AUTH_MAX_NOT_LINKED", r.text
        r = await c.get("/api/me", headers={"X-Max-Init-Data": sign_max(4242, token="other")})
        assert r.status_code == 401 and r.json()["detail"]["error_code"] == "ERR_AUTH_INVALID_HASH", r.text

        r = await c.post("/api/max/webhook", json={"update_type": "bot_started", "user": {"user_id": 4242}})
        assert r.status_code == 401, r.text
        r = await c.post(
            "/api/max/webhook",
            json={"update_type": "message_created", "message": {"sender": {"user_id": 4242}, "body": {"text": code}}},
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        assert r.status_code == 200, r.text
        await wait_background()
        assert any("Готово" in text for _, text in sent), sent

        r = await c.get("/api/me", headers={"X-Max-Init-Data": init_data})
        assert r.status_code == 200 and r.json()["full_name"] == fio, r.text

        # тот же код второй раз не привязывает другого
        r = await c.post(
            "/api/max/webhook",
            json={"update_type": "message_created", "message": {"sender": {"user_id": 9999}, "body": {"text": code}}},
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        assert r.status_code == 200
        await wait_background()
        r = await c.get("/api/me", headers={"X-Max-Init-Data": sign_max(9999)})
        assert r.status_code == 401

        # мини-приложение: ФИО + личный код другого студента
        r = await c.post(
            "/api/auth/max/link",
            json={"fio": other_fio, "code": other_code},
            headers={"X-Max-Init-Data": sign_max(7777)},
        )
        assert r.status_code == 200, r.text
        r = await c.get("/api/me", headers={"X-Max-Init-Data": sign_max(7777)})
        assert r.status_code == 200 and r.json()["id"] == other_id, r.text
        # первый студент остаётся на своём MAX-аккаунте
        r = await c.get("/api/me", headers={"X-Max-Init-Data": init_data})
        assert r.status_code == 200 and r.json()["id"] == sid, r.text

        # --- join_<token> deep-link (bot_started payload) → roster → auto-approve ---
        from app.models.models import Group, UserIdentity
        from app.services import join as joinsvc

        sent.clear()
        async with AsyncSessionLocal() as s:
            free: list = []
            for g in (await s.execute(select(Group))).scalars().all():
                free = await joinsvc.roster(s, g.name)
                if free:
                    break
            assert free, "нужен свободный студент без TG/MAX"
            slot = free[0]
            g = await joinsvc.ensure_invite(s, slot.group_name)
            g.join_mode = "auto"
            await s.commit()
            token, slot_id, slot_fio = g.invite_token, slot.id, slot.full_name

        r = await c.post(
            "/api/max/webhook",
            json={
                "update_type": "bot_started",
                "user": {"user_id": 5555},
                "payload": f"join_{token}",
            },
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        assert r.status_code == 200, r.text
        await wait_background()
        assert any("Выбери себя" in t or "списке" in t.lower() or "Привет" in t for _, t in sent), sent

        sent.clear()
        r = await c.post(
            "/api/max/webhook",
            json={
                "update_type": "message_callback",
                "callback": {
                    "callback_id": "cb1",
                    "user": {"user_id": 5555},
                    "payload": f"max:join:p:{token}:{slot_id}",
                },
            },
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        assert r.status_code == 200, r.text
        await wait_background()
        assert any("Готово" in t for _, t in sent), sent
        assert any("Средний балл" in t for _, t in sent), sent

        r = await c.get("/api/me", headers={"X-Max-Init-Data": sign_max(5555)})
        assert r.status_code == 200 and r.json()["full_name"] == slot_fio, r.text
        async with AsyncSessionLocal() as s:
            ident = (await s.execute(
                select(UserIdentity).where(UserIdentity.provider == "max", UserIdentity.external_id == "5555")
            )).scalar_one_or_none()
            assert ident and ident.user_id == slot_id

        # /start и «привет» не тратят лимит; штраф только за неудачный код
        from app.core.identity import login_limiter
        login_limiter.reset()
        sent.clear()
        for greeting in ("/start", "привет", "/help", "/menu", ""):
            r = await c.post(
                "/api/max/webhook",
                json={"update_type": "message_created", "message": {"sender": {"user_id": 31337}, "body": {"text": greeting}}},
                headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
            )
            assert r.status_code == 200, r.text
            await wait_background()
        assert sent and all("Слишком много" not in t for _, t in sent), sent
        assert all("/tg" not in t.split("Как войти:")[-1] or "после входа" in t for _, t in sent), sent
        sent.clear()
        for _ in range(8):
            r = await c.post(
                "/api/max/webhook",
                json={"update_type": "message_created", "message": {"sender": {"user_id": 31337}, "body": {"text": "00000000"}}},
                headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
            )
            await wait_background()
        assert any("Неверный код" in t for _, t in sent), sent
        assert all("Слишком много" not in t for _, t in sent), sent
        sent.clear()
        r = await c.post(
            "/api/max/webhook",
            json={"update_type": "message_created", "message": {"sender": {"user_id": 31337}, "body": {"text": "11111111"}}},
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        await wait_background()
        assert any("Слишком много" in t for _, t in sent), sent
        sent.clear()
        r = await c.post(
            "/api/max/webhook",
            json={"update_type": "message_created", "message": {"sender": {"user_id": 31337}, "body": {"text": "/start"}}},
            headers={"X-Max-Bot-Api-Secret": "max-test-secret"},
        )
        await wait_background()
        assert any("Как войти" in t for _, t in sent), sent
        assert all("Слишком много" not in t for _, t in sent), sent
        login_limiter.reset()

    print("✅ MAX: подпись, вебхук, привязка и join_<token> работают.")


if __name__ == "__main__":
    asyncio.run(main())
