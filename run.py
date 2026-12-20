import os
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import text, select
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import (
    PORT, ADMIN_IDS, BOT_TOKEN, BOT_TOKEN_VALID, ALLOW_UNSIGNED_TG_ID,
    IS_POSTGRES, BETA_TEST, SEED_INITIAL_DATA, WEBAPP_URL,
    MIGRATEBASE_URL, MIGRATEBASE_PULL, MIGRATEBASE_PULL_HOURS,
    MAX_BOT_TOKEN, MAX_WEBHOOK_SECRET,
)
from app.core.database import engine, Base, AsyncSessionLocal, init_db_and_migrate
from app.core.groups import load_registry
from app.models.models import User
from app.bot.loader import bot, dp
from app.bot.handlers import build_student_routers, build_menu_router
from app.bot.handlers.admin import build_admin_router
from app.services.jobs import tick
from app.services.scheduler import (
    send_batch_notifications, daily_auto_backup, backup_and_migrate, pull_migratebase_job,
)

# Подключаем роутеры API
from app.api.student import router as student_router
from app.api.journal import router as journal_router
from app.api.admin import router as admin_router
from app.api.approvals import router as approvals_router
from app.api.schedule import router as schedule_router
from app.api.materials import router as materials_router
from app.api.files import router as files_router
from app.api.notes import router as notes_router
from app.api.announcements import router as announcements_router
from app.api.broadcast import router as broadcast_router
from app.api.ocr_diff import router as ocr_router
from app.api.homework import router as homework_router
from app.api.attendance import router as attendance_router
from app.api.tickets import router as tickets_router
from app.api.groups import router as groups_router
from app.api.auth import router as auth_router
from app.api.owner import router as owner_router
from app.api.pranks import router as pranks_router
from app.api.expulsion import router as expulsion_router
from app.api.campus import router as campus_router
from app.api.scholarship import router as scholarship_router
from app.api.join import router as join_router
from app.api.beta import router as beta_router
from app.api.max_bot import router as max_router
from app.services.usage import purge_old_events
from app.bot.middlewares import AuthMiddleware

logger = logging.getLogger(__name__)

dp.message.outer_middleware(AuthMiddleware())
dp.callback_query.outer_middleware(AuthMiddleware())

scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.telegram_polling = "off"
    # Fail-fast / громкие предупреждения по auth (см. audit C2)
    if ALLOW_UNSIGNED_TG_ID:
        logger.warning(
            "⚠️ ALLOW_UNSIGNED_TG_ID=1: API принимает неподписанный ?tg_id=. Не использовать в проде."
        )
    if IS_POSTGRES and ALLOW_UNSIGNED_TG_ID:
        logger.error(
            "⛔ Postgres + ALLOW_UNSIGNED_TG_ID: подмена личности открыта. Выключите флаг на боевом сервере."
        )
    if IS_POSTGRES and not BOT_TOKEN_VALID and not ALLOW_UNSIGNED_TG_ID:
        logger.warning(
            "ℹ️ Postgres без валидного BOT_TOKEN: Telegram-подпись недоступна; "
            "unsigned выключен — вход только Bearer/MAX."
        )

    # 0. Инициализация таблиц базы данных и автоматические миграции (без людей/предметов)
    await init_db_and_migrate()

    # 0b. Тестовое зеркало (MAX): зарубежный cold-backup → локальная БД до сида/реестра.
    # Полная перезапись локалки; на боевом Telegram MIGRATEBASE_PULL не включать.
    if MIGRATEBASE_PULL:
        if MIGRATEBASE_URL:
            await pull_migratebase_job()
        else:
            print("⚠️ MIGRATEBASE_PULL=1, но MIGRATEBASE_URL пуст — автоподтягивание пропущено", flush=True)

    # 1. Опциональный сид демо-списков (Р 26-*, предметы). По умолчанию выключен —
    # данные подтягиваются с MIGRATEBASE (админка бота) или создаются вручную.
    if SEED_INITIAL_DATA:
        from app.core.seed_data import seed_initial_data
        async with AsyncSessionLocal() as session:
            try:
                await seed_initial_data(session)
                print("🌱 SEED_INITIAL_DATA=on: залиты стартовые студенты/предметы/группы")
            except Exception as e:
                print(f"⚠️ Ошибка сидинга данных: {e}")
    else:
        print("ℹ️ SEED_INITIAL_DATA выключен — только таблицы; данные из MIGRATEBASE или админки")
        # Без полного сида всё равно выдаём сайтовые логины тем, у кого их ещё нет
        try:
            from app.core.login_gen import backfill_missing_logins
            async with AsyncSessionLocal() as session:
                n = await backfill_missing_logins(session)
                if n:
                    print(f"✅ Сайтовые логины выданы: {n}")
        except Exception as e:
            print(f"⚠️ Backfill логинов: {e}")

    try:
        from app.services.lesson_types import canonicalize_journal_lesson_types
        async with AsyncSessionLocal() as session:
            stats = await canonicalize_journal_lesson_types(session)
            if stats["renamed"] or stats["merged"]:
                print(
                    f"✅ Типы журнала приведены к Практика/Лекция/Лабораторная: "
                    f"переименовано {stats['renamed']}, склеено {stats['merged']}"
                )
    except Exception as e:
        print(f"⚠️ Нормализация типов журнала: {e}")

    # Реестр потоков и групп (изоляция данных): даже если сидинг упал, группы нужно подгрузить из БД
    async with AsyncSessionLocal() as session:
        try:
            await load_registry(session)
        except Exception as e:
            print(f"⚠️ Не удалось загрузить реестр потоков/групп: {e}")

    # Бета-режим: вернуть сохранённый сдвиг часов (панель /beta и «🧪 BETA» в Mini App)
    if BETA_TEST:
        async with AsyncSessionLocal() as session:
            try:
                from app.services.beta import load_clock
                await load_clock(session)
                print("🧪 BETA_TEST=on: бета-панель включена (только для тестового бота!)")
            except Exception as e:
                print(f"⚠️ Не удалось загрузить сдвиг часов бета-режима: {e}")

    # 2. Запуск фоновых задач планировщика
    # Минутный tick (опрос, напоминания о паре, завтра, ДЗ, дедуп)
    scheduler.add_job(tick, "cron", second=0)
    scheduler.add_job(send_batch_notifications, "interval", hours=3)
    if MIGRATEBASE_PULL and MIGRATEBASE_URL:
        scheduler.add_job(pull_migratebase_job, "interval", hours=MIGRATEBASE_PULL_HOURS)
        print(
            f"🌍 MIGRATEBASE_PULL: крон каждые {MIGRATEBASE_PULL_HOURS} ч (зеркало только читает)",
            flush=True,
        )
    else:
        scheduler.add_job(daily_auto_backup, "cron", hour=21, minute=0)  # TG создателям + MIGRATEBASE_URL
        scheduler.add_job(backup_and_migrate, "interval", hours=6)  # то же каждые 6ч
    scheduler.add_job(purge_old_events, "cron", hour=4, minute=30)  # чистка старой статистики входов
    # MAX: hourly GET /subscriptions + re-subscribe (auto-unsub ~8ч)
    if MAX_BOT_TOKEN and MAX_WEBHOOK_SECRET and str(WEBAPP_URL).startswith("https://"):
        from app.services.max_svc import get_max_service

        async def _max_hourly():
            try:
                await get_max_service().hourly_maintenance()
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ MAX hourly: {e}", flush=True)

        get_max_service().set_webhook_url(f"{WEBAPP_URL.rstrip('/')}/api/max/webhook")
        scheduler.add_job(_max_hourly, "interval", hours=1, id="max_webhook_keepalive")
    scheduler.start()

    # 3. Регистрация хэндлеров бота (студенческие роутеры -> админка -> меню fallback)
    for r in build_student_routers():
        dp.include_router(r)
    dp.include_router(build_admin_router())
    # Бета-роутеры подключаем всегда: при BETA_TEST=off они инертны, а /beta у админа подскажет, что режим выключен
    from app.bot.handlers.beta import router as beta_bot_router, hint_router as beta_hint_router
    dp.include_router(beta_bot_router)
    dp.include_router(beta_hint_router)
    dp.include_router(build_menu_router())
    
    bot_task = None
    if BOT_TOKEN and ":" in BOT_TOKEN and "DEV_PLACEHOLDER" not in BOT_TOKEN:
        async def safe_polling():
            try:
                print("→ Telegram long polling: жду /start и кнопки", flush=True)
                app.state.telegram_polling = "running"
                await dp.start_polling(bot, drop_pending_updates=False)
            except asyncio.CancelledError:
                app.state.telegram_polling = "stopped"
            except Exception as e:
                app.state.telegram_polling = f"error: {e}"
                print(f"⚠️ Telegram bot polling error: {e}")
                try:
                    for admin_id in ADMIN_IDS:
                        await bot.send_message(
                            admin_id,
                            f"⚠️ Telegram polling остановился: {e}",
                        )
                except Exception:
                    pass
        bot_task = asyncio.create_task(safe_polling())
    elif not BOT_TOKEN:
        print("ℹ️ Telegram bot polling не запущен: BOT_TOKEN не задан (режим Web App / API)")
    else:
        print("ℹ️ Telegram bot polling не запущен: BOT_TOKEN без «:» — это не токен Telegram")

    from app.services import max_api
    from app.api.max_bot import poll_forever
    from app.services.max_svc import get_max_service

    max_task = None
    if MAX_BOT_TOKEN:
        print(max_api.tls_note(), flush=True)
        # Ник для open_app.web_app (иначе «Открыть дневник» уходит link’ом без initData)
        try:
            uname = await get_max_service().resolve_bot_username()
            if uname:
                print(f"→ MAX bot username: @{uname}", flush=True)
            else:
                print("⚠️ MAX bot username неизвестен — задайте MAX_BOT_USERNAME в .env", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ MAX /me username: {e}", flush=True)
        try:
            if await max_api.patch_commands():
                print("→ MAX команды: /start /auth /menu …", flush=True)
            else:
                print("⚠️ MAX: не удалось обновить список команд", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ MAX patch commands: {e}", flush=True)
        # Вебхук только если адрес задан явно. Иначе long polling: bothost не шлёт события сам,
        # а MAX молчит, пока никто не подписан и никто не опрашивает /updates.
        public = WEBAPP_URL if str(WEBAPP_URL).startswith("https://") else ""
        hooked = False
        if public and MAX_WEBHOOK_SECRET:
            hook_url = f"{public}/api/max/webhook"
            get_max_service().set_webhook_url(hook_url)
            hooked = await max_api.subscribe(hook_url)
            print(
                f"✅ MAX webhook: {hook_url}" if hooked else f"⚠️ MAX webhook не принят ({hook_url}), перехожу на polling",
                flush=True,
            )
        elif not public:
            print("ℹ️ MAX: WEBAPP_URL не https — вебхук не регистрирую, слушаю long polling", flush=True)
        else:
            print("ℹ️ MAX: нет MAX_WEBHOOK_SECRET — вебхук не регистрирую, слушаю long polling", flush=True)
        if not hooked:
            await max_api.clear_subscriptions()
            max_task = asyncio.create_task(poll_forever())
    else:
        print("ℹ️ MAX выключен: нет MAX_BOT_TOKEN", flush=True)

    yield

    scheduler.shutdown()
    if max_task:
        max_task.cancel()
        try:
            await max_task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
    if bot_task:
        bot_task.cancel()
    try:
        await bot.session.close()
    except Exception:
        pass
    try:
        from app.services import max_api
        await max_api.aclose()
    except Exception:
        pass

app = FastAPI(title="ВВФ МТУСИ Дневник V2.5 Multi-Group", lifespan=lifespan)
# CORS: allowlist (WEBAPP_URL + localhost + CORS_ORIGINS). Нельзя origins=* с credentials=True.
_cors_extra = [x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip()]
_cors_origins = list(dict.fromkeys([
    WEBAPP_URL,
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    *_cors_extra,
]))
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Подключение всех API роутеров
app.include_router(student_router)
app.include_router(journal_router)
app.include_router(admin_router)
app.include_router(approvals_router)
app.include_router(schedule_router)
app.include_router(materials_router)
app.include_router(files_router)
app.include_router(notes_router)
app.include_router(announcements_router)
app.include_router(broadcast_router)
app.include_router(ocr_router)
app.include_router(homework_router)
app.include_router(attendance_router)
app.include_router(tickets_router)
app.include_router(groups_router)
app.include_router(auth_router)
app.include_router(owner_router)
app.include_router(pranks_router)
app.include_router(expulsion_router)
app.include_router(campus_router)
app.include_router(scholarship_router)
app.include_router(join_router)
app.include_router(beta_router)
app.include_router(max_router)

# Раздача статики
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")

# ── Фронтенд ──────────────────────────────────────────────────────────────
# Боевой UI — собранный SPA из new-site (npm run build:site → new-site/dist).
# Старые страницы (static/index.html, static/admin.html) остаются под /legacy.
# USE_LEGACY_UI=1 или отсутствие сборки → на / отдаются старые страницы.
SPA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "new-site", "dist")
SPA_INDEX = os.path.join(SPA_DIR, "index.html")
USE_SPA = os.path.exists(SPA_INDEX) and os.getenv("USE_LEGACY_UI") != "1"
NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}

if os.path.isdir(os.path.join(SPA_DIR, "assets")):
    # Имена файлов в assets содержат хеш → можно кэшировать надолго
    app.mount("/assets", StaticFiles(directory=os.path.join(SPA_DIR, "assets")), name="spa-assets")

if not USE_SPA:
    logger.warning("SPA не используется (нет new-site/dist или USE_LEGACY_UI=1) — отдаём старый UI из static/")


def _legacy_page(name: str, fallback_html: str):
    for candidate in [f"static/{name}", f"./static/{name}", f"/app/applet/static/{name}"]:
        if os.path.exists(candidate):
            return FileResponse(candidate, headers=NO_CACHE)
    return HTMLResponse(fallback_html)


@app.get("/")
async def root():
    if USE_SPA:
        return FileResponse(SPA_INDEX, headers=NO_CACHE)
    return _legacy_page("index.html", "<h2>Дневник 1 курса ВВФ МТУСИ</h2><p>Файл static/index.html загружается...</p>")


@app.get("/admin")
async def admin_page():
    if USE_SPA:
        # В новом интерфейсе админка — часть того же приложения; роль определяется по пользователю
        return FileResponse(SPA_INDEX, headers=NO_CACHE)
    return _legacy_page("admin.html", "<h2>Панель старосты</h2>")


@app.get("/join/{token}")
async def join_spa(token: str):
    """Универсальная страница приглашения (SPA). Токен проверяет фронт через /api/join/invite/{token}."""
    if USE_SPA:
        return FileResponse(SPA_INDEX, headers=NO_CACHE)
    return HTMLResponse(
        "<h2>Вход по ссылке</h2><p>Соберите фронтенд (<code>npm run build:site</code>) или откройте ссылку в боте.</p>"
    )


@app.get("/legacy")
async def legacy_index():
    return _legacy_page("index.html", "<h2>Старый дневник недоступен</h2>")


@app.get("/legacy/admin")
async def legacy_admin():
    return _legacy_page("admin.html", "<h2>Старая панель недоступна</h2>")

@app.get("/schedule-admin")
async def schedule_admin_page(tg_id: int | None = None):
    suffix = f"?tg_id={tg_id}&tab=schedule" if tg_id else "?tab=schedule"
    return RedirectResponse(url=f"/admin{suffix}", status_code=307)

@app.get("/health")
async def health_ping():
    from app.core.config import APP_VERSION, APP_BUILD, app_version_label
    polling = getattr(app.state, "telegram_polling", "off")
    payload = {
        "status": "ok",
        "version": APP_VERSION,
        "build": APP_BUILD,
        "version_label": app_version_label(),
        "database": "PostgreSQL (asyncpg)" if IS_POSTGRES else "SQLite (WAL)",
        "telegram_polling": polling,
    }
    if isinstance(polling, str) and polling.startswith("error"):
        payload["status"] = "degraded"
        return JSONResponse(payload, status_code=503)
    return payload

if __name__ == "__main__":
    import uvicorn
    # proxy_headers: за Nginx/Caddy реальный IP из X-Forwarded-For (rate-limit auth).
    # В проде: не поднимать несколько workers (FSM MemoryStorage / registry / rate-limit в RAM).
    uvicorn.run("run:app", host="0.0.0.0", port=PORT, proxy_headers=True)