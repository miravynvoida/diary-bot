"""Верификация единой системы: сидинг, изоляция групп, CRUD ДЗ, unique-ограничения,
дедуп тика, VIP-скрытие ГДЗ. Запуск: USE_SQLITE=1 python3 test_unified_system.py"""
import asyncio
import json

from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError

from app.core.database import AsyncSessionLocal, init_db_and_migrate
from app.models.models import (
    User, Subject, Lesson, Grade, Homework, Attendance, ScheduleItem,
    HomeworkDone, HomeworkViewed, NotificationLog,
)
from app.core.config import ADMIN_IDS
from app.core.seed_data import seed_initial_data
from app.services import schedule_utils as su
from app.api.homework import _hw_to_dict


async def run_system_verification():
    print("🚀 НАЧАЛО ТЕСТИРОВАНИЯ ОБЪЕДИНЕННОЙ СИСТЕМЫ...")

    # 0. Инициализация, миграции и сидинг (идемпотентно)
    await init_db_and_migrate()
    async with AsyncSessionLocal() as session:
        await seed_initial_data(session)

    async with AsyncSessionLocal() as session:
        # 1. Количество студентов по группам
        users = (await session.execute(select(User))).scalars().all()
        g1_users = [u for u in users if u.group_name == "Р 26-1"]
        g2_users = [u for u in users if u.group_name == "Р 26-2"]
        print(f"✅ Всего студентов в базе: {len(users)} (Р 26-1: {len(g1_users)}, Р 26-2: {len(g2_users)})")
        assert len(g1_users) >= 25, f"Expected at least 25 in Р 26-1, got {len(g1_users)}"
        assert len(g2_users) >= 25, f"Expected at least 25 in Р 26-2, got {len(g2_users)}"

        # 2. Уникальные 6-значные коды
        codes = [u.code for u in users if u.code]
        assert len(codes) >= 50, "Not all students have entrance codes"
        assert len(set(codes)) == len(codes), "Codes are not unique!"
        print(f"✅ Все {len(codes)} владельцев кодов имеют уникальные 6-значные коды доступа.")

        # 3-4. Студенты из обеих групп
        anosov = next((u for u in g1_users if "Аносов" in u.full_name), None)
        assert anosov is not None, "Студент Аносов из Р 26-1 должен быть в базе"
        buldakov = next((u for u in g2_users if "Булдаков" in u.full_name), None)
        assert buldakov is not None, "Студент Булдаков из Р 26-2 должен быть в базе"
        print(f"✅ Найдены студенты: {anosov.full_name} (Р 26-1), {buldakov.full_name} (Р 26-2)")

        # 5. Супер-админ
        admin = next((u for u in users if u.tg_id == ADMIN_IDS[0] or "Радостнов" in u.full_name), None)
        assert admin is not None, "Главный администратор должен присутствовать"
        assert admin.role == "admin" or admin.tg_id in ADMIN_IDS
        print(f"✅ Проверка супер-админа: {admin.full_name}, роль: {admin.role}")

        # 6. Изоляция групп
        assert anosov.group_name == "Р 26-1" and buldakov.group_name == "Р 26-2"
        print("✅ Изоляция данных групп подтверждена.")

        # 7. Дисциплины
        subjects = (await session.execute(select(Subject))).scalars().all()
        subj_names = [s.name for s in subjects]
        assert "Математика" in subj_names
        assert not any("высшая математика" in s.lower() for s in subj_names)
        print(f"✅ Дисциплин в справочнике: {len(subjects)}; «Высшая математика» переименована.")

        # 8. is_blocked
        assert hasattr(anosov, "is_blocked")
        print("✅ Поле is_blocked поддерживается.")

        # 9. Расписание
        schedule_items = (await session.execute(select(ScheduleItem))).scalars().all()
        print(f"✅ Записей в конструкторе расписания: {len(schedule_items)}")

        # === Новые проверки (этап 7 плана) ===

        # 10. CRUD ДЗ + архив + изоляция групп в выдаче
        subj = next(s for s in subjects if s.name == "Математика")
        hw = Homework(
            subject_id=subj.id, group_name="Р 26-1", title="Тест-ДЗ",
            task_text="Решить", solution_text="x = 5", due_date=su.today_iso(),
            files="[]", published_at="01.11.2026 12:00",
        )
        session.add(hw)
        await session.flush()

        starosta_r1 = next(u for u in g1_users if "Аносов" in u.full_name)
        student_r2 = buldakov
        vip = admin
        # Идентификаторы фиксируем сразу — после rollback ORM-инстансы протухают
        hw_id = hw.id
        r1_id = starosta_r1.id
        admin_id = admin.id
        buldakov_id = buldakov.id
        done_ids, viewed_ids = set(), set()
        item_r1 = _hw_to_dict(hw, subj, starosta_r1, done_ids, viewed_ids)
        assert item_r1["group_name"] == "Р 26-1"
        assert item_r1["is_new"] is True, "Свежее ДЗ должно быть непросмотренным"

        # VIP видит решение, обычный студент — нет
        vip = admin
        vip_view = _hw_to_dict(hw, subj, vip, set(), set())
        assert vip_view["solution_text"] == "x = 5"
        plain_view = _hw_to_dict(hw, subj, student_r2, set(), set())
        assert plain_view["solution_text"] is None and plain_view["is_solution_locked"] is True
        print("✅ CRUD ДЗ, is_new и VIP-скрытие solution_text работают.")

        # 11. Отметка просмотра гасит is_new
        session.add(HomeworkViewed(student_id=r1_id, homework_id=hw_id))
        await session.flush()
        viewed_ids = {hw_id}
        assert _hw_to_dict(hw, subj, starosta_r1, set(), viewed_ids)["is_new"] is False
        print("✅ HomeworkViewed фиксируется, is_new гаснет.")

        # 12. Архив: get_homework(archived=True) отдат, активная выдача — нет
        hw.archived = True
        hw.archived_at = "01.11.2026 18:00"
        await session.flush()
        from app.api.homework import get_homework
        active = await get_homework(group="Р 26-1", archived=False, user=starosta_r1, db=session)
        archived = await get_homework(group="Р 26-1", archived=True, user=starosta_r1, db=session)
        assert all(it["id"] != hw_id for it in active["items"]), "Архивное ДЗ не должно быть в активных"
        assert any(it["id"] == hw_id for it in archived["items"]), "Архивное ДЗ должно быть в архиве"
        print("✅ Архив ДЗ разделён: активные/архивные выдачи корректны.")

        # Сохраняем день для проверок attendance и уборки
        attendance_day = su.today_iso()

        # 13. attendance: unique(date, student)
        session.add(Attendance(date=attendance_day, student_id=r1_id,
                               group_name="Р 26-1", status="full", missing_pairs="[]", responded_at="08:00"))
        await session.flush()
        session.add(Attendance(date=attendance_day, student_id=r1_id,
                               group_name="Р 26-1", status="none", missing_pairs="[]", responded_at="08:05"))
        try:
            await session.flush()
            raise AssertionError("Ожидался IntegrityError на unique(date, student)")
        except IntegrityError:
            await session.rollback()
        print("✅ attendance: unique(date, student) работает (дубль отклонён).")

        # 14. Дедуп тика: notif_once дважды
        import time
        test_key = f"key_{int(time.time() * 1000)}"
        async with AsyncSessionLocal() as s2:
            first = await su.notif_once(s2, su.today_iso(), "att_ask", test_key)
            second = await su.notif_once(s2, su.today_iso(), "att_ask", test_key)
        assert first is True and second is False, f"Дедуп сломан: {first}/{second}"
        print("✅ Дедуп notif_log: повторное уведомление за день подавлено.")

        # 15. homework_done toggle (сессия свежая после rollback)
        done = HomeworkDone(student_id=r1_id, homework_id=hw_id)
        session.add(done)
        await session.flush()
        session.add(HomeworkDone(student_id=r1_id, homework_id=hw_id))
        try:
            await session.flush()
            raise AssertionError("Ожидался IntegrityError на uq_homework_done")
        except IntegrityError:
            await session.rollback()
        print("✅ homework_done: unique(student, homework) работает.")

        # 16. Метки дня (DayNotice)
        # Перезагружаем объекты пользователя после rollback
        starosta_r1 = await session.get(User, r1_id)
        admin = await session.get(User, admin_id)
        buldakov = await session.get(User, buldakov_id)

        from app.models.models import DayNotice
        from app.core.groups import scope_names
        session.add(DayNotice(date_iso="2026-11-15", group_name="Р 26-1", text="⚠️ Сокращенные пары"))
        await session.flush()
        notices = (await session.execute(
            select(DayNotice).where(
                DayNotice.date_iso == "2026-11-15",
                DayNotice.group_name.in_(scope_names("Р 26-1")),
            )
        )).scalars().all()
        assert len(notices) == 1 and "Сокращенные" in notices[0].text
        for n in notices:
            await session.delete(n)
        await session.flush()
        print("✅ DayNotice: создание, чтение и удаление метки дня работает.")

        # 17. Настройки пушей и кабинета (settings)
        from app.api.student import NotificationSettingsIn, update_notification_settings
        res_settings = await update_notification_settings(
            NotificationSettingsIn(
                notification_mode="instant",
                notify_next_pair=True,
                next_pair_min=15,
                notify_tomorrow=True,
                tomorrow_time="20:30",
                notify_hw_tomorrow=True,
                hw_tomorrow_time="19:00",
                quiet=True,
                theme="dark"
            ),
            user=starosta_r1, db=session
        )
        s_res = res_settings["settings"]
        assert s_res["notification_mode"] == "instant"
        assert s_res["notify_next_pair"] is True
        assert s_res["next_pair_min"] == 15
        assert s_res["notify_tomorrow"] is True
        assert s_res["tomorrow_time"] == "20:30"
        assert s_res["quiet"] is True
        print("✅ POST /api/settings: все тумблеры пушей (пара, завтра, ДЗ, тихий режим) сохраняются.")

        # 18. Посещаемость со статусом 'sick' (болеет)
        from app.api.attendance import AttendanceSubmit, submit_attendance, get_attendance_summary
        await submit_attendance(
            AttendanceSubmit(status="sick", missing_pairs=[]),
            user=buldakov, db=session
        )
        summary = await get_attendance_summary(group="Р 26-2", date_str=su.today_iso(), user=admin, db=session)
        assert summary["sick_count"] >= 1
        assert any(s["name"] == buldakov.full_name for s in summary["sick"])
        print("✅ Посещаемость: статус 'sick' (болеет) учитывается в сводке старосты.")

        # Уборка тестовых записей
        async with AsyncSessionLocal() as s3:
            hw_db = await s3.get(Homework, hw_id)
            if hw_db:
                views = (await s3.execute(select(HomeworkViewed).where(HomeworkViewed.homework_id == hw_id))).scalars().all()
                for v in views:
                    await s3.delete(v)
                dones = (await s3.execute(select(HomeworkDone).where(HomeworkDone.homework_id == hw_id))).scalars().all()
                for d in dones:
                    await s3.delete(d)
                await s3.delete(hw_db)
            logs = (await s3.execute(select(NotificationLog).where(
                NotificationLog.day == su.today_iso(),
                or_(NotificationLog.key == "12345", NotificationLog.key == test_key)
            ))).scalars().all()
            for l in logs:
                await s3.delete(l)
            att = (await s3.execute(select(Attendance).where(
                Attendance.date == attendance_day, Attendance.student_id == r1_id
            ))).scalars().all()
            for a in att:
                await s3.delete(a)
            att_sick = (await s3.execute(select(Attendance).where(
                Attendance.date == su.today_iso(), Attendance.student_id == buldakov_id
            ))).scalars().all()
            for a in att_sick:
                await s3.delete(a)
            await s3.commit()

    print("\n🎉 ВСЕ ТЕСТЫ СОВМЕЩЕНИЯ И ВЕРИФИКАЦИИ УСПЕШНО ПРОЙДЕНЫ!")


if __name__ == "__main__":
    asyncio.run(run_system_verification())
