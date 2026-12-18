#!/usr/bin/env python3
"""Нагрузочный тест «Электронного деканата ВВФ МТУСИ»: сотни виртуальных студентов «кликают» по Mini App.

Что делает виртуальный студент (повторяет то, что реально шлёт фронт `new-site`):
  1. Открывает приложение: `GET /` (+ статика `/assets/*` для «холодного» кеша), `/api/auth/config`, `/api/me`,
     `/api/track-visit` и пачку из ~11 параллельных запросов (предметы, ДЗ, новости, материалы, тикеты, расписание,
     оценки, посещаемость, средний балл…) — это ровно `loadGroupData` из `JournalContext.tsx`.
  2. Дальше в цикле, с паузами «на подумать», нажимает вкладки: оценки, расписание (соседние недели), ДЗ (+ архив и
     отметка «выполнено»), опрос посещаемости (4 кнопки + причина, сброс и переответ), окно «будущие пары»,
     стипендия, настройки (тема/уведомления), новости/методички, тикеты.

Что собирает (для каждого запроса):
  • TTFB (до заголовков ответа) и полное время ответа; размер ответа; код HTTP или тип сетевой ошибки;
  • сводка: RPS, ошибки, p50/p90/p95/p99/max — общая, по каждому эндпоинту, по времени (бакеты);
  • «время открытия экрана» целиком (OPEN_APP) — то, что чувствует человек;
  • «пульс» сервера: отдельный опрос `/health` раз в секунду (при блокировке event loop сервера он ползёт вверх);
  • лаг самого генератора нагрузки (если он большой — упирается тестер, а не сервер);
  • точка деградации: при скольких одновременных пользователях p95 впервые превысил порог.
  Отчёты: консоль + `loadtest_reports/loadtest_<время>.json`, `*_endpoints.csv`, `*_timeline.csv` (+ `*_raw.csv`, `--raw`).

Запуск (из корня проекта):
  # 0) отдельный тестовый сервер: свой SQLite и БЕЗ BOT_TOKEN (иначе планировщик начнёт слать сообщения фейковым tg_id)
  USE_SQLITE=1 BOT_TOKEN= PORT=3100 python3 run.py
  # 1) завести 800 тестовых студентов в БД этого сервера (раздаются по группам поровну, уведомления у них выключены)
  python3 scripts/loadtest.py seed --users 800
  # 2) нагрузка: 800 человек, вход растянут на 60 с, затем 3 минуты работы
  python3 scripts/loadtest.py run --base-url http://localhost:3100 --users 800 --ramp 60 --duration 180
  #    «утренний опрос»: все разом бросаются отвечать на опрос посещаемости
  python3 scripts/loadtest.py run --users 800 --profile attendance_rush --ramp 20 --duration 60
  # 3) убрать за собой (удаляет тестовых студентов и их оценки/ответы/статистику входов)
  python3 scripts/loadtest.py cleanup

Если сервер запущен с подписью Telegram (BOT_TOKEN задан, без ALLOW_UNSIGNED_TG_ID), передайте тот же токен:
  BOT_TOKEN=123:ABC python3 scripts/loadtest.py run ...   — скрипт сам подпишет initData для каждого студента.
НЕ запускайте на боевой БД с реальными студентами без необходимости: тест пишет данные (ответы опроса, настройки).
Зависимости: только httpx (есть в requirements.txt); для seed/cleanup скрипт импортирует приложение из корня проекта.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import hmac
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import urlencode, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TG_BASE = 7_000_000_000  # tg_id тестовых студентов: BASE + номер (реальные id Telegram много меньше)
FIO_PREFIX = "loadtest "          # fio_norm тестовых студентов — по нему cleanup находит «своих»
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


# ═════════════════════════════ утилиты статистики ═════════════════════════════

def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def summarize(values: list[float]) -> dict:
    """Секунды → словарь в миллисекундах."""
    v = sorted(values)
    if not v:
        return {"n": 0, "avg": 0.0, "p50": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    return {
        "n": len(v),
        "avg": sum(v) / len(v) * 1000,
        "p50": pct(v, 50) * 1000,
        "p90": pct(v, 90) * 1000,
        "p95": pct(v, 95) * 1000,
        "p99": pct(v, 99) * 1000,
        "max": v[-1] * 1000,
    }


def fmt_ms(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") if x >= 100 else f"{x:.1f}"


# ═════════════════════════════ сбор метрик ═════════════════════════════

class Sample:
    __slots__ = ("t", "name", "status", "ttfb", "total", "size", "err", "kind")

    def __init__(self, t, name, status, ttfb, total, size, err, kind="http"):
        self.t, self.name, self.status, self.ttfb, self.total, self.size, self.err, self.kind = (
            t, name, status, ttfb, total, size, err, kind,
        )

    @property
    def failed(self) -> bool:
        return self.err is not None or self.status == 0 or self.status >= 400


class Stats:
    def __init__(self):
        self.http: list[Sample] = []      # запросы виртуальных студентов
        self.probe: list[Sample] = []     # опрос /health
        self.journeys: dict[str, list[float]] = defaultdict(list)  # составные операции (OPEN_APP…)
        self.journey_fail: Counter = Counter()
        self.script_errors: Counter = Counter()
        self.failed_users = 0
        self.opened_users = 0
        self.lag: list[float] = []
        self.active_peak: dict[int, int] = defaultdict(int)  # бакет → макс. активных пользователей


class Resp:
    __slots__ = ("status", "data", "ok")

    def __init__(self, status: int, data, ok: bool):
        self.status, self.data, self.ok = status, data, ok


def make_init_data(bot_token: str, tg_id: int, name: str) -> str:
    """Подписанный initData как у Telegram WebApp (HMAC-SHA256, секрет = HMAC('WebAppData', bot_token))."""
    user = json.dumps({"id": tg_id, "first_name": name, "username": f"lt{tg_id}"}, separators=(",", ":"), ensure_ascii=False)
    params = {"auth_date": str(int(time.time())), "query_id": f"AAH{tg_id}", "user": user}
    check = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    params["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(params)


# ═════════════════════════════ профили поведения ═════════════════════════════

PROFILES = {
    # обычный учебный день: смесь вкладок
    "normal": {
        "grades": 14, "schedule": 20, "homework": 20, "attendance": 12, "upcoming": 8,
        "scholarship": 5, "settings": 4, "news": 6, "tickets": 3, "refresh": 4,
    },
    # пик «утреннего опроса»: бот прислал уведомление — почти все сразу идут отвечать на опрос
    "attendance_rush": {
        "attendance": 70, "schedule": 10, "homework": 8, "grades": 5, "refresh": 4, "news": 3,
    },
}


# ═════════════════════════════ виртуальный студент ═════════════════════════════

class Run:
    """Общее состояние прогона."""

    def __init__(self, cfg, client, stats: Stats):
        self.cfg, self.client, self.stats = cfg, client, stats
        self.t0 = time.perf_counter()
        self.end_at = cfg.ramp + cfg.duration
        self.active = 0
        self.assets: list[str] | None = None
        self.stop = False

    def now(self) -> float:
        return time.perf_counter() - self.t0

    def should_stop(self) -> bool:
        return self.stop or self.now() >= self.end_at


class VUser:
    def __init__(self, idx: int, run: Run, rng: random.Random):
        self.idx, self.run, self.rng = idx, run, rng
        self.cfg = run.cfg
        self.tg_id = self.cfg.tg_id_base + idx
        self.init_data = (
            make_init_data(self.cfg.bot_token, self.tg_id, f"LT{idx}") if self.cfg.bot_token else None
        )
        self.me_id: int | None = None
        self.group = ""
        self.cur_week = 1
        self.subject_ids: list[int] = []
        self.homework: list[dict] = []
        weights = PROFILES[self.cfg.profile]
        self.action_names = list(weights)
        self.action_weights = [weights[n] for n in self.action_names]

    # ---------- HTTP ----------

    async def call(self, method: str, path: str, name: str | None = None, *, params: dict | None = None,
                   body: dict | None = None, ok_codes: set[int] | None = None, auth: bool = True,
                   raw: bool = False) -> Resp:
        run, stats = self.run, self.run.stats
        q = dict(params or {})
        headers = {}
        if auth:
            if self.init_data:
                headers["X-Tg-Init-Data"] = self.init_data
            else:
                q["tg_id"] = self.tg_id
        name = name or f"{method} {path}"
        t_start = run.now()
        t0 = time.perf_counter()
        status, size, ttfb, err, data = 0, 0, 0.0, None, None
        try:
            async with run.client.stream(method, self.cfg.base + path, params=q or None, json=body, headers=headers) as r:
                ttfb = time.perf_counter() - t0
                content = await r.aread()
                status, size = r.status_code, len(content)
                if raw:
                    data = content.decode("utf-8", "replace")
                elif content and "json" in r.headers.get("content-type", ""):
                    try:
                        data = json.loads(content)
                    except ValueError:
                        data = None
        except Exception as e:  # таймауты, сброс соединения, исчерпание пула…
            err = type(e).__name__
        total = time.perf_counter() - t0
        ok = err is None and (status in ok_codes if ok_codes is not None else 200 <= status < 400)
        # «не ошибка, но ожидаемый код» (напр. 403 у выключенной функции) в статистике не считаем сбоем
        sample_status = status
        sample_err = err
        if err is None and ok_codes is not None and status in ok_codes and status >= 400:
            sample_status = 200  # ожидаемо
        stats.http.append(Sample(t_start, name, sample_status, ttfb, total, size, sample_err))
        return Resp(status, data, ok)

    async def think(self):
        await asyncio.sleep(self.rng.uniform(self.cfg.think_min, self.cfg.think_max))

    # ---------- открытие приложения ----------

    async def open_app(self) -> bool:
        run, stats = self.run, self.run.stats
        t0 = time.perf_counter()
        ok_all = True

        page = await self.call("GET", "/", "GET / (index.html)", auth=False, raw=True)
        ok_all &= page.ok
        if run.assets is None and page.ok and isinstance(page.data, str):
            run.assets = sorted(set(re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.data)))
        if run.assets and self.rng.random() < self.cfg.cold_cache:
            res = await asyncio.gather(*(
                self.call("GET", a, "GET /assets/* (js/css)", auth=False, raw=True) for a in run.assets
            ))
            ok_all &= all(r.ok for r in res)

        await self.call("GET", "/api/auth/config", auth=False)
        me = await self.call("GET", "/api/me")
        if not me.ok or not isinstance(me.data, dict) or "id" not in me.data:
            stats.journey_fail["OPEN_APP"] += 1
            return False
        self.me_id = me.data["id"]
        self.group = me.data.get("group_name") or ""
        await self.call("POST", "/api/track-visit", params={"tg_platform": "android"})

        g = {"group": self.group}
        results = await asyncio.gather(
            self.call("GET", "/api/subjects", params=g),
            self.call("GET", "/api/homework", params=g),
            self.call("GET", "/api/announcements", params=g),
            self.call("GET", "/api/materials", params=g, ok_codes={200, 403}),
            self.call("GET", "/api/tickets", params=g, ok_codes={200, 403}),
            self._schedule_current(),
            self.call("GET", "/api/group-stats", params={"group_name": self.group}),
            self.call("GET", "/api/me", "GET /api/me?group", params=g),
            self.call("GET", "/api/student/overview", params={"user_id": self.me_id}),
            self.call("GET", "/api/attendance/today", ok_codes={200, 403}),
            self.call("GET", "/api/scholarship", ok_codes={200, 403}),
        )
        ok_all &= all(r.ok for r in results)
        subjects, homework = results[0], results[1]
        if isinstance(subjects.data, list):
            self.subject_ids = [s["id"] for s in subjects.data if isinstance(s, dict) and "id" in s]
        if isinstance(homework.data, dict):
            self.homework = [h for h in homework.data.get("items", []) if isinstance(h, dict) and "id" in h]

        dt = time.perf_counter() - t0
        if ok_all:
            stats.journeys["OPEN_APP"].append(dt)
            stats.opened_users += 1
        else:
            stats.journey_fail["OPEN_APP"] += 1
        return True  # частичные ошибки уже видны в таблице эндпоинтов; студент продолжает работать

    async def _schedule_current(self) -> Resp:
        weeks = await self.call("GET", "/api/schedule/weeks")
        if weeks.ok and isinstance(weeks.data, dict):
            self.cur_week = int(weeks.data.get("current_week") or 1)
        return await self.call("GET", f"/api/schedule/week/{self.cur_week}", "GET /api/schedule/week/{n}",
                               params={"group": self.group})

    # ---------- действия (клики по вкладкам) ----------

    async def act_grades(self):
        await asyncio.gather(
            self.call("GET", "/api/student/overview", params={"user_id": self.me_id}),
            self.call("GET", "/api/group-stats", params={"group_name": self.group}),
        )

    async def act_schedule(self):
        week = min(16, max(1, self.cur_week + self.rng.choice([-1, 0, 0, 1, 1, 2])))
        await self.call("GET", f"/api/schedule/week/{week}", "GET /api/schedule/week/{n}", params={"group": self.group})
        if self.rng.random() < 0.3:
            await self.call("GET", "/api/schedule/weeks")

    async def act_homework(self):
        r = await self.call("GET", "/api/homework", params={"group": self.group})
        if r.ok and isinstance(r.data, dict):
            self.homework = [h for h in r.data.get("items", []) if isinstance(h, dict) and "id" in h]
        if self.rng.random() < 0.4:
            await self.call("GET", "/api/homework", "GET /api/homework?archived", params={"group": self.group, "archived": "true"})
        if self.homework and self.rng.random() < 0.35:
            hw = self.rng.choice(self.homework)
            done = not bool(hw.get("is_done"))
            res = await self.call("POST", f"/api/homework/{hw['id']}/done", "POST /api/homework/{id}/done", body={"done": done})
            if res.ok:
                hw["is_done"] = done

    async def act_upcoming(self):
        if not self.subject_ids:
            return
        await self.call("GET", "/api/schedule/upcoming", params={
            "subject_id": self.rng.choice(self.subject_ids), "group": self.group, "limit": 10,
        })

    async def act_attendance(self):
        r = await self.call("GET", "/api/attendance/today", ok_codes={200, 403})
        if not r.ok or not isinstance(r.data, dict) or r.status == 403:
            return
        if r.data.get("submitted"):
            if self.rng.random() < 0.5:
                return  # просто посмотрел свой ответ
            await self.call("DELETE", "/api/attendance/today")
        pairs_today = [l["pair_no"] for l in r.data.get("lessons", []) if isinstance(l, dict) and "pair_no" in l]
        status = self.rng.choices(["full", "late", "partial", "none"], weights=[62, 12, 10, 16])[0]
        body: dict = {"status": status}
        if status in ("late", "partial"):
            if not pairs_today:
                body = {"status": "full"}
            else:
                k = self.rng.randint(1, max(1, min(2, len(pairs_today)) if status == "late" else max(1, len(pairs_today) - 1)))
                body["pairs"] = sorted(self.rng.sample(pairs_today, min(k, len(pairs_today))))
        if status == "none":
            reasons = r.data.get("reasons") or ["Заболел", "К врачу", "Мероприятие"]
            roll = self.rng.random()
            if roll < 0.55:
                body["reason"] = self.rng.choice(reasons)
            elif roll < 0.7:
                body["reason"] = "Семейные обстоятельства"
            # иначе — без причины (необязательна)
        await self.call("POST", "/api/attendance/submit", "POST /api/attendance/submit", body=body)

    async def act_scholarship(self):
        await self.call("GET", "/api/scholarship", ok_codes={200, 403})

    async def act_settings(self):
        patch = self.rng.choice([
            {"theme": self.rng.choice(["dark", "light"])},
            {"quiet": self.rng.random() < 0.5},
            {"notify_next_pair": True, "next_pair_min": self.rng.choice([5, 10, 15, 30])},
            {"notify_tomorrow": self.rng.random() < 0.5},
        ])
        await self.call("POST", "/api/settings", body=patch)

    async def act_news(self):
        g = {"group": self.group}
        await asyncio.gather(
            self.call("GET", "/api/announcements", params=g),
            self.call("GET", "/api/materials", params=g, ok_codes={200, 403}),
        )

    async def act_tickets(self):
        await self.call("GET", "/api/tickets", params={"group": self.group}, ok_codes={200, 403})
        if self.cfg.tickets and self.rng.random() < 0.3:
            await self.call("POST", "/api/tickets", body={
                "category": self.rng.choice(["grades", "schedule", "technical", "other"]),
                "subject": f"Нагрузочный тест {self.idx}", "message": "Автоматическое обращение нагрузочного теста.",
            }, ok_codes={200, 201, 403})

    async def act_refresh(self):
        await asyncio.gather(
            self.call("GET", "/api/me", "GET /api/me?group", params={"group": self.group}),
            self.call("POST", "/api/track-visit", params={"tg_platform": "android"}),
        )

    # ---------- жизненный цикл ----------

    async def lifecycle(self, start_delay: float):
        run, stats = self.run, self.run.stats
        await asyncio.sleep(start_delay)
        if run.should_stop():
            return
        run.active += 1
        try:
            if not await self.open_app():
                stats.failed_users += 1
                return
            if self.cfg.profile == "attendance_rush":
                await asyncio.sleep(self.rng.uniform(0.2, 1.5))
                await self._safe(self.act_attendance)
            while not run.should_stop():
                await self.think()
                if run.should_stop():
                    break
                name = self.rng.choices(self.action_names, weights=self.action_weights)[0]
                await self._safe(getattr(self, f"act_{name}"))
        finally:
            run.active -= 1

    async def _safe(self, fn):
        try:
            await fn()
        except Exception as e:  # ошибка скрипта (не сервера) — считаем отдельно, студент продолжает
            self.run.stats.script_errors[f"{fn.__name__}: {type(e).__name__}: {str(e)[:80]}"] += 1


# ═════════════════════════════ фоновые наблюдатели ═════════════════════════════

async def health_probe(run: Run, interval: float = 1.0):
    """Пульс сервера: отдельный лёгкий запрос раз в секунду. Растёт, когда сервер (один процесс!) занят."""
    base = run.cfg.base
    while not run.should_stop():
        t0 = time.perf_counter()
        status, err, size = 0, None, 0
        try:
            r = await run.client.get(base + "/health")
            status, size = r.status_code, len(r.content)
        except Exception as e:
            err = type(e).__name__
        dt = time.perf_counter() - t0
        run.stats.probe.append(Sample(run.now(), "GET /health (пульс)", status, dt, dt, size, err, "probe"))
        await asyncio.sleep(interval)


async def lag_monitor(run: Run):
    """Лаг event loop самого тестера: если он велик — упирается генератор нагрузки, а не сервер."""
    tick = 0.1
    while not run.should_stop():
        t0 = time.perf_counter()
        await asyncio.sleep(tick)
        run.stats.lag.append(max(0.0, time.perf_counter() - t0 - tick))
        b = int(run.now() // run.cfg.bucket)
        if run.active > run.stats.active_peak[b]:
            run.stats.active_peak[b] = run.active


async def live_reporter(run: Run, every: float = 5.0):
    last = 0
    while not run.should_stop():
        await asyncio.sleep(every)
        window = run.stats.http[last:]
        last += len(window)
        if not window:
            continue
        tot = sorted(s.total for s in window)
        errs = sum(1 for s in window if s.failed)
        print(
            f"[{run.now():5.0f}с] студентов {run.active:4d}/{run.cfg.users} | "
            f"rps {len(window) / every:6.1f} | p50 {pct(tot, 50) * 1000:6.0f}мс | p95 {pct(tot, 95) * 1000:6.0f}мс | "
            f"max {tot[-1] * 1000:6.0f}мс | ошибок {errs / len(window) * 100:4.1f}% | "
            f"не вошло {run.stats.failed_users}",
            flush=True,
        )


# ═════════════════════════════ отчёт ═════════════════════════════

def build_report(cfg, stats: Stats, elapsed: float) -> dict:
    http = stats.http
    totals = [s.total for s in http]
    ttfbs = [s.ttfb for s in http if s.err is None]
    failed = [s for s in http if s.failed]
    codes = Counter(("ERR:" + s.err) if s.err else str(s.status) for s in http)
    err_by = Counter((s.name, ("ERR:" + s.err) if s.err else str(s.status)) for s in failed)

    by_name: dict[str, list[Sample]] = defaultdict(list)
    for s in http:
        by_name[s.name].append(s)
    endpoints = []
    for name, rows in by_name.items():
        sm = summarize([r.total for r in rows])
        endpoints.append({
            "name": name, **sm,
            "ttfb_p95": summarize([r.ttfb for r in rows if r.err is None])["p95"],
            "errors": sum(1 for r in rows if r.failed),
            "error_pct": sum(1 for r in rows if r.failed) / len(rows) * 100,
            "rps": len(rows) / elapsed if elapsed else 0.0,
            "avg_kb": sum(r.size for r in rows) / len(rows) / 1024,
        })
    endpoints.sort(key=lambda e: e["p95"], reverse=True)

    # таймлайн по бакетам
    buckets: dict[int, list[Sample]] = defaultdict(list)
    for s in http:
        buckets[int(s.t // cfg.bucket)].append(s)
    timeline = []
    first_bad = None
    for b in sorted(buckets):
        rows = buckets[b]
        sm = summarize([r.total for r in rows])
        row = {
            "t_start": b * cfg.bucket, "active_users": stats.active_peak.get(b, 0),
            "rps": len(rows) / cfg.bucket, "p50": sm["p50"], "p95": sm["p95"], "max": sm["max"],
            "error_pct": sum(1 for r in rows if r.failed) / len(rows) * 100,
        }
        timeline.append(row)
        if first_bad is None and (row["p95"] > cfg.slo_p95_ms or row["error_pct"] > cfg.slo_err_pct * 3) and len(rows) >= 20:
            first_bad = row

    lag_sorted = sorted(stats.lag)
    probe = summarize([s.total for s in stats.probe if s.err is None])
    open_sum = summarize(stats.journeys.get("OPEN_APP", []))
    overall = summarize(totals)
    err_pct = len(failed) / len(http) * 100 if http else 100.0

    verdict_problems = []
    if not http:
        verdict_problems.append("не было ни одного запроса")
    if overall["p95"] > cfg.slo_p95_ms:
        verdict_problems.append(f"p95 {overall['p95']:.0f} мс > порога {cfg.slo_p95_ms:.0f} мс")
    if err_pct > cfg.slo_err_pct:
        verdict_problems.append(f"ошибок {err_pct:.2f}% > порога {cfg.slo_err_pct}%")
    if open_sum["n"] and open_sum["p95"] > cfg.slo_open_ms:
        verdict_problems.append(f"открытие приложения p95 {open_sum['p95']:.0f} мс > порога {cfg.slo_open_ms:.0f} мс")
    if stats.failed_users:
        verdict_problems.append(f"{stats.failed_users} студентов не смогли войти")

    return {
        "config": {k: v for k, v in vars(cfg).items() if k not in ("bot_token", "func")},
        "elapsed_s": elapsed,
        "totals": {
            "requests": len(http), "rps_avg": len(http) / elapsed if elapsed else 0.0,
            "errors": len(failed), "error_pct": err_pct, "status_codes": dict(codes),
            "bytes_mb": sum(s.size for s in http) / 1024 / 1024,
            "students_opened_app": stats.opened_users, "students_failed_login": stats.failed_users,
        },
        "latency_total_ms": overall,
        "latency_ttfb_ms": summarize(ttfbs),
        "open_app_ms": open_sum,
        "server_pulse_health_ms": probe,
        "generator_lag_ms": {"p95": pct(lag_sorted, 95) * 1000, "max": (lag_sorted[-1] * 1000 if lag_sorted else 0.0)},
        "endpoints": endpoints,
        "timeline": timeline,
        "degradation_point": first_bad,
        "top_errors": [{"endpoint": n, "result": r, "count": c} for (n, r), c in err_by.most_common(15)],
        "script_errors": dict(stats.script_errors),
        "slowest": [
            {"endpoint": s.name, "t": round(s.t, 2), "total_ms": round(s.total * 1000, 1), "status": s.status, "err": s.err}
            for s in sorted(http, key=lambda s: s.total, reverse=True)[:10]
        ],
        "verdict": {"passed": not verdict_problems, "problems": verdict_problems},
    }


def print_report(rep: dict, cfg) -> None:
    t, lat = rep["totals"], rep["latency_total_ms"]
    line = "═" * 100
    print(f"\n{line}\nИТОГ НАГРУЗОЧНОГО ТЕСТА  ({cfg.profile}, {cfg.users} студентов, {rep['elapsed_s']:.0f} с)\n{line}")
    print(f"Запросов: {t['requests']}  |  средний RPS: {t['rps_avg']:.1f}  |  трафик: {t['bytes_mb']:.1f} МБ")
    print(f"Ошибок: {t['errors']} ({t['error_pct']:.2f}%)  |  коды: {t['status_codes']}")
    print(f"Вошли в приложение: {t['students_opened_app']}  |  не смогли войти: {t['students_failed_login']}")
    print(f"\nВремя ответа (всё, мс):   avg {fmt_ms(lat['avg'])} | p50 {fmt_ms(lat['p50'])} | p90 {fmt_ms(lat['p90'])} | "
          f"p95 {fmt_ms(lat['p95'])} | p99 {fmt_ms(lat['p99'])} | max {fmt_ms(lat['max'])}")
    tf = rep["latency_ttfb_ms"]
    print(f"До первого байта (TTFB):  avg {fmt_ms(tf['avg'])} | p50 {fmt_ms(tf['p50'])} | p95 {fmt_ms(tf['p95'])} | max {fmt_ms(tf['max'])}")
    op = rep["open_app_ms"]
    if op["n"]:
        print(f"Открытие приложения целиком (index + ~11 запросов): n={op['n']} | p50 {fmt_ms(op['p50'])} | "
              f"p95 {fmt_ms(op['p95'])} | max {fmt_ms(op['max'])} мс")
    pu = rep["server_pulse_health_ms"]
    if pu["n"]:
        print(f"Пульс сервера (/health раз в с): p50 {fmt_ms(pu['p50'])} | p95 {fmt_ms(pu['p95'])} | max {fmt_ms(pu['max'])} мс "
              f"{'← сервер подвисает под нагрузкой' if pu['p95'] > 300 else ''}")
    lg = rep["generator_lag_ms"]
    print(f"Лаг генератора нагрузки: p95 {lg['p95']:.0f} мс, max {lg['max']:.0f} мс "
          f"{'← ТЕСТЕР САМ ПЕРЕГРУЖЕН, цифры завышены: запустите несколько копий с разным --tg-id-base' if lg['p95'] > 100 else '(норма)'}")

    print(f"\nПо эндпоинтам (по убыванию p95, мс):\n{'эндпоинт':<44}{'n':>7}{'rps':>7}{'ошиб%':>7}{'avg':>7}{'p50':>7}{'p95':>7}{'p99':>7}{'max':>8}{'КБ':>6}")
    for e in rep["endpoints"]:
        print(f"{e['name'][:43]:<44}{e['n']:>7}{e['rps']:>7.1f}{e['error_pct']:>7.1f}{e['avg']:>7.0f}{e['p50']:>7.0f}"
              f"{e['p95']:>7.0f}{e['p99']:>7.0f}{e['max']:>8.0f}{e['avg_kb']:>6.1f}")

    if rep["top_errors"]:
        print("\nОшибки (эндпоинт → результат × раз):")
        for e in rep["top_errors"][:10]:
            print(f"  {e['endpoint']} → {e['result']} × {e['count']}")
    if rep["script_errors"]:
        print("\nОшибки самого скрипта (не сервера):")
        for k, v in rep["script_errors"].items():
            print(f"  {k} × {v}")

    print(f"\nДинамика (бакет {cfg.bucket} с):\n{'t, с':>6}{'студентов':>11}{'rps':>8}{'p50':>7}{'p95':>8}{'max':>8}{'ошиб%':>7}")
    for r in rep["timeline"]:
        print(f"{r['t_start']:>6.0f}{r['active_users']:>11}{r['rps']:>8.1f}{r['p50']:>7.0f}{r['p95']:>8.0f}{r['max']:>8.0f}{r['error_pct']:>7.1f}")
    dp = rep["degradation_point"]
    print("\nТочка деградации: " + (
        f"p95 впервые вышел за порог на {dp['t_start']:.0f}-й секунде при ~{dp['active_users']} одновременных студентах "
        f"(rps {dp['rps']:.0f}, p95 {dp['p95']:.0f} мс, ошибок {dp['error_pct']:.1f}%)." if dp
        else "не обнаружена — порог не превышался."))

    print("\nСамые медленные запросы:")
    for s in rep["slowest"][:5]:
        print(f"  {s['total_ms']:>8.0f} мс  {s['endpoint']}  (t={s['t']} с, код {s['status']}{', ' + s['err'] if s['err'] else ''})")

    v = rep["verdict"]
    print(f"\n{line}\nВЕРДИКТ: {'✅ ПРОЙДЕН' if v['passed'] else '❌ НЕ ПРОЙДЕН'}  "
          f"(пороги: p95 ≤ {cfg.slo_p95_ms:.0f} мс, ошибок ≤ {cfg.slo_err_pct}%, открытие ≤ {cfg.slo_open_ms:.0f} мс)")
    for p in v["problems"]:
        print(f"  • {p}")
    print(line)


def save_reports(rep: dict, stats: Stats, cfg) -> str:
    os.makedirs(cfg.out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = os.path.join(cfg.out_dir, f"loadtest_{stamp}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2, default=str)
    with open(base + "_endpoints.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["endpoint", "n", "rps", "error_pct", "avg_ms", "p50_ms", "p90_ms", "p95_ms", "p99_ms", "max_ms", "ttfb_p95_ms", "avg_kb"])
        for e in rep["endpoints"]:
            w.writerow([e["name"], e["n"], f"{e['rps']:.2f}", f"{e['error_pct']:.2f}", f"{e['avg']:.1f}", f"{e['p50']:.1f}",
                        f"{e['p90']:.1f}", f"{e['p95']:.1f}", f"{e['p99']:.1f}", f"{e['max']:.1f}", f"{e['ttfb_p95']:.1f}", f"{e['avg_kb']:.2f}"])
    with open(base + "_timeline.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t_start_s", "active_users", "rps", "p50_ms", "p95_ms", "max_ms", "error_pct"])
        for r in rep["timeline"]:
            w.writerow([f"{r['t_start']:.0f}", r["active_users"], f"{r['rps']:.2f}", f"{r['p50']:.1f}", f"{r['p95']:.1f}", f"{r['max']:.1f}", f"{r['error_pct']:.2f}"])
    if cfg.raw:
        with open(base + "_raw.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["t_s", "endpoint", "status", "error", "ttfb_ms", "total_ms", "bytes"])
            for s in stats.http:
                w.writerow([f"{s.t:.3f}", s.name, s.status, s.err or "", f"{s.ttfb * 1000:.1f}", f"{s.total * 1000:.1f}", s.size])
    return base


# ═════════════════════════════ запуск теста ═════════════════════════════

def raise_fd_limit(needed: int) -> None:
    """На macOS по умолчанию всего 256 файловых дескрипторов — 800 соединений не открыть."""
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = min(hard if hard != resource.RLIM_INFINITY else 65536, max(soft, needed))
        if target > soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft < needed:
            print(f"⚠️ Лимит открытых файлов {soft} < нужных ~{needed}. Выполните `ulimit -n 10000` и запустите снова — "
                  f"иначе появятся ошибки соединения, не связанные с сервером.")
    except Exception:
        pass


async def preflight(cfg, httpx) -> None:
    async with httpx.AsyncClient(timeout=10, verify=not cfg.insecure) as c:
        try:
            r = await c.get(cfg.base + "/health")
            r.raise_for_status()
        except Exception as e:
            sys.exit(f"❌ Сервер {cfg.base} не отвечает на /health ({type(e).__name__}: {e}). Запустите его (python3 run.py) и повторите.")
        headers, params = {}, {}
        if cfg.bot_token:
            headers["X-Tg-Init-Data"] = make_init_data(cfg.bot_token, cfg.tg_id_base, "LT0")
        else:
            params["tg_id"] = cfg.tg_id_base
        r = await c.get(cfg.base + "/api/me", headers=headers, params=params)
        if r.status_code == 200:
            return
        if r.status_code == 401:
            sys.exit("❌ Сервер требует подпись Telegram (401). Передайте токен бота сервера: BOT_TOKEN=... или --bot-token, "
                     "либо запустите тестовый сервер без BOT_TOKEN.")
        if r.status_code in (403, 404):
            sys.exit(f"❌ Тестовый студент tg_id={cfg.tg_id_base} не найден/заблокирован (HTTP {r.status_code}). "
                     f"Создайте их: python3 scripts/loadtest.py seed --users {cfg.users}")
        if r.status_code == 503:
            print("⚠️ На сервере включены техработы — студенты получат 503. Выключите их или тестируйте под админом.")
            return
        sys.exit(f"❌ Неожиданный ответ /api/me: HTTP {r.status_code}: {r.text[:200]}")


async def run_load(cfg) -> int:
    try:
        import httpx
    except ImportError:
        sys.exit("Нужен httpx: pip install httpx")

    host = urlparse(cfg.base).hostname or ""
    if host not in LOCAL_HOSTS and not host.startswith(("192.168.", "10.", "172.")) and not cfg.allow_remote:
        sys.exit(f"❌ {cfg.base} — не локальный адрес. Нагрузка 500–800 клиентов на чужой/боевой сервер без согласия может "
                 f"его положить. Если вы владелец и понимаете риск — добавьте --allow-remote.")
    if cfg.profile not in PROFILES:
        sys.exit(f"Неизвестный профиль {cfg.profile}: {', '.join(PROFILES)}")
    if cfg.think_min > cfg.think_max:
        sys.exit("--think-min не может быть больше --think-max")

    raise_fd_limit(cfg.users * 2 + 200)
    await preflight(cfg, httpx)

    limits = httpx.Limits(max_connections=cfg.max_connections, max_keepalive_connections=cfg.max_connections)
    timeout = httpx.Timeout(cfg.timeout, pool=cfg.timeout)
    stats = Stats()
    async with httpx.AsyncClient(timeout=timeout, limits=limits, verify=not cfg.insecure) as client:
        run = Run(cfg, client, stats)
        rng = random.Random(cfg.seed)
        print(f"▶ {cfg.users} студентов → {cfg.base} | профиль {cfg.profile} | вход за {cfg.ramp:.0f} с, затем работа {cfg.duration:.0f} с "
              f"| подпись initData: {'да' if cfg.bot_token else 'нет (?tg_id=)'} | пауза {cfg.think_min}-{cfg.think_max} с")
        users = [VUser(i, run, random.Random(rng.random())) for i in range(cfg.users)]
        tasks = [asyncio.create_task(u.lifecycle(cfg.ramp * i / max(1, cfg.users))) for i, u in enumerate(users)]
        bg = [asyncio.create_task(lag_monitor(run)), asyncio.create_task(live_reporter(run))]
        if not cfg.no_probe:
            bg.append(asyncio.create_task(health_probe(run)))
        try:
            await asyncio.gather(*tasks)
        except (KeyboardInterrupt, asyncio.CancelledError):
            run.stop = True
        finally:
            run.stop = True
            for t in bg:
                t.cancel()
            await asyncio.gather(*bg, return_exceptions=True)
        elapsed = run.now()

    rep = build_report(cfg, stats, elapsed)
    print_report(rep, cfg)
    base = save_reports(rep, stats, cfg)
    print(f"\n📄 Отчёты: {base}.json, {base}_endpoints.csv, {base}_timeline.csv" + (f", {base}_raw.csv" if cfg.raw else ""))
    return 0 if rep["verdict"]["passed"] else 1


# ═════════════════════════════ seed / cleanup ═════════════════════════════

def _import_app():
    sys.path.insert(0, ROOT)
    os.chdir(ROOT)  # SQLite-файл diary.db ищется относительно рабочей папки, как у run.py
    from app.core import config
    from app.core.database import AsyncSessionLocal, engine, init_db_and_migrate
    return config, AsyncSessionLocal, engine, init_db_and_migrate


async def seed_users(cfg) -> None:
    config, Session, engine, init_db = _import_app()
    from sqlalchemy import select
    from app.core.groups import load_registry, all_group_names
    from app.models.models import User

    db_url = engine.url.render_as_string(hide_password=True)
    print(f"БД: {db_url}")
    if config.IS_POSTGRES and not cfg.allow_postgres:
        sys.exit("❌ Это PostgreSQL (скорее всего боевая БД). Тестовых студентов лучше заводить в отдельной тестовой БД. "
                 "Если уверены — добавьте --allow-postgres.")
    await init_db()
    async with Session() as s:
        await load_registry(s)
        groups = [g.strip() for g in cfg.groups.split(",") if g.strip()] if cfg.groups else all_group_names()
        if not groups:
            sys.exit("❌ В реестре нет ни одной группы.")
        existing = set((await s.execute(
            select(User.tg_id).where(User.tg_id >= cfg.tg_id_base, User.tg_id < cfg.tg_id_base + cfg.users)
        )).scalars().all())
        created = 0
        for i in range(cfg.users):
            tg = cfg.tg_id_base + i
            if tg in existing:
                continue
            s.add(User(
                tg_id=tg, full_name=f"Нагрузка Тест {i + 1:04d}", fio_norm=f"{FIO_PREFIX}{i + 1:04d}", code="",
                group_name=groups[i % len(groups)], role="student",
                is_muted=True, notification_mode="off", notify_next_pair=False,
                notify_tomorrow=False, notify_hw_tomorrow=False,
            ))
            created += 1
        await s.commit()
    print(f"✅ Создано тестовых студентов: {created} (уже были: {len(existing)}). Группы: {', '.join(groups)}. "
          f"tg_id {cfg.tg_id_base}…{cfg.tg_id_base + cfg.users - 1}. Уведомления у них выключены.")
    await engine.dispose()


async def cleanup_users(cfg) -> None:
    config, Session, engine, init_db = _import_app()
    from sqlalchemy import select, delete
    from app.models import models as m

    print(f"БД: {engine.url.render_as_string(hide_password=True)}")
    if config.IS_POSTGRES and not cfg.allow_postgres:
        sys.exit("❌ Это PostgreSQL. Если уверены — добавьте --allow-postgres.")
    async with Session() as s:
        ids = list((await s.execute(
            select(m.User.id).where(m.User.fio_norm.like(f"{FIO_PREFIX}%"), m.User.tg_id >= cfg.tg_id_base)
        )).scalars().all())
        if not ids:
            print("Тестовых студентов нет — чистить нечего.")
            await engine.dispose()
            return
        ticket_ids = list((await s.execute(select(m.Ticket.id).where(m.Ticket.student_id.in_(ids)))).scalars().all())
        if ticket_ids:
            await s.execute(delete(m.TicketReply).where(m.TicketReply.ticket_id.in_(ticket_ids)))
        counts = {}
        for model, col in (
            (m.Ticket, m.Ticket.student_id), (m.Grade, m.Grade.student_id), (m.Attendance, m.Attendance.student_id),
            (m.HomeworkDone, m.HomeworkDone.student_id), (m.HomeworkViewed, m.HomeworkViewed.student_id),
            (m.UsageEvent, m.UsageEvent.user_id), (m.UserIdentity, m.UserIdentity.user_id),
            (m.AuthSession, m.AuthSession.user_id), (m.LinkCode, m.LinkCode.user_id),
        ):
            res = await s.execute(delete(model).where(col.in_(ids)))
            counts[model.__tablename__] = res.rowcount
        res = await s.execute(delete(m.User).where(m.User.id.in_(ids)))
        await s.commit()
    print(f"✅ Удалено тестовых студентов: {res.rowcount}. Связанные строки: {counts}")
    await engine.dispose()


# ═════════════════════════════ CLI ═════════════════════════════

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--tg-id-base", type=int, default=DEFAULT_TG_BASE, help="tg_id первого тестового студента")
        p.add_argument("--allow-postgres", action="store_true", help="разрешить seed/cleanup в PostgreSQL")

    s = sub.add_parser("seed", help="создать тестовых студентов в БД")
    common(s)
    s.add_argument("--users", type=int, default=800)
    s.add_argument("--groups", default="", help='группы через запятую (по умолчанию все из реестра), напр. "Р 26-1,Р 26-2"')
    s.set_defaults(func=lambda c: asyncio.run(seed_users(c)))

    c = sub.add_parser("cleanup", help="удалить тестовых студентов и их данные")
    common(c)
    c.set_defaults(func=lambda c: asyncio.run(cleanup_users(c)))

    r = sub.add_parser("run", help="запустить нагрузку")
    common(r)
    r.add_argument("--base-url", default=os.getenv("LOADTEST_URL", "http://localhost:3100"))
    r.add_argument("--users", type=int, default=500, help="сколько виртуальных студентов (500–800)")
    r.add_argument("--ramp", type=float, default=60, help="за сколько секунд все «заходят» в приложение")
    r.add_argument("--duration", type=float, default=180, help="сколько секунд работать после того, как зашли все")
    r.add_argument("--profile", default="normal", choices=list(PROFILES), help="сценарий поведения")
    r.add_argument("--think-min", type=float, default=2.0, help="мин. пауза между кликами, с")
    r.add_argument("--think-max", type=float, default=8.0, help="макс. пауза между кликами, с")
    r.add_argument("--cold-cache", type=float, default=0.3, help="доля заходов с пустым кешем (грузят js/css)")
    r.add_argument("--bot-token", default=os.getenv("BOT_TOKEN", ""), help="токен бота сервера — для подписи initData")
    r.add_argument("--tickets", action="store_true", help="создавать тикеты (по умолчанию нет: уведомляют админов в Telegram)")
    r.add_argument("--timeout", type=float, default=20.0, help="таймаут запроса, с (дольше — считается ошибкой)")
    r.add_argument("--max-connections", type=int, default=0, help="размер пула соединений (по умолчанию users*2+20)")
    r.add_argument("--no-probe", action="store_true", help="не опрашивать /health")
    r.add_argument("--bucket", type=int, default=10, help="шаг таймлайна, с")
    r.add_argument("--seed", type=int, default=None, help="seed генератора случайных чисел (повторяемость)")
    r.add_argument("--slo-p95-ms", type=float, default=1000.0, help="порог p95 любого запроса, мс")
    r.add_argument("--slo-err-pct", type=float, default=1.0, help="допустимый процент ошибок")
    r.add_argument("--slo-open-ms", type=float, default=3000.0, help="порог p95 открытия приложения, мс")
    r.add_argument("--out-dir", default=os.path.join(ROOT, "loadtest_reports"))
    r.add_argument("--raw", action="store_true", help="сохранить CSV со всеми запросами")
    r.add_argument("--allow-remote", action="store_true", help="разрешить нагрузку на нелокальный адрес")
    r.add_argument("--insecure", action="store_true", help="не проверять TLS-сертификат")
    r.set_defaults(func=lambda c: run_load_sync(c))

    cfg = ap.parse_args()
    if cfg.cmd == "run":
        cfg.base = cfg.base_url.rstrip("/")
        cfg.max_connections = cfg.max_connections or cfg.users * 2 + 20
    return cfg


def run_load_sync(cfg) -> int:
    try:
        return asyncio.run(run_load(cfg))
    except KeyboardInterrupt:
        print("\nПрервано.")
        return 130


if __name__ == "__main__":
    args = parse_args()
    sys.exit(args.func(args) or 0)
