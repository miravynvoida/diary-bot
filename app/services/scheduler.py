"""Джобы: 3ч дайджест оценок, бэкап 21:00 (pg_dump), утренний пуш по группам, пуш нового ДЗ."""
import os
import subprocess
import tempfile
from collections import defaultdict
from datetime import timedelta

from aiogram.types import BufferedInputFile
from sqlalchemy import select, or_

from app.core.config import (
    ADMIN_TG_ID, OWNER_IDS, MSK, IS_POSTGRES, DB_URL, DB_PATH,
    MIGRATEBASE_URL, MIGRATEBASE_PULL,
    BACKUP_AGE_RECIPIENT, BACKUP_SKIP_MIGRATEBASE,
)
from app.core.groups import group_exists, groups_of_stream, stream_id_of, is_shared_tag
from app.core.database import AsyncSessionLocal
from app.models.models import ScheduleItem, User, Lesson, Grade, Subject, SystemSetting, Homework
from app.bot.loader import bot
from app.services import schedule_utils as su
from app.services.notify import NotifyButton, notify_user
from app.services.schedule_utils import get_current_academic_week, lessons_dicts, get_day_lessons

# Telegram Bot API: документ обычно до ~50 МБ
_TG_DOC_MAX = 48 * 1024 * 1024


async def _remember_backup_ok() -> None:
    from app.core.settings_cache import invalidate_settings_cache

    stamp = su.now().strftime("%d.%m.%Y %H:%M")
    try:
        async with AsyncSessionLocal() as session:
            row = (
                await session.execute(select(SystemSetting).where(SystemSetting.key == "last_backup_at"))
            ).scalar_one_or_none()
            if row:
                row.value = stamp
            else:
                session.add(SystemSetting(key="last_backup_at", value=stamp))
            await session.commit()
        invalidate_settings_cache()
    except Exception as e:
        print(f"⚠️ Не удалось записать время бэкапа: {e}")

async def is_maintenance_active() -> bool:
    async with AsyncSessionLocal() as session:
        s = (await session.execute(select(SystemSetting).where(SystemSetting.key == "maintenance"))).scalar_one_or_none()
        return s.value == "true" if s else False


# --- Бэкап / восстановление ----------------------------------------------------

def _parse_pg_url(url: str) -> tuple[list[str], str, str] | None:
    """postgresql(+asyncpg)://… → (args без пароля, password, sslmode)."""
    from urllib.parse import unquote, urlparse, parse_qs

    if not url or "://" not in url:
        return None
    # asyncpg-схему libpq не понимает
    norm = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    if norm.startswith("postgres://"):
        norm = "postgresql://" + norm[len("postgres://"):]
    u = urlparse(norm)
    if not u.hostname or not (u.path or "/").lstrip("/"):
        return None
    user = unquote(u.username or "")
    pwd = unquote(u.password or "")
    host = u.hostname
    port = str(u.port or 5432)
    db = (u.path or "/").lstrip("/").split("/", 1)[0]
    q = parse_qs(u.query or "")
    sslmode = (q.get("sslmode") or ["prefer"])[0]
    # Supabase / облако — почти всегда нужен SSL
    if "supabase.com" in (host or "") or "pooler" in (host or ""):
        if sslmode in ("prefer", "allow", "disable"):
            sslmode = "require"
    args = ["--no-password", "-h", host, "-p", port, "-U", user, "-d", db]
    return args, pwd, sslmode


def _pg_connect(url: str) -> tuple[list[str], dict] | None:
    parsed = _parse_pg_url(url)
    if not parsed:
        return None
    args, pwd, sslmode = parsed
    env = dict(os.environ, PGPASSWORD=pwd, PGSSLMODE=sslmode)
    return args, env


def _dump_url_to_bytes(url: str, timeout: int = 300) -> bytes | None:
    """pg_dump -Fc с любого Postgres URL (локальный или MIGRATEBASE)."""
    conn = _pg_connect(url)
    if not conn:
        return None
    args, env = conn
    with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as tmp:
        path = tmp.name
    try:
        subprocess.run(
            ["pg_dump", "-Fc", *args, "-f", path],
            env=env,
            check=True,
            capture_output=True,
            timeout=timeout,
        )
        with open(path, "rb") as f:
            return f.read()
    except Exception as e:
        print(f"⚠️ pg_dump failed: {e}")
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def make_backup_bytes() -> bytes | None:
    """pg_dump (Postgres, custom format) или файл SQLite (только dev)."""
    if IS_POSTGRES:
        return _dump_url_to_bytes(DB_URL)
    # SQLite (dev): отдаём файл как есть
    if os.path.exists(DB_PATH):
        with open(DB_PATH, "rb") as f:
            return f.read()
    return None


def encrypt_backup_age(data: bytes) -> tuple[bytes | None, str | None]:
    """Шифрует дамп публичным ключом age (BACKUP_AGE_RECIPIENT). (ciphertext, err).

    Нужен бинарь `age` в PATH. Приватный ключ на сервер не кладём.
    """
    if not BACKUP_AGE_RECIPIENT:
        return None, "BACKUP_AGE_RECIPIENT не задан"
    with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as raw:
        raw.write(data)
        raw_path = raw.name
    out_path = raw_path + ".age"
    try:
        subprocess.run(
            ["age", "-r", BACKUP_AGE_RECIPIENT, "-o", out_path, raw_path],
            check=True,
            capture_output=True,
            timeout=120,
        )
        with open(out_path, "rb") as f:
            return f.read(), None
    except FileNotFoundError:
        return None, "бинарь age не найден (apt/brew install age)"
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b"")[:300].decode(errors="replace")
        return None, f"age: {detail}"
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    finally:
        for p in (raw_path, out_path):
            try:
                os.unlink(p)
            except OSError:
                pass


async def send_db_backup(chat_id: int, data: bytes | None = None) -> bool:
    """Резервная копия БД в Telegram одному получателю.

    При BACKUP_AGE_RECIPIENT — отправляем .dump.age (открытый дамп в чат не уходит).
    Служебные статусы админу остаются прямым bot.send_message (не notify_user).
    """
    payload = data if data is not None else await make_backup_bytes()
    if not payload:
        await bot.send_message(chat_id=chat_id, text="⚠️ Не удалось создать бэкап (проверь pg_dump/доступ к БД).")
        return False
    now_str = su.now().strftime("%Y-%m-%d_%H-%M")
    ext = "dump" if IS_POSTGRES else "db"
    caption_extra = ""
    if BACKUP_AGE_RECIPIENT:
        cipher, err = encrypt_backup_age(payload)
        if not cipher:
            await bot.send_message(
                chat_id=chat_id,
                text=f"⚠️ Бэкап снят, но age-шифрование не удалось: {err}. "
                     f"Открытый дамп в Telegram не отправляю.",
            )
            return False
        payload = cipher
        ext = f"{ext}.age"
        caption_extra = " · age"
    if len(payload) > _TG_DOC_MAX:
        await bot.send_message(
            chat_id=chat_id,
            text=f"⚠️ Дамп слишком большой для Telegram ({len(payload) // (1024 * 1024)} МБ). "
                 f"Синхронизация на MIGRATEBASE_URL всё равно выполняется, если задана "
                 f"(пока не BACKUP_SKIP_MIGRATEBASE).",
        )
        return False
    await _remember_backup_ok()
    await bot.send_document(
        chat_id=chat_id,
        document=BufferedInputFile(payload, filename=f"diary_backup_{now_str}.{ext}"),
        caption=(
            f"💾 <b>Резервная копия БД</b> ({now_str}, "
            f"{'PostgreSQL pg_dump' if IS_POSTGRES else 'SQLite'}{caption_extra})"
        ),
    )
    return True


async def send_backup_to_owners(data: bytes | None = None) -> int:
    """Рассылка дампа всем создателям (OWNER_IDS). Возвращает число успешных отправок."""
    payload = data if data is not None else await make_backup_bytes()
    recipients = list(dict.fromkeys([*OWNER_IDS, ADMIN_TG_ID] if ADMIN_TG_ID else list(OWNER_IDS)))
    ok_n = 0
    for chat_id in recipients:
        if not chat_id:
            continue
        try:
            if await send_db_backup(chat_id, payload):
                ok_n += 1
        except Exception as e:
            print(f"⚠️ Бэкап → {chat_id}: {e}")
    return ok_n


def _restore_dump_to_url(content: bytes, url: str) -> tuple[bool, str]:
    """pg_restore дампа на указанный Postgres. Tempfile только на время restore."""
    conn = _pg_connect(url)
    if not conn:
        return False, "Некорректный URL БД"
    args, env = conn
    with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as tmp:
        tmp.write(content)
        path = tmp.name
    try:
        subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-acl", *args, path],
            env=env,
            check=True,
            capture_output=True,
            timeout=600,
        )
        return True, "ok"
    except FileNotFoundError:
        return False, "pg_restore не найден (нужен postgresql-client)"
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b"")[:400].decode(errors="replace")
        if e.returncode == 1 and "FATAL" not in detail.upper():
            return True, "ok_with_warnings"
        return False, f"pg_restore: {detail}"
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def restore_db_from_bytes(content: bytes) -> tuple[bool, str]:
    """Restore в ЛОКАЛЬНУЮ рабочую БД (ручной restore из админки)."""
    if not IS_POSTGRES:
        if not content.startswith(b"SQLite format 3"):
            return False, "Это не файл SQLite-базы"
        tmp = DB_PATH + ".restore"
        with open(tmp, "wb") as f:
            f.write(content)
        os.replace(tmp, DB_PATH)
        return True, "ok"
    return _restore_dump_to_url(content, DB_URL)


async def sync_to_migratebase(data: bytes | None = None) -> tuple[bool, str]:
    """Выкачивает дамп локальной БД на зарубежную MIGRATEBASE_URL (полная перезаливка)."""
    if MIGRATEBASE_PULL:
        return False, "MIGRATEBASE_PULL=1 — этот инстанс только читает зарубежную БД, пуш отключён"
    if not MIGRATEBASE_URL:
        return False, "MIGRATEBASE_URL не задан"
    if not IS_POSTGRES:
        return False, "Синк на MIGRATEBASE_URL только из PostgreSQL"
    payload = data if data is not None else await make_backup_bytes()
    if not payload:
        return False, "Не удалось снять pg_dump"
    return _restore_dump_to_url(payload, MIGRATEBASE_URL)


async def restore_from_migratebase() -> tuple[bool, str]:
    """Дамп зарубежной MIGRATEBASE_URL → полная заливка в ЛОКАЛЬНУЮ БД.
    Локальные данные будут перезаписаны (в т.ч. привязки MAX на тестовом зеркале)."""
    if not MIGRATEBASE_URL:
        return False, "MIGRATEBASE_URL не задан в env"
    if not IS_POSTGRES:
        return False, "Загрузка с MIGRATEBASE только при PostgreSQL"
    payload = _dump_url_to_bytes(MIGRATEBASE_URL, timeout=600)
    if not payload:
        return False, "Не удалось снять pg_dump с зарубежной БД (проверь MIGRATEBASE_URL / SSL / доступ)"
    ok, msg = _restore_dump_to_url(payload, DB_URL)
    if not ok:
        return False, msg
    # Сбросить пул — после --clean старые соединения битые
    try:
        from app.core.database import engine, init_db_and_migrate
        await engine.dispose()
        await init_db_and_migrate()
        from app.core.groups import load_registry
        async with AsyncSessionLocal() as session:
            await load_registry(session)
    except Exception as e:
        return True, f"ok, но пост-обработка: {e}"
    return True, msg


async def _local_user_code_stats() -> tuple[int, int]:
    """(всего users, с непустым code) — чтобы после пулла сразу видеть, пуст ли дамп."""
    try:
        from sqlalchemy import func
        from app.models.models import User
        async with AsyncSessionLocal() as session:
            total = int((await session.execute(select(func.count()).select_from(User))).scalar() or 0)
            with_code = int((await session.execute(
                select(func.count()).select_from(User).where(
                    User.code.is_not(None), User.code != "",
                )
            )).scalar() or 0)
            return total, with_code
    except Exception:  # noqa: BLE001
        return 0, 0


async def pull_migratebase_job():
    """Крон/старт для зеркала (MAX): зарубеж → локально. Локальные правки затираются."""
    if not MIGRATEBASE_PULL:
        return
    print(
        "🌍 MIGRATEBASE_PULL: заливаю зарубежный дамп в локальную БД СЕЙЧАС "
        "(не жду крон; локальные привязки MAX будут стёрты)",
        flush=True,
    )
    try:
        ok, msg = await restore_from_migratebase()
        if ok:
            total, with_code = await _local_user_code_stats()
            print(f"✅ MIGRATEBASE → локально: {msg}", flush=True)
            print(
                f"👥 После пулла: users={total}, с кодом входа={with_code}",
                flush=True,
            )
            if with_code == 0:
                print(
                    "⚠️ В дампе нет кодов. На Telegram-боте сначала «Локально → MIGRATEBASE», "
                    "потом перезапусти MAX.",
                    flush=True,
                )
        else:
            print(f"⚠️ MIGRATEBASE → локально: {msg}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ MIGRATEBASE_PULL: {e}", flush=True)


async def backup_and_migrate():
    """Дамп локальной БД → Telegram создателям (+ age) + опционально MIGRATEBASE_URL.

    На диск бота дампы не складываем (только временный файл для pg_restore / age).
    Инстанс с MIGRATEBASE_PULL пуш на зарубеж не делает.
    После появления стабильных .dump.age имеет смысл выставить BACKUP_SKIP_MIGRATEBASE=1
    или убрать MIGRATEBASE_URL — открытый mirror на зарубежке становится лишним.
    """
    data = await make_backup_bytes()
    if not data:
        print("⚠️ backup_and_migrate: пустой дамп")
        return
    try:
        n = await send_backup_to_owners(data)
        print(f"💾 Бэкап отправлен создателям: {n}")
    except Exception as e:
        print(f"⚠️ Бэкап в Telegram: {e}")
    if MIGRATEBASE_PULL:
        print("ℹ️ MIGRATEBASE_PULL=1 — пуш на зарубежную БД пропущен (зеркало только читает)")
        return
    if BACKUP_SKIP_MIGRATEBASE and BACKUP_AGE_RECIPIENT:
        print(
            "ℹ️ BACKUP_SKIP_MIGRATEBASE=1 + age — открытый пуш на MIGRATEBASE пропущен "
            "(есть зашифрованные копии в Telegram)",
            flush=True,
        )
        return
    if MIGRATEBASE_URL:
        try:
            ok, msg = await sync_to_migratebase(data)
            if ok:
                print(f"🌍 Синхронизация на MIGRATEBASE_URL: {msg}")
            else:
                print(f"⚠️ MIGRATEBASE_URL: {msg}")
        except Exception as e:
            print(f"⚠️ MIGRATEBASE_URL sync: {e}")
    else:
        print("ℹ️ MIGRATEBASE_URL не задан — зарубежный cold-backup пропущен")


async def daily_auto_backup():
    """Автобэкап 21:00: создателям в Telegram + sync на MIGRATEBASE_URL."""
    try:
        await backup_and_migrate()
    except Exception as e:
        print(f"⚠️ Ошибка ежедневного бэкапа: {e}")


# --- Пуш нового ДЗ ---------------------------------------------------------------

async def push_new_homework(hw_id: int) -> int:
    """Пуш «новое ДЗ» всем авторизованным немьюченным студентам группы + админам."""
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            select(Homework, Subject).join(Subject, Homework.subject_id == Subject.id).where(Homework.id == hw_id)
        )).first()
        if not row:
            return 0
        hw, subj = row
        # Группа ДЗ (или все группы ЕГО потока, если ДЗ общее) + главные админы. Другие потоки — никогда.
        if is_shared_tag(hw.group_name):
            audience = groups_of_stream(stream_id_of(hw.group_name)) + [hw.group_name]
        else:
            audience = [hw.group_name]
        targets = (await session.execute(
            select(User).where(
                or_(User.group_name.in_(audience), User.role.in_(("admin", "uch_otdel", "director", "founder"))),
                User.is_muted == False,  # noqa: E712
            )
        )).scalars().all()

    text = (
        f"📚 <b>Новое домашнее задание!</b>\n\n"
        f"{su.esc(subj.emoji)} <b>{su.esc(subj.name)}</b>\n"
        f"🏷 {su.esc(hw.title)}\n"
        + (f"📅 Сдать до: {su.esc(hw.due_date)}\n" if hw.due_date else "")
        + "\nОткрой раздел «Домашка», чтобы посмотреть задание и файлы."
    )
    buttons = [[NotifyButton(text="📖 Открыть задание", callback=f"hw:v:{hw.id}")]]
    sent = 0
    for u in targets:
        if u.is_blocked:
            continue
        try:
            delivered = await notify_user(u, text, buttons=buttons)
            if delivered:
                sent += 1
        except Exception:
            pass
    return sent


# --- Дайджест оценок (3ч) ----------------------------------------------------------

async def send_batch_notifications():
    """Сводка оценок раз в 3 часа для batch_3h. is_notified ставится только после успешной отправки."""
    if await is_maintenance_active():
        return

    async with AsyncSessionLocal() as session:
        query = (
            select(Grade, User, Lesson, Subject)
            .join(User, Grade.student_id == User.id)
            .join(Lesson, Grade.lesson_id == Lesson.id)
            .join(Subject, Lesson.subject_id == Subject.id)
            .where(Grade.is_notified == False, User.notification_mode == "batch_3h")  # noqa: E712
        )
        records = (await session.execute(query)).all()
        if not records:
            return

        # user_id -> (user, [(grade, subject, lesson_type), ...])
        by_user: dict[int, tuple[User, list]] = {}
        for grade, user, lesson, subject in records:
            _, items = by_user.setdefault(user.id, (user, []))
            items.append((grade, subject, lesson.lesson_type))

        for user_id, (user, items) in by_user.items():
            if user.is_muted or user.is_blocked:
                continue
            lines = [
                f"• <b>{su.esc(subj.name)}</b> ({su.esc(ltype)}): <b>{su.esc(g.value)}</b>"
                for g, subj, ltype in items
            ]
            text = "🔔 <b>Сводка отметок за последние 3 часа:</b>\n\n" + "\n".join(lines) + "\n\n📱 Подробности — в дневнике."
            try:
                delivered = await notify_user(user, text)
                if delivered:
                    for g, _, _ in items:
                        g.is_notified = True  # помечаем только после фактической отправки
            except Exception:
                pass

        await session.commit()


# --- Утренний пуш (по группам, week_num) ----------------------------------------------

async def send_morning_schedule_push():
    """07:30: персональный пуш расписания на сегодня с учётом группы и недели."""
    if await is_maintenance_active():
        return
    n = su.now()
    if n.weekday() == 6:  # воскресенье
        return

    day_iso = su.today_iso(n)
    async with AsyncSessionLocal() as session:
        curr_week = await get_current_academic_week(session)
        users = (await session.execute(
            select(User).where(User.notification_mode != "off", User.is_muted == False)  # noqa: E712
        )).scalars().all()

        group_cache: dict[str, str] = {}
        for u in users:
            if u.is_blocked or not group_exists(u.group_name):
                continue
            group = u.group_name
            if group not in group_cache:
                lessons = lessons_dicts(await get_day_lessons(session, day_iso, group))
                if not lessons:
                    group_cache[group] = ""
                    continue
                wd = su.WEEKDAYS_FULL[n.weekday()]
                lines = [f"☀️ <b>Доброе утро, группа {group}!</b>", f"📅 {wd.capitalize()}, {su.fmt_dmy(day_iso)} ({curr_week}-я неделя):\n"]
                for ls in lessons:
                    if ls.get("status") == "canceled":
                        lines.append(f"✅ <s>{ls['pair_number']} пара ({ls['start_time']}) {su.esc(ls['subject_name'])}</s> ❌ <i>отменена</i>")
                    elif ls.get("status") == "replaced":
                        lines.append(f"⚠️ <b>{ls['pair_number']} пара ({ls['start_time']})</b> {su.esc(ls['subject_name'])} — <i>{su.esc(ls.get('replacement_note') or 'замена')}</i>")
                    else:
                        extra = f", ауд. {su.esc(ls['room'])}" if ls.get("room") else ""
                        lines.append(f"• <b>{ls['pair_number']} пара</b> ({ls['start_time']}–{ls['end_time']}): {su.esc(ls['subject_name'])} ({su.esc(ls['lesson_type'])}{extra})")
                group_cache[group] = "\n".join(lines)
            msg = group_cache[group]
            if not msg:
                continue
            try:
                await notify_user(u, msg)
            except Exception:
                pass
