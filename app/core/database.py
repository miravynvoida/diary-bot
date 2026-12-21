from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import inspect, text
from app.core.config import DB_URL, IS_POSTGRES

# Настройки пула соединений: для PostgreSQL настраиваем размер пула и проверку жизнеспособности
engine_kwargs = {"echo": False}
if IS_POSTGRES:
    engine_kwargs.update({
        "pool_size": 20,
        "max_overflow": 10,
        "pool_pre_ping": True,
        "pool_recycle": 1800,
    })
    # Локальный / embedded Postgres без TLS — иначе asyncpg лезет в SSL и в логе путаница
    try:
        _host = (urlparse(DB_URL.replace("postgresql+asyncpg://", "postgresql://", 1)).hostname or "").lower()
    except Exception:
        _host = ""
    if _host in ("127.0.0.1", "localhost"):
        engine_kwargs["connect_args"] = {"ssl": False}
        # Локальный Postgres в том же контейнере: pre-ping = лишний RTT на каждый checkout
        engine_kwargs["pool_pre_ping"] = False
else:
    # TG + MAX + API бьют в один файл; без timeout SQLite сразу даёт "database is locked"
    engine_kwargs["connect_args"] = {"timeout": 30}

engine = create_async_engine(DB_URL, **engine_kwargs)

if not IS_POSTGRES:
    from sqlalchemy import event

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_busy(dbapi_conn, _connection_record) -> None:  # noqa: ANN001
        try:
            dbapi_conn.execute("PRAGMA busy_timeout=30000")
            dbapi_conn.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

# Мягкие миграции: (таблица, колонка, DDL-тип). Применяются и под Postgres, и под SQLite.
# create_all НЕ добавляет колонки к уже существующим таблицам — только эти ALTER.
# Для Postgres используем ADD COLUMN IF NOT EXISTS (идемпотентно, без падения на повторе).
_COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
    ("users", "is_blocked", "BOOLEAN DEFAULT FALSE"),
    ("users", "notify_hw_tomorrow", "BOOLEAN DEFAULT TRUE"),
    ("users", "notify_hw_tomorrow_time", "VARCHAR(10) DEFAULT '18:00'"),
    ("users", "notify_next_pair", "BOOLEAN DEFAULT TRUE"),
    ("users", "notify_next_pair_min", "INTEGER DEFAULT 30"),
    ("users", "notify_tomorrow", "BOOLEAN DEFAULT TRUE"),
    ("users", "notify_tomorrow_time", "VARCHAR(10) DEFAULT '19:00'"),
    ("users", "quiet_mode", "BOOLEAN DEFAULT FALSE"),
    ("users", "theme", "VARCHAR(10) DEFAULT 'dark'"),
    ("users", "ban_reason", "VARCHAR(200) DEFAULT ''"),
    # Feature pack: опрос посещаемости opt-in (default OFF)
    ("users", "notify_attendance", "BOOLEAN NOT NULL DEFAULT FALSE"),
    # MAX без MemoryStorage: короткий JSON pending_action (TTL внутри payload)
    ("users", "pending_action", "VARCHAR(500)"),
    ("homework", "is_ai_solved", "BOOLEAN DEFAULT FALSE"),
    ("homework", "archived", "BOOLEAN DEFAULT FALSE"),
    ("homework", "archived_at", "VARCHAR(30)"),
    ("homework", "due_pair", "INTEGER"),
    ("tickets", "number", "INTEGER"),
    ("tickets", "channel", "VARCHAR(20) DEFAULT 'group'"),
    ("tickets", "teacher_ids", "TEXT"),
    ("tickets", "files", "TEXT DEFAULT '[]'"),
    ("ticket_replies", "files", "TEXT DEFAULT '[]'"),
    ("attendance", "late_pairs", "VARCHAR(100) DEFAULT '[]'"),
    ("attendance", "reason", "VARCHAR(120)"),
    # Feature pack: многодневное отсутствие
    ("attendance", "until_date", "VARCHAR(20)"),
    ("groups", "invite_token", "VARCHAR(40)"),
    ("groups", "join_mode", "VARCHAR(10) DEFAULT 'approve'"),
    ("join_requests", "provider", "VARCHAR(10) DEFAULT 'telegram'"),
    ("subjects", "teacher_user_id", "INTEGER"),
    ("subject_materials", "storage_file_id", "INTEGER"),
    ("subject_materials", "uploaded_by", "INTEGER"),
    ("subject_materials", "files", "TEXT DEFAULT '[]'"),
    # Feature pack: теги / автор материалов
    ("subject_materials", "tags", "TEXT DEFAULT '[]'"),
    ("subject_materials", "author_name", "VARCHAR(100) DEFAULT ''"),
    ("subject_materials", "year", "INTEGER"),
    ("subject_materials", "catalog_code", "VARCHAR(16)"),
    ("subject_materials", "courses", "TEXT DEFAULT '[]'"),
    # Feature pack: модификатор оценки преподавателя
    ("grades", "modifier", "VARCHAR(2) DEFAULT ''"),
    # Файлы: S3-ключ и кэш Telegram file_id (канон — StoredFile + /api/files)
    ("stored_files", "s3_key", "VARCHAR(500)"),
    ("stored_files", "tg_file_id", "VARCHAR(255)"),
    # Колоночное шифрование (additive dual-read; зеркало alembic/versions/0001_*.py — см. docs/encryption.md)
    ("users", "fio_enc", "TEXT"),
    ("users", "fio_hash", "VARCHAR(64)"),
    ("users", "login_code_hash", "VARCHAR(64)"),
    ("users", "login", "VARCHAR(40)"),
    ("users", "password_hash", "VARCHAR(200)"),
    ("users", "code_used_web", "BOOLEAN DEFAULT FALSE"),
    ("users", "code_used_telegram", "BOOLEAN DEFAULT FALSE"),
    ("users", "code_used_max", "BOOLEAN DEFAULT FALSE"),
    ("attendance", "reason_enc", "TEXT"),
    ("tickets", "subject_enc", "TEXT"),
    ("ticket_replies", "text_enc", "TEXT"),
    ("schedules", "previous_room", "VARCHAR(30)"),
    ("subject_requirements", "automat_enabled", "BOOLEAN DEFAULT TRUE"),
]


def _ensure_columns(sync_conn) -> list[str]:
    """Добавляет отсутствующие колонки. Возвращает список применённых миграций.

    Postgres: ADD COLUMN IF NOT EXISTS (безопасно при рестарте / гонке).
    SQLite: inspect + ADD COLUMN (IF NOT EXISTS с 3.35+ тоже ок, но inspect надёжнее на старых).
    Ошибка одной колонки не откатывает остальные (SAVEPOINT).
    """
    inspector = inspect(sync_conn)
    applied: list[str] = []
    existing_tables = set(inspector.get_table_names())
    for table, column, ddl in _COLUMN_MIGRATIONS:
        if table not in existing_tables:
            continue  # таблицу создаст create_all
        cols = {c["name"] for c in inspector.get_columns(table)}
        if column in cols:
            continue
        sp = sync_conn.begin_nested()  # SAVEPOINT — сбой одной колонки не убивает транзакцию
        try:
            if IS_POSTGRES:
                sync_conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")
                )
            else:
                # SQLite 3.35+ понимает IF NOT EXISTS; на более старых — уже проверили inspect
                try:
                    sync_conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")
                    )
                except Exception:
                    sync_conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            sp.commit()
            applied.append(f"{table}.{column}")
            # inspector кэширует колонки — обновляем снимок для следующих проверок той же таблицы
            inspector = inspect(sync_conn)
            existing_tables = set(inspector.get_table_names())
        except Exception as e:
            sp.rollback()
            print(f"⚠️ Миграция {table}.{column} не применилась: {e}")
    return applied


async def init_db_and_migrate() -> list[str]:
    """Создаёт таблицы и мягко досоздаёт отсутствующие колонки.

    Важно: все ORM-модели должны быть импортированы до create_all, иначе новые таблицы
    (например attendance_sanction_logs) не появятся в Base.metadata.
    Индексы/бэкфиллы — отдельной транзакцией, чтобы их сбой не откатил ALTER COLUMN.
    """
    # Регистрируем ВСЕ таблицы на Base.metadata (не только User из run.py).
    import app.models.models  # noqa: F401

    applied: list[str] = []
    async with engine.begin() as conn:
        if not IS_POSTGRES:
            try:
                await conn.execute(text("PRAGMA journal_mode=WAL;"))
            except Exception:
                pass
        await conn.run_sync(Base.metadata.create_all)
        applied = await conn.run_sync(_ensure_columns)

    if applied:
        print(f"✅ Миграции колонок применены: {', '.join(applied)}")
    else:
        print("ℹ️ Мягкие миграции колонок: новых не потребовалось")

    # Отдельная транзакция + savepoint на каждый шаг: в Postgres один упавший
    # CREATE UNIQUE INDEX иначе оставляет «current transaction is aborted» и валит всё ниже.
    async with engine.begin() as conn:
        async def _step(label: str, sql: str) -> None:
            try:
                async with conn.begin_nested():
                    await conn.execute(text(sql))
            except Exception as e:  # noqa: BLE001
                print(f"⚠️ {label}: {e}")

        await _step("Бэкфилл tickets.number", "UPDATE tickets SET number = id WHERE number IS NULL")
        await _step(
            "Индекс ix_tickets_number",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_tickets_number ON tickets (number)",
        )
        await _step(
            "Уникальный индекс users.login",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_login ON users (login)",
        )
        # Дубли (date, student_id) в старой БД не дают создать UNIQUE INDEX — оставляем строку с max(id).
        # Вложенный SELECT нужен и SQLite, и Postgres: иначе DELETE видит ту же таблицу.
        await _step(
            "Дедуп attendance (date, student_id)",
            "DELETE FROM attendance WHERE id IN ("
            "SELECT id FROM ("
            "SELECT a.id AS id FROM attendance a "
            "WHERE EXISTS ("
            "SELECT 1 FROM attendance b "
            "WHERE b.date = a.date AND b.student_id = a.student_id AND b.id > a.id"
            ")) AS attendance_dups)",
        )
        await _step(
            "Уникальный индекс (uq_attendance_date_student)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_date_student ON attendance (date, student_id)",
        )
        await _step(
            "Уникальный индекс (uq_homework_done)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_homework_done ON homework_done (student_id, homework_id)",
        )
        # Шаблоны рассылки — JSON длиннее VARCHAR(255)
        if IS_POSTGRES:
            await _step(
                "system_settings.value → TEXT",
                "ALTER TABLE system_settings ALTER COLUMN value TYPE TEXT",
            )
        # Один раз: снова включить утренний опрос всем (кто не хочет — выключит в кабинете бота).
        # Флаг в system_settings, чтобы не затирать ручные выключения на следующих рестартах.
        try:
            async with conn.begin_nested():
                row = (await conn.execute(
                    text("SELECT value FROM system_settings WHERE key = 'att_notify_forced_2026_12'")
                )).first()
                if not row:
                    await conn.execute(text(
                        "UPDATE users SET notify_attendance = TRUE "
                        "WHERE COALESCE(is_blocked, FALSE) = FALSE "
                        "AND role IN ('student', 'vip', 'starosta', 'admin')"
                    ))
                    await conn.execute(text(
                        "INSERT INTO system_settings (key, value) "
                        "VALUES ('att_notify_forced_2026_12', '1')"
                    ))
                    print("✅ Утренний опрос включён всем (att_notify_forced_2026_12)")
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ Force notify_attendance: {e}")

        # Переименование "Высшая математика" -> "Математика" (без использования Unicode lower)
        for tbl, col in [("subjects", "name"), ("schedules", "subject_name"), ("grade_audit_logs", "subject_name")]:
            await _step(
                f"Rename math in {tbl}.{col}",
                f"UPDATE {tbl} SET {col} = 'Математика' WHERE {col} LIKE '%Высшая математика%' OR {col} LIKE '%высшая математика%'",
            )

        # Бэкфилл user_roles из users.role (+ vip-флаг)
        await _step(
            "Бэкфилл user_roles из users.role",
            "INSERT INTO user_roles (user_id, role) "
            "SELECT u.id, u.role FROM users u "
            "WHERE u.role IS NOT NULL AND u.role != '' "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM user_roles ur WHERE ur.user_id = u.id AND ur.role = u.role"
            ")",
        )
        await _step(
            "Бэкфилл user_roles vip",
            "INSERT INTO user_roles (user_id, role) "
            "SELECT u.id, 'vip' FROM users u "
            "WHERE COALESCE(u.is_vip, FALSE) = TRUE "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM user_roles ur WHERE ur.user_id = u.id AND ur.role = 'vip'"
            ")",
        )
        # Миграция admin → uch_otdel (одноразово)
        await _step(
            "Миграция users.role admin→uch_otdel",
            "UPDATE users SET role = 'uch_otdel' WHERE role = 'admin'",
        )
        # Сначала удаляем admin, если uch_otdel уже есть; остальных admin→uch_otdel
        await _step(
            "Удаление user_roles.admin при наличии uch_otdel",
            "DELETE FROM user_roles WHERE role = 'admin' AND user_id IN ("
            "SELECT user_id FROM user_roles WHERE role = 'uch_otdel')",
        )
        await _step(
            "Миграция user_roles admin→uch_otdel",
            "UPDATE user_roles SET role = 'uch_otdel' WHERE role = 'admin'",
        )

    return applied
