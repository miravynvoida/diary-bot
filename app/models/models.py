from datetime import datetime
from sqlalchemy import BigInteger, String, ForeignKey, DateTime, Boolean, Integer, Float, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

class Stream(Base):
    """Поток — изолированное пространство из нескольких групп (например «1 курс ВВФ»).

    shared_tag — значение group_name для контента «для всех групп потока»: у потока по умолчанию
    это исторический "all", у остальных "all:<id>". Так общий контент одного потока не виден другим.
    """
    __tablename__ = "streams"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    shared_tag: Mapped[str] = mapped_column(String(20), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    groups: Mapped[list["Group"]] = relationship(back_populates="stream", order_by="Group.id")


class Group(Base):
    """Учебная группа. name глобально уникально и совпадает со значениями group_name в остальных таблицах."""
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(20), unique=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Вход без раздачи кодов: ссылка-приглашение (токен) и режим: off | approve (подтверждает староста) | auto
    invite_token: Mapped[str | None] = mapped_column(String(40), unique=True, index=True, nullable=True)
    join_mode: Mapped[str] = mapped_column(String(10), default="approve")

    stream: Mapped["Stream"] = relationship(back_populates="groups")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True, nullable=True)
    full_name: Mapped[str] = mapped_column(String(100), index=True)
    fio_norm: Mapped[str] = mapped_column(String(100), default="", index=True)
    # Шифрование (фаза 2): dual-read — plaintext остаётся, пока не сделан backfill (docs/encryption.md)
    fio_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # v1:<nonce>:<ct>
    fio_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)  # HMAC blind index
    code: Mapped[str] = mapped_column(String(10), default="", index=True) # 6-значный персональный код
    # Предпочтительный путь: hash + перевыпуск; plaintext code — legacy dual-read
    login_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Сайтовый логин (латиница из ФИО) и пароль (только пользователь; NULL = ещё не задан)
    login: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Личный код: один раз на сервис (после — только пароль / OTP / уже привязанный аккаунт)
    code_used_web: Mapped[bool] = mapped_column(Boolean, default=False)
    code_used_telegram: Mapped[bool] = mapped_column(Boolean, default=False)
    code_used_max: Mapped[bool] = mapped_column(Boolean, default=False)
    group_name: Mapped[str] = mapped_column(String(20), default="Р 26-2", index=True) # "Р 26-1" или "Р 26-2"
    
    # Роли:
    # 'admin' - 3 супер-админа с доступом к обеим группам
    # 'starosta' - староста своей группы
    # 'vip' - VIP-студент (доступ к ГДЗ и авторским материалам)
    # 'student' - стандартный студент
    role: Mapped[str] = mapped_column(String(20), default="student")
    is_vip: Mapped[bool] = mapped_column(Boolean, default=False)
    is_muted: Mapped[bool] = mapped_column(Boolean, default=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False) # Блокировка доступа к боту и дневнику
    ban_reason: Mapped[str] = mapped_column(String(200), default="")  # причина блокировки (видит студент)
    
    # Персональные настройки уведомлений
    notification_mode: Mapped[str] = mapped_column(String(20), default="batch_3h") # 'instant', 'batch_3h', 'off'
    notify_next_pair: Mapped[bool] = mapped_column(Boolean, default=True) # Напоминание перед парой
    notify_next_pair_min: Mapped[int] = mapped_column(Integer, default=30) # За сколько минут (5..90)
    notify_tomorrow: Mapped[bool] = mapped_column(Boolean, default=True) # Расписание на завтра
    notify_tomorrow_time: Mapped[str] = mapped_column(String(10), default="19:00") # Время вечерней сводки
    quiet_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_hw_tomorrow: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_hw_tomorrow_time: Mapped[str] = mapped_column(String(10), default="19:30")
    # Утренний опрос посещаемости — выключен по умолчанию, студент включает сам
    notify_attendance: Mapped[bool] = mapped_column(Boolean, default=False)
    theme: Mapped[str] = mapped_column(String(10), default="dark") # 'dark' / 'light'
    # MAX/web без FSM: JSON pending_action с TTL (опрос — причина текстом и т.п.)
    pending_action: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)

    last_visit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    visits_count: Mapped[int] = mapped_column(Integer, default=0)

    grades: Mapped[list["Grade"]] = relationship(back_populates="student", cascade="all, delete-orphan")
    attendance_records: Mapped[list["Attendance"]] = relationship(back_populates="student", cascade="all, delete-orphan")
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="student", cascade="all, delete-orphan")


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), index=True)
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True) # "all", "Р 26-1", "Р 26-2"
    emoji: Mapped[str] = mapped_column(String(10), default="📚")
    teacher: Mapped[str] = mapped_column(String(100), default="")
    teacher_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # User.id преподавателя

    lessons: Mapped[list["Lesson"]] = relationship(back_populates="subject", cascade="all, delete-orphan")
    homeworks: Mapped[list["Homework"]] = relationship(back_populates="subject", cascade="all, delete-orphan")


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True) # "Р 26-1", "Р 26-2", "all"
    date_str: Mapped[str] = mapped_column(String(20)) # "15.09" или "2026-10-23"
    pair_no: Mapped[int] = mapped_column(Integer, default=1)
    lesson_type: Mapped[str] = mapped_column(String(30), default="Практика") # Лекция, Практика, Лабораторная, Тетрадь
    topic: Mapped[str] = mapped_column(String(255), default="")
    start_time: Mapped[str] = mapped_column(String(10), default="08:30")
    end_time: Mapped[str] = mapped_column(String(10), default="10:00")
    room: Mapped[str] = mapped_column(String(30), default="")

    subject: Mapped["Subject"] = relationship(back_populates="lessons")
    grades: Mapped[list["Grade"]] = relationship(back_populates="lesson", cascade="all, delete-orphan")


class Grade(Base):
    __tablename__ = "grades"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id"))
    value: Mapped[str] = mapped_column(String(20)) # "5", "5/4", "3/Н", "Н", "Зач"
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Модификатор оценки от преподавателя: "" | "+" | "-"
    modifier: Mapped[str] = mapped_column(String(2), default="")
    is_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student: Mapped["User"] = relationship(back_populates="grades")
    lesson: Mapped["Lesson"] = relationship(back_populates="grades")


class Homework(Base):
    __tablename__ = "homework"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True) # Изоляция ДЗ по группам
    title: Mapped[str] = mapped_column(String(150))
    task_text: Mapped[str] = mapped_column(Text)
    solution_text: Mapped[str | None] = mapped_column(Text, nullable=True) # VIP доступ (ГДЗ и авторские решения)
    due_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    due_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    due_pair: Mapped[int | None] = mapped_column(Integer, nullable=True)  # номер пары, к которой задано (с due_date=YYYY-MM-DD)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    files: Mapped[str] = mapped_column(Text, default="[]") # JSON-список файлов telegram file_id
    published_at: Mapped[str] = mapped_column(String(30), default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    archived_at: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_ai_solved: Mapped[bool] = mapped_column(Boolean, default=False) # Решено с помощью AI нейросети-решебника

    subject: Mapped["Subject"] = relationship(back_populates="homeworks")


class HomeworkDone(Base):
    __tablename__ = "homework_done"
    __table_args__ = (
        UniqueConstraint("student_id", "homework_id", name="uq_homework_done"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    homework_id: Mapped[int] = mapped_column(ForeignKey("homework.id"))
    done_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("date", "student_id", name="uq_attendance_date_student"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[str] = mapped_column(String(20), index=True) # YYYY-MM-DD
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    group_name: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20)) # "full" (буду на всех), "late" (опоздаю), "partial" (часть пар пропущу), "none"/"sick" (не буду)
    missing_pairs: Mapped[str] = mapped_column(String(100), default="[]") # Номера пропущенных пар JSON [2, 3]
    late_pairs: Mapped[str] = mapped_column(String(100), default="[]")    # Пары, на которые опоздает (status="late")
    reason: Mapped[str | None] = mapped_column(String(120), nullable=True) # Причина (необязательно): заболел, к врачу…
    reason_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # AES-GCM dual-read (docs/encryption.md)
    # Необязательный конец периода отсутствия (YYYY-MM-DD, включительно). date — начало.
    until_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    responded_at: Mapped[str] = mapped_column(String(30))

    student: Mapped["User"] = relationship(back_populates="attendance_records")


class AttendanceSanctionLog(Base):
    """Ручные санкции создателя: выставление «Н» за регулярный пропуск опроса посещаемости.

    Только OWNER_IDS. Автоматически не ставится — только по явному действию создателя.
    """
    __tablename__ = "attendance_sanction_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(Integer, index=True)
    student_name: Mapped[str] = mapped_column(String(100), default="")
    group_name: Mapped[str] = mapped_column(String(20), index=True)
    subject_id: Mapped[int] = mapped_column(Integer, index=True)
    subject_name: Mapped[str] = mapped_column(String(100), default="")
    # JSON список ISO-дат опроса, за которые выставили Н
    dates_json: Mapped[str] = mapped_column(Text, default="[]")
    lesson_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    grade_value: Mapped[str] = mapped_column(String(10), default="Н")
    comment: Mapped[str] = mapped_column(String(255), default="")
    applied_by: Mapped[int] = mapped_column(Integer, index=True)
    applied_by_name: Mapped[str] = mapped_column(String(100), default="")
    created_at_msk: Mapped[str] = mapped_column(String(30), default="")


class GradeAuditLog(Base):
    """История изменений оценок старостами и администраторами"""
    __tablename__ = "grade_audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True)
    student_name: Mapped[str] = mapped_column(String(100))
    subject_name: Mapped[str] = mapped_column(String(100))
    lesson_date: Mapped[str] = mapped_column(String(20))
    old_value: Mapped[str] = mapped_column(String(20))
    new_value: Mapped[str] = mapped_column(String(20))
    changed_by_name: Mapped[str] = mapped_column(String(100))
    comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at_msk: Mapped[str] = mapped_column(String(30))


class SubjectRequirement(Base):
    """Критерии автомата по дисциплине"""
    __tablename__ = "subject_requirements"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), unique=True)
    min_grade: Mapped[float] = mapped_column(Float, default=4.0)
    min_attendance: Mapped[int] = mapped_column(Integer, default=50) # Мин. посещаемость 50%
    conditions_text: Mapped[str] = mapped_column(String(500), default="")
    automat_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class SubjectGroupRequirement(Base):
    """Критерии автомата дисциплины для конкретной группы (перекрывают общие)."""
    __tablename__ = "subject_group_requirements"
    __table_args__ = (
        UniqueConstraint("subject_id", "group_name", name="uq_subject_group_requirement"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    group_name: Mapped[str] = mapped_column(String(20), index=True)
    min_grade: Mapped[float] = mapped_column(Float, default=4.0)
    min_attendance: Mapped[int] = mapped_column(Integer, default=50)
    conditions_text: Mapped[str] = mapped_column(String(500), default="")
    automat_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class StoredFile(Base):
    """Канон вложений: строка + байты в локальном сторе и/или S3. Раздача через /api/files/{id}.

    tg_file_id — только кэш для повторной отправки в Telegram (не источник истины).
    s3_key — ключ объекта, если бэкенд S3 включён.
    """
    __tablename__ = "stored_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    storage_path: Mapped[str] = mapped_column(String(400))  # относительный путь внутри files/
    original_name: Mapped[str] = mapped_column(String(200), default="file")
    mime: Mapped[str] = mapped_column(String(120), default="application/octet-stream")
    size: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    s3_key: Mapped[str | None] = mapped_column(String(500), nullable=True, index=True)
    tg_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)


class SubjectMaterial(Base):
    """Электронная библиотека (общий каталог). group_name исторически есть, новые записи — «all»."""
    __tablename__ = "subject_materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    group_name: Mapped[str] = mapped_column(String(20), default="all") # "all", "Р 26-1", "Р 26-2"
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_id: Mapped[str | None] = mapped_column(String(255), nullable=True) # ID документа в Telegram
    storage_file_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # StoredFile.id
    # JSON-список вложений из бота: [{type, file_id, name}] — как у Homework.files
    files: Mapped[str] = mapped_column(Text, default="[]")
    is_vip_only: Mapped[bool] = mapped_column(Boolean, default=False) # Доступно только для VIP-студентов
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # User.id
    # JSON-список тегов: ["курс:1", "специальность:Р", "матан", …]
    tags: Mapped[str] = mapped_column(Text, default="[]")
    # Отображаемое имя автора (преподаватель); если пусто — берём ФИО uploaded_by
    author_name: Mapped[str] = mapped_column(String(100), default="")
    # Год издания (опционально) и короткий код для поиска (EL00042)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    catalog_code: Mapped[str | None] = mapped_column(String(16), unique=True, index=True, nullable=True)
    # Курсы, для которых учебник: JSON [1,2,3,4]
    courses: Mapped[str] = mapped_column(Text, default="[]")


class LectureNote(Base):
    """Конспекты: лекции/практики с текстом и вложениями (MVP)."""
    __tablename__ = "lecture_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True)
    kind: Mapped[str] = mapped_column(String(20), default="lecture")  # lecture | practice
    title: Mapped[str] = mapped_column(String(200))
    date_iso: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    pair: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body: Mapped[str] = mapped_column(Text, default="")
    files: Mapped[str] = mapped_column(Text, default="[]")  # JSON [{type, name, storage_id|file_id, url?}]
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScheduleItem(Base):
    """Сетка расписания звонков и пар по группам"""
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_name: Mapped[str] = mapped_column(String(20), default="Р 26-2", index=True) # Изоляция расписания
    week_num: Mapped[int] = mapped_column(Integer, index=True)
    day: Mapped[str] = mapped_column(String(10)) # ПН, ВТ, СР, ЧТ, ПТ, СБ
    date_iso: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True) # YYYY-MM-DD
    pair_number: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[str] = mapped_column(String(10), default="08:30")
    end_time: Mapped[str] = mapped_column(String(10), default="10:00")
    lesson_type: Mapped[str] = mapped_column(String(20), default="лек.") # лек., пр., лаб.
    subject_name: Mapped[str] = mapped_column(String(100))
    teacher: Mapped[str] = mapped_column(String(100), default="")
    room: Mapped[str] = mapped_column(String(30), default="")
    status: Mapped[str] = mapped_column(String(20), default="normal") # normal, canceled, replaced
    replacement_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    previous_room: Mapped[str | None] = mapped_column(String(30), nullable=True)  # старая аудитория, если поменялась


class Announcement(Base):
    """Объявления старост и администрации"""
    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True) # 'all' (обеим), 'Р 26-1', 'Р 26-2'
    title: Mapped[str] = mapped_column(String(150))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SystemSetting(Base):
    """Системные флаги (техработы, режим контрольной недели, сокрытие разделов)"""
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    # Text: шаблоны рассылки и прочий JSON не влезают в VARCHAR(255)
    value: Mapped[str] = mapped_column(Text, default="")

class DayNotice(Base):
    """Метка дня в расписании (предупреждения, отмены, собрания)"""
    __tablename__ = "day_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    date_iso: Mapped[str] = mapped_column(String(20), index=True) # YYYY-MM-DD
    group_name: Mapped[str] = mapped_column(String(20), default="all", index=True) # "Р 26-1", "Р 26-2", "all"
    text: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HomeworkViewed(Base):
    """Отметка о том, что студент открыл и просмотрел ДЗ"""
    __tablename__ = "homework_viewed"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    homework_id: Mapped[int] = mapped_column(ForeignKey("homework.id"))


class NotificationLog(Base):
    """Лог дедупликации уведомлений (чтобы не спамить студентам повторно)"""
    __tablename__ = "notification_logs"
    __table_args__ = (
        UniqueConstraint("day", "kind", "key", name="uq_notif_day_kind_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(50))
    key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Ticket(Base):
    """Почта: обращение студента (канал tech / group / teacher)."""
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Номер письма YYRRRR (год 2 цифры + порядковый в году), напр. 260001.
    number: Mapped[int | None] = mapped_column(Integer, unique=True, index=True, nullable=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    group_name: Mapped[str] = mapped_column(String(20), default="Р 26-2", index=True) # группа автора (изоляция)
    # Канал доставки: tech → owner; group → староста+admin+owner; teacher → teacher_ids
    channel: Mapped[str] = mapped_column(String(20), default="group", index=True)
    category: Mapped[str] = mapped_column(String(20), default="other") # grades | schedule | other (для group)
    # JSON-список user.id преподавателей-получателей (канал teacher)
    teacher_ids: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(String(150))
    subject_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # AES-GCM dual-read
    # JSON вложений первого письма: [{type, name, storage_id|file_id, url?}]
    files: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="open") # open | answered | closed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    student: Mapped["User"] = relationship(back_populates="tickets")
    replies: Mapped[list["TicketReply"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketReply.id"
    )


class TicketReply(Base):
    __tablename__ = "ticket_replies"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    author_id: Mapped[int | None] = mapped_column(Integer, nullable=True) # без FK: ответы остаются, даже если автора удалили
    author_name: Mapped[str] = mapped_column(String(100))
    author_role: Mapped[str] = mapped_column(String(20), default="student")
    text: Mapped[str] = mapped_column(Text)
    text_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # AES-GCM dual-read
    files: Mapped[str] = mapped_column(Text, default="[]")  # JSON вложений ответа
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    ticket: Mapped["Ticket"] = relationship(back_populates="replies")


# --- Мульти-платформа: идентичности, сессии, коды привязки, статистика ----------------------------------

class UserIdentity(Base):
    """Привязка внешнего аккаунта (сейчас MAX) к ЕДИНОМУ пользователю users.

    Telegram исторически хранится в users.tg_id, поэтому здесь его нет. Все данные (оценки, ДЗ, настройки)
    принадлежат User — платформа только способ войти, поэтому синхронизировать нечего."""
    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "external_id", name="uq_identity_provider_external"),
        UniqueConstraint("user_id", "provider", name="uq_identity_user_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(10))            # max
    external_id: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuthSession(Base):
    """Сессия сайта (Bearer-токен). В БД хранится только sha256 токена — утечка БД не даёт войти."""
    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(10), default="web")
    device: Mapped[str] = mapped_column(String(10), default="unknown")
    os: Mapped[str] = mapped_column(String(20), default="")
    browser: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class LinkCode(Base):
    """Одноразовый короткий код: выдаётся авторизованному пользователю (в боте), вводится на другой платформе."""
    __tablename__ = "link_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UsageEvent(Base):
    """Событие статистики для создателей: вход/открытие приложения/действие в боте.

    group_name и stream_id — СНИМОК на момент события (студента потом могут перевести/удалить — история верна).
    Персональных данных, кроме user_id, нет; IP не хранится."""
    __tablename__ = "usage_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)  # UTC
    user_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    group_name: Mapped[str] = mapped_column(String(20), default="", index=True)
    stream_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    role: Mapped[str] = mapped_column(String(12), default="")
    platform: Mapped[str] = mapped_column(String(10), index=True)   # telegram | max | web
    source: Mapped[str] = mapped_column(String(12), default="")     # bot | miniapp | site
    kind: Mapped[str] = mapped_column(String(10), default="open")   # open | login | bot
    is_session: Mapped[bool] = mapped_column(Boolean, default=True) # «вход»: начало сессии (для bot — пауза >30 мин)
    device: Mapped[str] = mapped_column(String(10), default="unknown")  # mobile | desktop | tablet | unknown
    os: Mapped[str] = mapped_column(String(20), default="")
    browser: Mapped[str] = mapped_column(String(20), default="")


class Prank(Base):
    """Одноразовый «прикол» от создателя: при открытии Mini App цель видит фото/видео N секунд."""
    __tablename__ = "pranks"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_user_id: Mapped[int] = mapped_column(Integer, index=True)
    storage_file_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="image")  # image | video
    duration_sec: Mapped[int] = mapped_column(Integer, default=5)
    caption: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    shown_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class JoinRequest(Base):
    """Заявка на вход по ссылке-приглашению группы (вместо личных кодов). Подтверждает староста/админ."""
    __tablename__ = "join_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_name: Mapped[str] = mapped_column(String(20), index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)       # строка списка группы, которую выбрал человек
    typed_name: Mapped[str] = mapped_column(String(100), default="")          # ФИО, если в списке не нашёл себя
    # Внешний id мессенджера: Telegram user id или MAX user id (см. provider)
    tg_id: Mapped[int] = mapped_column(BigInteger, index=True)
    tg_name: Mapped[str] = mapped_column(String(100), default="")             # имя/@username — для сверки старостой
    provider: Mapped[str] = mapped_column(String(10), default="telegram")     # telegram | max
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class UserRole(Base):
    """Мульти-роли пользователя. users.role — primary (наивысшая staff / иначе student)."""
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role", name="uq_user_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32), index=True)


class RoleDefinition(Base):
    """Определения ролей: встроенные + произвольные (создаёт только OWNER)."""
    __tablename__ = "role_definitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(80))
    built_in: Mapped[bool] = mapped_column(Boolean, default=False)
    # none | admin (можно выбрать в почте «Администрация») | tech (inbox техподдержки)
    mail_inbox: Mapped[str] = mapped_column(String(10), default="none")
    rank: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserCuratorGroup(Base):
    """Группы, которые курирует пользователь (обычно teacher+curator)."""
    __tablename__ = "user_curator_groups"
    __table_args__ = (UniqueConstraint("user_id", "group_name", name="uq_user_curator_group"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    group_name: Mapped[str] = mapped_column(String(20), index=True)


class DisciplineCatalog(Base):
    """Справочник дисциплин университета. Группы получают копии в `subjects`."""
    __tablename__ = "discipline_catalog"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    emoji: Mapped[str] = mapped_column(String(10), default="📚")


class DisciplineTeacher(Base):
    """Преподаватели, которые могут вести дисциплину из справочника."""
    __tablename__ = "discipline_teachers"
    __table_args__ = (UniqueConstraint("discipline_id", "teacher_user_id", name="uq_discipline_teacher"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    discipline_id: Mapped[int] = mapped_column(ForeignKey("discipline_catalog.id", ondelete="CASCADE"), index=True)
    teacher_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class StudentChangeRequest(Base):
    """Заявка старосты/зама на create/update/delete карточки студента (коды — без заявки)."""
    __tablename__ = "student_change_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(10))  # create | update | delete
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|approved|rejected
    group_name: Mapped[str] = mapped_column(String(20), index=True)
    target_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    requester_id: Mapped[int] = mapped_column(Integer, index=True)
    requester_name: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_note: Mapped[str] = mapped_column(String(200), default="")


class ExpulsionNotice(Base):
    """Уведомление об отчислении: pending → полный экран; acknowledged → плашка; cleared — снято админом."""
    __tablename__ = "expulsion_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_user_id: Mapped[int] = mapped_column(Integer, index=True)
    created_by: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    semester_label: Mapped[str] = mapped_column(String(80), default="1 семестр")
    deadline_text: Mapped[str] = mapped_column(String(120), default="")
    instruction: Mapped[str] = mapped_column(String(300), default="Обратитесь к старосте группы и преподавателям")
    debts_json: Mapped[str] = mapped_column(Text, default="[]")  # [{label, value}, ...]
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | acknowledged | cleared
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cleared_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
