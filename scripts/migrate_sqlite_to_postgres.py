#!/usr/bin/env python3
"""
Скрипт переноса данных из SQLite (diary.db) в PostgreSQL (DATABASE_URL).
Использование:
  DATABASE_URL="postgresql+asyncpg://user:pass@host:5432/dbname" python3 scripts/migrate_sqlite_to_postgres.py
Опционально можно передать путь к SQLite:
  SQLITE_PATH="diary.db" DATABASE_URL="..." python3 scripts/migrate_sqlite_to_postgres.py
"""

import os
import sys
import asyncio
from datetime import datetime
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select, text

# Добавляем корень проекта в путь импорта
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models.models import (
    Base,
    User,
    Subject,
    Lesson,
    Grade,
    Homework,
    HomeworkDone,
    HomeworkViewed,
    Attendance,
    ScheduleItem,
    Announcement,
    SubjectMaterial,
    SubjectRequirement,
    SystemSetting,
    GradeAuditLog,
    DayNotice,
    NotificationLog,
)
from app.core.database import init_db_and_migrate

MODELS_IN_ORDER = [
    (User, "users"),
    (Subject, "subjects"),
    (Lesson, "lessons"),
    (Grade, "grades"),
    (Homework, "homework"),
    (HomeworkDone, "homework_done"),
    (HomeworkViewed, "homework_views"),
    (Attendance, "attendance"),
    (ScheduleItem, "schedules"),
    (Announcement, "announcements"),
    (SubjectMaterial, "subject_materials"),
    (SubjectRequirement, "subject_requirements"),
    (SystemSetting, "system_settings"),
    (GradeAuditLog, "grade_audit_logs"),
    (DayNotice, "day_notices"),
    (NotificationLog, "notification_log"),
]


async def migrate():
    sqlite_path = os.getenv("SQLITE_PATH", "diary.db")
    pg_url = os.getenv("DATABASE_URL")

    if not pg_url or not ("postgres" in pg_url):
        print("❌ ОШИБКА: Переменная окружения DATABASE_URL не задана или не указывает на PostgreSQL.")
        print("Пример: DATABASE_URL='postgresql+asyncpg://user:pass@localhost:5432/mytuciservice'")
        sys.exit(1)

    if not os.path.exists(sqlite_path):
        print(f"❌ ОШИБКА: Исходный файл SQLite '{sqlite_path}' не найден.")
        sys.exit(1)

    sqlite_url = f"sqlite+aiosqlite:///{sqlite_path}"
    print(f"🚀 Старт миграции из SQLite ({sqlite_path}) -> PostgreSQL ({pg_url.split('@')[-1]})...")

    sqlite_engine = create_async_engine(sqlite_url)
    pg_engine = create_async_engine(pg_url)

    SqliteSession = sessionmaker(sqlite_engine, class_=AsyncSession, expire_on_commit=False)
    PgSession = sessionmaker(pg_engine, class_=AsyncSession, expire_on_commit=False)

    # 1. Применяем схему и миграции в целевом Postgres
    print("📦 Подготовка схемы и колонок в PostgreSQL...")
    async with pg_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # 2. Перенос таблиц по очереди
    summary = {}
    async with SqliteSession() as src_db, PgSession() as dst_db:
        for model_cls, table_name in MODELS_IN_ORDER:
            try:
                res = await src_db.execute(select(model_cls))
                records = res.scalars().all()
                count = 0

                for rec in records:
                    # Извлекаем атрибуты колонок
                    col_names = [col.name for col in model_cls.__table__.columns]
                    data = {c: getattr(rec, c) for c in col_names if hasattr(rec, c)}
                    
                    # Проверяем наличие по первичному ключу
                    pk_col = model_cls.__table__.primary_key.columns.values()[0].name
                    pk_val = data.get(pk_col)

                    existing = None
                    if pk_val is not None:
                        existing = await dst_db.get(model_cls, pk_val)

                    if not existing:
                        new_item = model_cls(**data)
                        dst_db.add(new_item)
                        count += 1

                await dst_db.commit()
                summary[table_name] = count
                print(f"  ✓ {table_name:22s}: перенесено {count} записей")
            except Exception as e:
                print(f"  ⚠️ Ошибка переноса таблицы {table_name}: {e}")
                summary[table_name] = f"ошибка: {e}"

        # 3. Синхронизируем последовательности автоинкремента в Postgres (ID sequences)
        print("🔢 Сброс последовательностей PostgreSQL (setval)...")
        for model_cls, table_name in MODELS_IN_ORDER:
            try:
                pk_col = model_cls.__table__.primary_key.columns.values()[0]
                if pk_col.type.python_type is int:
                    seq_sql = text(f"""
                        SELECT setval(
                            pg_get_serial_sequence('{table_name}', '{pk_col.name}'),
                            COALESCE((SELECT MAX({pk_col.name}) FROM {table_name}), 1)
                        );
                    """)
                    await dst_db.execute(seq_sql)
                    await dst_db.commit()
            except Exception:
                # Некоторые таблицы не имеют serial-последовательности (например composite PK)
                pass

    await sqlite_engine.dispose()
    await pg_engine.dispose()

    print("\n🎉 Миграция успешно завершена! Итоги переноса:")
    for tbl, cnt in summary.items():
        print(f"  • {tbl}: {cnt}")


if __name__ == "__main__":
    asyncio.run(migrate())
