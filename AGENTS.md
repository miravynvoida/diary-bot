# AGENTS.md — карта проекта «Инфобот / Электронный деканат ВВФ МТУСИ»

Документ для AI-агентов и разработчиков. **Код здесь не менять «ради рефакторинга»** — сначала понять инварианты ниже.

Продукт: единый Telegram-бот + FastAPI + Mini App / веб-дневник для групп потока (сид: **Р 26-1** / **Р 26-2**). Версия в коде: **V2.5 Multi-Group**. Есть **тестовое зеркало в мессенджере MAX** (отдельный контейнер на Bothost): тот же код, своя локальная БД, данные подтягиваются с зарубежного cold-backup (`MIGRATEBASE`).

---

## 1. Стек

| Слой | Технологии |
|------|------------|
| Runtime | Python 3, один процесс |
| HTTP API / UI-хостинг | FastAPI + Uvicorn |
| Telegram-бот | aiogram 3.x (long polling) |
| MAX-бот (тест) | Bot API `platform-api2.max.ru` (webhook и/или long polling); TLS — корневой сертификат Минцифры |
| ORM / БД | SQLAlchemy 2.0 async |
| БД (прод / зеркало) | **PostgreSQL** через `asyncpg` (часто embedded в Docker: `DATA_DIR=/app/data`) |
| БД (dev) | SQLite + `aiosqlite` (WAL), только если нет `DATABASE_URL` / `SQL_*` или `USE_SQLITE=1` |
| Cold-backup | `MIGRATEBASE_URL` (зарубежный Postgres): Telegram **пушит** дамп; зеркало MAX **только читает** (`MIGRATEBASE_PULL=1`) |
| Планировщик | APScheduler (`AsyncIOScheduler`) |
| Фронт (боевой UI) | `new-site/` (React 19 + Vite + Tailwind 4) → сборка `new-site/dist`, раздаётся FastAPI на `/` и `/admin` |
| Фронт (старый UI) | `static/index.html`, `static/admin.html` — доступны на `/legacy`, `/legacy/admin`; `USE_LEGACY_UI=1` возвращает их на `/` |
| Фронт (альтернатива / PWA) | `webapp/` (`app.js`, `admin.js`, `sw.js`) — **не монтируется** из `run.py` |
| Прочее | openpyxl (Excel-журнал), httpx, gspread/google-auth (зависимости есть), python-dotenv |

Точка входа: **`run.py`** — поднимает FastAPI lifespan, сидинг, APScheduler, регистрацию роутеров бота и polling.

---

## 2. Карта папок

```
superduper-telegram-bot-3/
├── run.py                      # Единственный entrypoint (API + bot + jobs)
├── requirements.txt
├── package.json                # npm scripts → python3 run.py
├── metadata.json               # Описание апплета / capability Gemini
├── AGENTS.md                   # Этот файл
├── test_unified_system.py      # Смоук/интеграционные проверки
├── scripts/
│   └── migrate_sqlite_to_postgres.py
├── app/
│   ├── core/
│   │   ├── config.py           # ENV, группы, сетка звонков, календарь
│   │   ├── database.py         # engine, session, мягкие миграции колонок
│   │   ├── security.py         # WebApp initData, RBAC, group access
│   │   ├── seed_data.py        # Студенты, предметы, админы, SystemSetting
│   │   └── errors.py           # AppError + ErrorCode
│   ├── models/
│   │   └── models.py           # Все ORM-таблицы
│   ├── api/                    # FastAPI-роутеры (/api/...)
│   │   ├── student.py          # /api/me, settings, overview, subjects…
│   │   ├── journal.py          # lessons, grades, bulk, urgent
│   │   ├── admin.py            # студенты, VIP, maintenance, audit…
│   │   ├── schedule.py         # CRUD сетки расписания
│   │   ├── homework.py
│   │   ├── materials.py
│   │   ├── announcements.py
│   │   ├── attendance.py
│   │   ├── auth.py             # web/max link, sessions, link-code
│   │   ├── max_bot.py          # вебхук + long polling MAX (/start, привязка)
│   │   └── ocr_diff.py         # OCR-сканер журнала (scan/commit)
│   ├── bot/
│   │   ├── loader.py           # Bot + Dispatcher(MemoryStorage)
│   │   ├── middlewares.py      # AuthMiddleware, IsAdmin, IsStaff
│   │   ├── keyboards.py        # Все inline-клавиатуры + схема callback
│   │   ├── states.py           # FSM StatesGroup
│   │   └── handlers/
│   │       ├── __init__.py     # build_student_routers / build_menu_router
│   │       ├── auth.py         # /start, онбординг ФИО→код  ✅ АКТИВЕН
│   │       ├── menu.py         # home, grades, help         ✅
│   │       ├── schedule.py     # sch:*                     ✅
│   │       ├── homework.py     # hw:*                      ✅
│   │       ├── attendance.py   # att:*                     ✅
│   │       ├── cabinet.py      # cab:*                     ✅
│   │       ├── materials.py    # tb:*                      ✅
│   │       ├── start.py        # ⚠️ LEGACY, НЕ подключён к dp
│   │       ├── admin.py        # ⚠️ LEGACY, НЕ подключён к dp
│   │       └── admin/          # Активная админ-панель (IsAdmin)
│   │           ├── __init__.py # build_admin_router()
│   │           ├── panel.py    # adm, backup, codes, notice, excel
│   │           ├── homework.py # мастер ДЗ HwNewSG
│   │           ├── schedule.py
│   │           ├── students.py
│   │           ├── broadcast.py# рассылка + ручной опрос
│   │           ├── disciplines.py
│   │           ├── textbooks.py
│   │           ├── statistics.py
│   │           └── excel_import.py
│   └── services/
│       ├── schedule_utils.py   # Единый источник правды: даты, пары, notif_once
│       ├── jobs.py             # Минутный tick (опрос, пары, ДЗ, завтра)
│       ├── scheduler.py        # batch 3ч, backup 21:00, MIGRATEBASE push/pull
│       ├── max_api.py          # клиент MAX Bot API (+ TLS Минцифры)
│       ├── notify.py           # каналы telegram/max (jobs пока шлют через aiogram)
│       ├── tg_files.py         # file_id → send_*, FakeTarget
│       └── audit.py            # Заготовка (сейчас пустой файл)
├── certs/
│   └── russian_trusted_root_ca.pem  # НУЦ Минцифры для platform-api2.max.ru
├── static/                     # То, что реально отдаёт FastAPI
│   ├── index.html              # Студенческий дневник (Mini App)
│   ├── admin.html              # Панель старосты/админа
│   └── schedule_admin.html
└── webapp/                     # Отдельный фронт (не mount в run.py)
    ├── index.html, app.js, admin.js, style.css, sw.js, …
```

---

## 3. Архитектура (как устроено в рантайме)

```
┌─────────────────────────────────────────────────────────┐
│                     run.py (uvicorn)                     │
│  lifespan: init_db → [MIGRATEBASE_PULL?] → seed → jobs │
│            → Telegram polling? → MAX webhook/polling?  │
├──────────────┬──────────────────────┬───────────────────┤
│  FastAPI     │  aiogram Dispatcher  │  APScheduler      │
│  /api/*      │  AuthMiddleware      │  tick @ :00 sec   │
│  / /admin    │  student → admin →   │  batch 3h         │
│  /api/max/*  │  menu (fallback)     │  backup / pull    │
└──────┬───────┴──────────┬───────────┴─────────┬─────────┘
       │                  │                     │
       └──────────────────┴─────────────────────┘
                          │
         локальный Postgres (или SQLite в dev)
                          │
              MIGRATEBASE_URL (зарубежный cold-backup)
```

Порядок роутеров бота в `run.py` **критичен**:

1. `build_student_routers()` — auth, schedule, homework, attendance, cabinet, materials  
2. `build_admin_router()` — весь `adm:*` под фильтром `IsAdmin`  
3. `build_menu_router()` — `home`, `grades`, fallback-меню  

Telegram polling **не стартует**, если `BOT_TOKEN` пустой / без `:` / содержит `DEV_PLACEHOLDER` — тогда Web App / API (+ MAX, если задан `MAX_BOT_TOKEN`).  
На Bothost «Max»-бот часто кладёт токен MAX в `MAX_BOT_TOKEN` / `MAX_TOKEN` (и иногда в `BOT_TOKEN` **без** `:` — это не токен Telegram, polling TG не включается).

---

## 4. База данных

### 4.1 Подключение (`app/core/config.py` + `database.py`)

Приоритет URL:

1. `SQL_HOST` + `SQL_USER` + `SQL_DB_NAME` (+ `SQL_PASSWORD`) → `postgresql+asyncpg://…`
2. `DATABASE_URL` / `DB_URL` (нормализация `postgres://` → `postgresql+asyncpg://`)
3. `USE_SQLITE=1` → `sqlite+aiosqlite:///…/diary.db`
4. Иначе — **dev-фолбэк SQLite** с предупреждением в лог

`DATA_DIR`: `/app/data` если существует, иначе `.` → файл `diary.db`.

### 4.2 Миграции

При старте по-прежнему:

- `Base.metadata.create_all`
- мягкий `_COLUMN_MIGRATIONS` через `inspect` + `ALTER TABLE … ADD COLUMN` (только отсутствующие колонки)
- one-shot rename «Высшая математика» → «Математика»

**Alembic** добавлен как сосуществующий канон (`alembic/`, `alembic upgrade head`): первые ревизии — additive (колонки шифрования + индексы). Старт приложения **не** требует Alembic; `_COLUMN_MIGRATIONS` пока дублирует те же nullable-колонки. Пока оба пути живы — новые колонки пиши в **модель + `_COLUMN_MIGRATIONS` + Alembic-ревизию**. Подробности: `docs/encryption.md`.

### 4.3 Таблицы (`app/models/models.py`)

| Модель | Таблица | Назначение |
|--------|---------|------------|
| `User` | `users` | Студенты/старосты/админы; `tg_id`, `code` (+ `login_code_hash`), `full_name`/`fio_norm` (+ `fio_enc`/`fio_hash`), `group_name`, роли, VIP, mute/block, настройки |
| `Subject` | `subjects` | Дисциплины (`group_name`: all / группа) |
| `Lesson` | `lessons` | Занятия журнала (даты, тип пары) |
| `Grade` | `grades` | Оценки студента по lesson |
| `Homework` | `homework` | ДЗ + VIP `solution_text`, файлы JSON file_id, archive |
| `HomeworkDone` | `homework_done` | Отметка «выполнено» |
| `HomeworkViewed` | `homework_viewed` | Просмотр ДЗ (✳️ непрочитанное) |
| `Attendance` | `attendance` | Опрос: full / partial / none / sick |
| `ScheduleItem` | `schedules` | Сетка расписания (неделя + день **или** `date_iso`) |
| `Announcement` | `announcements` | Объявления |
| `SubjectMaterial` | `subject_materials` | Методички / VIP-материалы |
| `SubjectRequirement` | `subject_requirements` | Критерии «автомата» |
| `GradeAuditLog` | `grade_audit_logs` | История правок оценок |
| `DayNotice` | `day_notices` | Метка дня в расписании |
| `SystemSetting` | `system_settings` | maintenance, attestation, hide_*, manual_week… |
| `NotificationLog` | `notification_logs` | Дедуп пушей: UniqueConstraint `(day, kind, key)` |
| `Ticket` / `TicketReply` | `tickets` / `ticket_replies` | Обращения студентов и ответы старост/админов. `Ticket.number` — сквозной номер (max+1, уникальный индекс `ix_tickets_number`, старые тикеты: `number = id`) |
| `Stream` | `streams` | Поток: `name`, `shared_tag` (`all` — поток по умолчанию, остальные `all:<id>`) |
| `Group` | `groups` | Группа: `name` глобально уникален (≤20 симв., без `:`; пишется в `group_name` везде), `stream_id` |
| `UserIdentity` | `user_identities` | Привязка внешнего аккаунта к `User` (`provider='vk'` \| `'max'`). UniqueConstraints `(provider, external_id)` и `(user_id, provider)`. Telegram привязан колонкой `users.tg_id` |
| `AuthSession` | `auth_sessions` | Сессии сайта: хранится только sha256 токена, платформа/устройство, `expires_at`, `revoked` |
| `LinkCode` | `link_codes` | Одноразовый 8-значный код из бота (`/web`, `/max`), живёт 5 минут, хранится хэш |
| `JoinRequest` | `join_requests` | Заявка на вступление в группу по ссылке-приглашению (статус pending/approved/rejected; ФИО, выбранный/введённый студент) |
| `UsageEvent` | `usage_events` | Статистика создателей: платформа (telegram/max/web), точка входа (bot/miniapp/site), `is_session`, устройство/ОС/браузер, снимок группы/потока/роли. Без IP и текстов сообщений. Чистится в 04:30 по `USAGE_RETENTION_DAYS` |

### 4.4 Потоки, группы и изоляция

Модель: **поток** (`Stream`) содержит **группы** (`Group`). Админ создаёт их в UI («Потоки и группы») или через `/api/admin/streams|groups` (`api/groups.py`). `GROUPS` в `config.py` — только сид потока по умолчанию («1 курс ВВФ», группы Р 26-1 / Р 26-2); актуальный список — `app/core/groups.py` (in-memory `registry`, перезагружается `load_registry` после изменений).

Значение `group_name` в данных — это **либо имя группы, либо общий тег потока** (`shared_tag`): контент «для всего потока» (предметы, ДЗ, новости, материалы, расписание, метки дня). У потока по умолчанию тег — историческое `"all"`, у остальных `all:<id>`.

Правила (нарушение = утечка/коллизия данных между потоками):

- **Никогда не пиши `or_(col == g, col == "all")`.** Только `col.in_(scope_names(g))` (`app/core/groups.py`): группа + тег **её** потока.
- В API: `resolve_scope(user, requested, write=...)` (400 — неизвестная группа, 403 — чужая) и `require_subject_in_scope(db, subject_id, scope)` (предмет должен относиться к той же группе/потоку). Для id-запросов в боте — `can_access_scope(user, row.group_name)`.
- Литерал `"all"` во входных данных — алиас: у не-админа превращается в тег **его** потока, у админа остаётся `"all"` (поток по умолчанию). Фронт шлёт для «весь поток» `sharedTagFor(activeGroup)`.
- Админ (`role=admin` или `tg_id ∈ ADMIN_IDS`, `is_global_admin`) — все потоки. Староста/студент — своя группа + тег своего потока. Преподаватель (`teacher`) — `group_name` = тег потока: чтение групп своего потока.
- Настройки уровня группы (`hide_schedule`, `hide_news`, `attestation_mode`) — `key@group` в `system_settings` (`app/core/group_settings.py`); поток по умолчанию наследует старое глобальное значение. `maintenance` и `manual_week` по-прежнему глобальные.
- Коды входа глобально уникальны (`new_unique_code`); ФИО уникально только внутри группы (тёзки в разных группах различаются кодом при онбординге).
- Расписание дня: `get_day_lessons` берёт `scope_names(group)`; точечный `date_iso` перекрывает шаблон недели.
- Планировщик (`jobs.py`, `scheduler.py`) обходит `all_group_names()`; пуш нового ДЗ — только группа/поток ДЗ + главные админы.

Тесты: `test_features.py` (флаги, срок ДЗ/архив, импорт расписания, опрос, стипендия, вступление), `test_isolation.py` (два потока, права, тикеты, per-group настройки), `test_ocr.py`, `test_security.py`.

---

## 5. Роли и доступ

| Роль | Как задаётся | Права |
|------|--------------|--------|
| `admin` | `ADMIN_IDS` env + seed / middleware auto-create | Всё: все потоки и группы, админ-API, `adm:*`, VIP, создание потоков/групп |
| `starosta` | `role` в БД | Своя группа: сводки посещаемости, часть админ-UI |
| `vip` / `is_vip` | флаг + роль | ГДЗ (`solution_text`), VIP-материалы |
| `student` | по умолчанию | Своя группа: расписание, ДЗ, опрос, кабинет |
| `teacher` | создаёт только admin; `group_name` = тег потока | Только чтение: журнал, посещаемость, расписание групп своего потока; без правок оценок |

Блокировка: `User.is_blocked` → API 403 (кроме админов).  
Онбординг: ФИО → 6-значный `code` → привязка `tg_id`. Пустой код = вход закрыт. Уже привязанный `tg_id` другого аккаунта блокирует повторную привязку.

Auth API (`security.py`): **в проде личность берётся только из подписанного `X-Tg-Init-Data`** (HMAC WebApp + свежесть `auth_date`, `INITDATA_MAX_AGE`, по умолчанию 24 ч). Query `tg_id` / `admin_tg_id` **игнорируются** (401 без подписи; невалидная подпись → 401, без отката на `tg_id`). Неподписанный `tg_id` принимается только в dev: когда `BOT_TOKEN` не задан/плейсхолдер либо явно `ALLOW_UNSIGNED_TG_ID=1` (в логе предупреждение). Фолбэк на `ADMIN_IDS[0]` — только при `DEV_ADMIN_FALLBACK=1` вместе с dev-режимом. Следствие: сайт в обычном браузере без Telegram в проде не авторизуется — открывать через кнопку бота.

### 5.1 Мульти-платформа (Telegram / MAX / сайт) и синхронизация

**Принцип: один человек = одна строка `users`; платформа — лишь способ входа.** Оценки, ДЗ, настройки, группа и роль живут в одном месте. Новые платформы — через `user_identities`, не копированием строк `users`.

**Но:** боевой Telegram и тестовый MAX сейчас — **два процесса / две локальные БД**. «Одна БД на всех» внутри одного контейнера есть; между контейнерами данные едут только через **MIGRATEBASE** (полный `pg_dump`/`pg_restore`), не через live-запросы к зарубежке. См. 5.12.

Порядок аутентификации в `get_authenticated_user` / `get_real_user` строгий, **без отката на более слабый способ**:

1. `Authorization: Bearer <токен сессии>` → сайт (`auth_sessions`); неверный токен → 401.
3. `X-Max-Init-Data` → подпись как у Telegram WebApp (HMAC с ключом `WebAppData` и `MAX_BOT_TOKEN`) → `user_identities` provider=`max`; не привязан → 401 `ERR_AUTH_MAX_NOT_LINKED`.
4. `X-Tg-Init-Data` → Telegram (как раньше, в т.ч. автосоздание админа из `ADMIN_IDS`).

`request.state.platform` = `web` | `max` | `telegram`. Клиент (`new-site/src/api/client.ts`) шлёт ровно один способ за запрос (`window.WebApp` у MAX, если нет `Telegram.WebApp`).

Как входят:
- **Telegram** — онбординг в боте: ФИО → код; привязка `tg_id`.
- **Сайт** (выключен по умолчанию, `WEB_LOGIN_ENABLED=1`): ФИО + личный код (`POST /api/auth/web/login`) либо одноразовый код из бота `/web` (`POST /api/auth/web/exchange`).
- **MAX**: в Telegram `/max` → 8-значный код на 5 мин → вставить в чат MAX-бота; либо сразу «ФИО личный_код». Пишется `user_identities(provider=max)`. Mini App: `POST /api/auth/max/link`. Один MAX-аккаунт ↔ один студент.
- Перебор кодов: лимит **неудачных** попыток (8 / 10 мин) по IP и отдельно по ФИО/`max:<id>`; ошибки одинаковые. Лимитер в памяти процесса.
- Блокировка (`is_blocked`) на всех платформах; при удалении студента identities/сессии/коды чистятся явно.

Уведомления: `app/services/notify.py` — `TelegramChannel`, `MaxChannel` (через `max_api`). **`jobs.py` / `scheduler.py` пока шлют напрямую через aiogram** — пуши на MAX-привязанных не уходят, пока отправку не переведут на `notify_user`. Меню Telegram в MAX не копировалось: бот отвечает на `/start`/привязку и кнопку «Открыть дневник».

### 5.2 Создатели и статистика

`OWNER_IDS` (env, по умолчанию = `ADMIN_IDS`) — «создатели»: видят всё, включая `/api/owner/*` и вкладку «Статистика создателей» в админке. Админ потока без `OWNER_IDS` статистику не видит (403). Эндпоинты используют `require_owner()` (поверх `get_authenticated_user`, техработы не блокируют).

Что считается: «вход» = `UsageEvent.is_session` (открытие Mini App/сайта, логин либо первое действие в боте после 30 минут тишины). Запись событий: `/api/track-visit` (+ `tg_platform` из Telegram.WebApp), логины `/api/auth/*`, `AuthMiddleware` бота (`record_bot_event`). Ошибки записи глотаются — статистика не должна ломать бота/API. Устройство — из User-Agent (`parse_user_agent`) и подсказки Telegram.

### 5.3 Техработы

Техработы (`app/core/maintenance.py`) проверяются на сервере в `get_current_user`: студенты/VIP получают **503 `ERR_MAINTENANCE_ACTIVE`**; `admin`/`starosta`/`teacher` в обходе. Всегда доступны `/api/me`, `/api/track-visit`, `/api/groups` (фронту нужен `/api/me`, чтобы показать экран техработ). `fullSite` закрывает всё остальное, иначе — только модули из `maint_targets` по префиксу пути (`MAINT_PATH_MODULES`). Новый эндпоинт обязан использовать `get_current_user`/`require_roles`/`require_owner` (а не `get_authenticated_user`), иначе техработы его не закроют.

### 5.4 Функции потоков/групп (feature flags) и VIP

`app/core/features.py`: флаги `vip`, `scholarship`, `attendance`, `tickets` в `system_settings` под ключом `feat_<name>@<scope>`. Разрешение: группа → тег потока → дефолт. **VIP по умолчанию включён только в потоке по умолчанию** (новые потоки/группы — выключен), остальное — включено. Менять флаги может только глобальный админ (`GET/PUT /api/admin/features`, UI «Потоки и группы» → `FeaturesPanel`). `/api/me` отдаёт `features` и **эффективный** `is_vip` (с учётом флага группы). ГДЗ (`solution_text`) и VIP-материалы отдаются только если флаг `vip` включён для группы **и** у пользователя VIP/админ — проверка в `api/homework.py`, `api/materials.py`, `api/student.py`, `bot/handlers/homework.py`, `materials.py`. `tickets=off` закрывает `/api/tickets`.

### 5.5 Вступление в группу (вместо раздачи личных кодов)

`app/services/join.py`, `api/join.py`, `bot/handlers/auth.py`: у каждой группы есть `Group.invite_token` и `Group.join_mode` (`off` | `approve` (по умолчанию) | `auto`). Староста/админ командой бота `/invite` или в админке (`JoinPanel`) получает ссылку `t.me/<BOT_USERNAME>?start=join_<token>`; студент открывает её, выбирает себя из списка свободных ФИО группы (или вводит ФИО) и привязывается. Введённое вручную ФИО **всегда** требует одобрения (`JoinRequest`, `POST /api/join/requests/{id}/approve|reject`); `auto` позволяет занять свободное имя любому, у кого есть ссылка — это осознанный риск, включать только в закрытых чатах. Токен можно перевыпустить (старая ссылка умирает). Личные коды (`User.code`) остаются запасным путём: вход на сайте, старый онбординг ФИО → код. Нужен env `BOT_USERNAME` (иначе ссылку не собрать).

### 5.6 ДЗ: срок по паре и архив; ближайшие пары

`Homework.due_date` (ISO) + `due_pair` (1..7): выбирается из списка ближайших пар **этой дисциплины** (`GET /api/schedule/upcoming?subject_id=&group=`; `schedule_utils.upcoming_lessons`, сравнение дисциплин через `same_subject`/`norm_subject`). `services/homework_utils.py`: ДЗ уходит в архив автоматически, когда конец указанной пары прошёл (MSK); старые свободные тексты срока не архивируются автоматически. Для ДЗ «на весь поток» список пар берётся по расписанию активной группы. Во фронте поиск будущих пар — `UpcomingLessonsModal`, блоки ДЗ по дисциплинам — `HomeworkView`.

### 5.7 Опрос посещаемости (4 статуса)

`Attendance.status`: `full` | `late` (`late_pairs` — с каких/на какие пары) | `partial` (`missing_pairs`) | `none` | `sick`; необязательная `reason` (≤120 симв.; быстрый вариант «Заболел» при `none` превращается в `sick`). Логика — `services/attendance_utils.py`, API — `api/attendance.py`, бот — `handlers/attendance.py` (FSM `AttSG.reason` для причины текстом), UI — `AttendanceView`. Сводка старосте учитывает все статусы (`jobs.py`).

### 5.8 Уровни стипендии

`services/scholarship.py`, `api/scholarship.py` (`GET /api/scholarship`, `/group`), строка в боте `/grades`, карточка `ScholarshipCard`, сводка для старосты `ScholarshipSummary`. Считаются только оценки 2–5 (зачёты/«Н» игнорируются): есть 2/3 или нет оценок → **0**; только 4 → **1**; смесь 4 и 5 → **2**; только 5 → **3**. Флаг `scholarship` отключает функцию для группы.

### 5.9 Импорт расписания из фото/JSON

`services/schedule_import.py`, `api/schedule.py` (`/import/status|scan|parse|commit`), бот: `handlers/admin/schedule.py` (FSM `SchImpSG`, только админы), UI: `ScheduleImportModal`. Фото → Gemini (`call_gemini` с `responseSchema`, нужен `GEMINI_API_KEY`) → JSON → предпросмотр с `unknown_subjects` → `commit`. Импорт пишет **только в конкретную группу** (общий тег потока → 400), с проверкой доступа к группе; предметы сопоставляются внутри группы/её потока.

### 5.10 Тема оформления (светлая/тёмная)

Тёмная по умолчанию. Цвета — CSS-переменные `--c-*` в `new-site/src/index.css` (`:root` — тёмные, `html.light` — светлые) и семантические утилиты Tailwind (`text-ink`, `text-ink-2…7`, `bg-surface/canvas/inset/raised/inverse`, `text-on-inverse`, `bg-ov/[0.06]` для прозрачных наложений, `text-danger/warn/ok`). **Не пиши hex в классах** (`bg-[#…]`) — сломается светлая тема. Исключения (всегда тёмные): `BsodOverlay`, рамка телефона и синий экран в `TestScreensSec`, бейдж в `BottomNavBar`. Класс на `<html>` ставится inline-скриптом в `index.html` до отрисовки; выбор хранится в `localStorage.journal_theme`, дублируется в `users.theme` (`POST /api/settings`), на новом устройстве берётся из профиля. Код: `utils/theme.ts`, `utils/useTheme.ts`, `components/common/ThemeToggle.tsx` (кнопка в шапках + выбор в `SettingsModal`).

### 5.11 Бета-режим (`BETA_TEST=on`) — только для тестового бота

`app/core/beta.py` (флаг, список тестировщиков, сдвиг часов в памяти), `app/services/beta.py` (логика), `app/api/beta.py` (`/api/beta/state|clock|action|seed|purge`), бот `handlers/beta.py` (`/beta`, callback-префикс `beta`, кнопка «🧪 Beta-панель» в `main_menu_kb`), UI `new-site/src/components/beta/BetaOverlay.tsx` (перетаскиваемый значок + вкладки Состояние/Часы/Действия/Данные/Лог; лог запросов — `utils/betaLog.ts`, пишется из `apiFetch`). Тестировщик = `admin`/`ADMIN_IDS`/`OWNER_IDS`/`BETA_TESTERS`; `/api/me` отдаёт `beta: {enabled, tester, as_user?}`. «Войти как» (бот и вкладка в Mini App) подменяет пользователя в API/боте через in-memory map; бета-API всегда смотрит на **настоящего** тестировщика (`get_real_user`). Не тестировщикам и при выключенном флаге API отвечает **404**.

Инварианты:
- **Сдвиг часов** (`system_settings.beta_clock_offset`, секунды) входит в `schedule_utils.now()`, а значит влияет на ВЕСЬ процесс: `tick`, опрос, «сегодня», автоархив ДЗ. Поэтому «сейчас» везде берём из `su.now()` (в `api/attendance.py`, `api/schedule.py` — тоже), а не из `datetime.now(MSK)`. В проде флаг выключен — `clock_offset()` тогда всегда ноль.
- Демо-данные помечены `[BETA]` (заголовки ДЗ/новостей, тема пары журнала, предмет точечного расписания `date_iso`, метка дня, `Grade.comment`) и удаляются только по маркеру (`purge_demo`), реальные данные не затрагиваются. Демо создаётся в ОДНОЙ группе (`resolve_scope(write=True)`).
- Тексты уведомлений вынесены в `jobs.py` (`pair_reminder_text`, `hw_tomorrow_text`, `tomorrow_schedule_text`) — их же использует бета-панель; менять текст нужно там.
- Дедуп `notif_once` мешает повторным тестам — есть действие «Сбросить дедуп».
- Тест: `python3 test_beta.py`.

### 5.12 Мессенджер MAX (тестовое зеркало) и MIGRATEBASE

Цель сейчас: проверить вход/дневник в MAX **без** общей live-БД с Telegram и без тяжёлой двусторонней синхронизации.

**Два инстанса одного репо:**

| | Telegram (боевой) | MAX (Bothost, тест) |
|--|-------------------|---------------------|
| `BOT_TOKEN` | токен Telegram (`id:secret`) | пустой / без `:` (polling TG выкл.) |
| `MAX_BOT_TOKEN` | обычно пусто | токен из кабинета MAX (`MAX_TOKEN` — запасное имя) |
| `WEBAPP_URL` | HTTPS дневника | HTTPS домена Bothost (мини-приложение + вебхук) |
| `MIGRATEBASE_URL` | да → **пуш** дампа | тот же URL |
| `MIGRATEBASE_PULL` | **не ставить** | `1` → зарубеж **→** локально при старте и каждые `MIGRATEBASE_PULL_HOURS` (по умолчанию 3) |
| Локальная БД | embedded / своя | своя; пуш на MIGRATEBASE с флагом PULL **запрещён** |

Поток данных: Telegram локалка → (6ч / 21:00 / ручной «Локально → MIGRATEBASE») → зарубеж → (старт MAX / крон / ручной рестарт) → локалка MAX. В логе MAX после пулла: `👥 После пулла: users=…, с кодом входа=…`. Если кодов 0 — сначала пуш с Telegram.

**Доставка событий MAX** (`run.py` + `app/services/max_api.py` + `app/api/max_bot.py`):
- если `WEBAPP_URL` начинается с `https://` и задан `MAX_WEBHOOK_SECRET` — `POST /subscriptions` на `{WEBAPP_URL}/api/max/webhook`, заголовок `X-Max-Bot-Api-Secret`;
- иначе (или вебхук не принят) — снять подписки и **long polling** `GET /updates` (вебхук и polling вместе нельзя);
- `platform-api2.max.ru` подписан НУЦ Минцифры: в репо `certs/russian_trusted_root_ca.pem`, клиент MAX добавляет его в SSL-контекст (отпечаток зафиксирован в коде). Без этого — `CERTIFICATE_VERIFY_FAILED`. Dockerfile кладёт тот же корень в системное хранилище.

**Что уже работает:** `/start` и `bot_started` в MAX, привязка кодом/`ФИО код`, кнопка open_app, Mini App заголовок `X-Max-Init-Data`, тест `test_max.py`.

**Открытые хвосты (что решать дальше):**
1. Коды на MAX появляются только после свежего пуша Telegram → MIGRATEBASE и пулла зеркала (задержка часы; для теста — ручной push + рестарт MAX).
2. Привязки `provider=max` живут в локалке MAX и **стираются** следующим пуллом; обратной заливки на Telegram нет.
3. Планировщик/пуши всё ещё Telegram-only (`aiogram`), не `notify_user`.
4. Меню/FSM бота в MAX нет — только привязка + мини-приложение.
5. Bothost не подхватывает Git сам: нужно «Обновить из Git» / пересборка Dockerfile.
6. Серьёзная общая БД или двусторонний sync — отдельное решение; текущая схема для теста сознательно односторонняя.

---

## 6. Сценарии бота (активные)

### Студент

| Сценарий | Вход | Модуль |
|----------|------|--------|
| Онбординг | `/start` → ФИО → код | `handlers/auth.py` |
| Главное меню | `home`, после логина | `handlers/menu.py` + `keyboards.main_menu_kb` |
| Mini App | кнопка WebApp → `WEBAPP_URL/?tg_id=` | static фронт |
| Расписание | `sch`, `sch:d:{iso}`, `sch:cal` | `handlers/schedule.py` |
| Домашка | `hw`, `hw:{sid}`, `hw:v:`, `hw:done:`, `hw:dl` | `handlers/homework.py` |
| Оценки | `grades` / `/grades` | `menu.py` |
| Отметиться | `att:ask`, `att:full|partial|sick|none:…` | `handlers/attendance.py` |
| Материалы | `tb`, `tb:v:`, `tb:send:` | `handlers/materials.py` |
| Кабинет уведомлений | `cab:*` (пары / завтра / ДЗ / quiet / mode) | `handlers/cabinet.py` |
| Код привязки MAX | `/max` (если `MAX_BOT_TOKEN`) | `handlers/cabinet.py` + `link_codes` |

### Админ / староста (бот)

| Сценарий | Callback | Модуль |
|----------|----------|--------|
| Панель | `adm` | `admin/panel.py` |
| ДЗ мастер | `adm:hw`, `hwd:*`, FSM `HwNewSG` | `admin/homework.py` |
| Расписание (просмотр + WebApp) | `adm:sch` | `admin/schedule.py` |
| Студенты / коды | `adm:stu`, `adm:codes` | `admin/students.py`, panel |
| Рассылка | `adm:bc`, FSM `BcSG` | `admin/broadcast.py` |
| Ручной опрос посещаемости | `adm:ask` | `admin/broadcast.py` |
| Метка дня | `adm:notice`, FSM `NoticeSG` | `admin/panel.py` |
| Дисциплины | `adm:disc` | `admin/disciplines.py` |
| Материалы | `adm:tb` | `admin/textbooks.py` |
| Статистика / статус / бэкап | `adm:st`, `adm:status`, `adm:backup` | statistics / panel |
| Excel-журнал | `adm:excel` → `excel_import.run_excel_import` | panel + excel_import |

Схема callback целиком задокументирована в шапке `app/bot/keyboards.py` — **не менять префиксы** без одновременного обновления всех хендлеров и фронта.

### Фоновые сценарии (`services/jobs.py` + `scheduler.py`)

Минутный `tick` **по каждой группе** из `all_group_names()` (реестр потоков/групп):

1. Опрос посещаемости за `ATTENDANCE_ASK_MINUTES` до 1-й пары  
2. Напоминания `ATTENDANCE_REMIND_MINUTES`  
3. Сводка старосте/админам за `ATTENDANCE_SUMMARY_MINUTES`  
4. Напоминание «следующая пара» (`notify_next_pair` / quiet_mode)  
5. «ДЗ на завтра» и «расписание на завтра» по персональному времени  

Дедуп: `notif_once` → `notification_logs` UniqueConstraint.  
Также: дайджест оценок каждые 3 часа; `daily_auto_backup` в 21:00 (pg_dump / SQLite-файл в Telegram админу).

---

## 7. HTTP API (кратко)

| Prefix | Файл | Назначение |
|--------|------|------------|
| `/api/me`, `/api/settings`, `/api/overview`, … | `api/student.py` | Профиль студента, настройки, сводка |
| `/api/lessons`, `/api/journal/…`, `/api/grades/…` | `api/journal.py` | Журнал и оценки |
| `/api/admin/…` | `api/admin.py` | Админ-панель бэка |
| `/api/schedule` | `api/schedule.py` | Сетка расписания по неделям |
| `/api/homework` | `api/homework.py` | ДЗ CRUD + done |
| `/api/materials` | `api/materials.py` | Материалы / upload / send |
| `/api/announcements` | `api/announcements.py` | Новости |
| `/api/attendance` | `api/attendance.py` | today / submit / summary |
| `/api/schedule/upcoming`, `/api/schedule/import/*` | `api/schedule.py` | Ближайшие пары дисциплины; импорт расписания фото/JSON в группу |
| `/api/scholarship` | `api/scholarship.py` | Уровень стипендии (свой / по группе) |
| `/api/join/*` | `api/join.py` | Ссылка-приглашение, режим вступления, заявки |
| `/api/admin/features` | `api/groups.py` | Флаги функций потока/группы (только глобальный админ) |
| `/api/ocr` | `api/ocr_diff.py` | `GET /status`, `POST /scan` (Pillow-предобработка → Gemini со `responseSchema` → нормализация дат/оценок → сопоставление студентов → `uncertain`/`warnings`), `POST /commit` (всё-или-ничего, перепроверка группы/предмета). Env: `GEMINI_API_KEY` (без него 503, не выдуманные оценки), `GEMINI_MODEL` (список через запятую, фолбэк по моделям), `OCR_ALLOW_MOCK=1` только для демо |
| `/api/admin/streams`, `/api/admin/groups`, `/api/admin/subjects` | `api/groups.py` | Потоки, группы (копия дисциплин из образца), массовое добавление студентов с кодами, дисциплины |
| `/api/tickets` | `api/tickets.py` | Обращения студентов (категории grades/schedule/technical/other), ответы, статусы; каждому при создании выдаётся сквозной `number` |
| `/api/auth/*` | `api/auth.py` | Конфиг входа, вход на сайте (`web/login`, `web/exchange`), `logout`, `link-code`, привязка MAX (`max/link`), `identities`, отзыв сессий |
| `/api/max/webhook` | `api/max_bot.py` | Входящие update MAX (`message_created`, `bot_started`, `message_callback`); секрет в `X-Max-Bot-Api-Secret` |
| `/api/owner/stats/*` | `api/owner.py` | Только создатели: `overview` (платформы, DAU/WAU/MAU, точки входа, устройства, по дням/часам), `groups` (активность потоков и групп), `logins` (лента входов), `users` (по людям, неактивные) |
| `/`, `/admin`, `/assets`, `/legacy`, `/legacy/admin`, `/health`, `/static` | `run.py` | SPA из `new-site/dist`, старый UI, healthcheck |

`/schedule-admin` → redirect на `/admin?tab=schedule`.

---

## 8. Команды запуска

### Локально (dev)

```bash
cd /path/to/superduper-telegram-bot-3
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Минимальный .env (создать вручную; в git не коммитить)
# BOT_TOKEN=123456:ABC...
# ADMIN_IDS=8411029132,другие_id
# WEBAPP_URL=https://your-public-host
# PORT=3000
# USE_SQLITE=1                    # явный SQLite
# # или DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db
# FIRST_WEEK_START=2026-09-02

python3 run.py
# или: npm start / npm run dev
```

Открыть: `http://localhost:3000/` (дневник), `/admin` (панель), `/health`.

### Миграция SQLite → Postgres

```bash
DATABASE_URL="postgresql+asyncpg://user:pass@host:5432/dbname" \
  python3 scripts/migrate_sqlite_to_postgres.py
# опционально: SQLITE_PATH=diary.db
```

### Прод-инварианты ENV

- `BOT_TOKEN` — валидный токен (иначе только API).  
- `DATABASE_URL` или `SQL_*` — PostgreSQL.  
- `WEBAPP_URL` — публичный HTTPS URL, совпадающий с доменом Mini App.  
- `ADMIN_IDS` — список Telegram ID супер-админов через запятую.  
- `FIRST_WEEK_START` — якорь учебной недели (влияет на `study_week` / шаблон расписания).
- `BOT_USERNAME` — имя бота без `@` (ссылки-приглашения `/invite`; если не задан, определяется через `get_me`, когда возможно).
- `MIGRATEBASE_URL` — зарубежный Postgres только для dump/restore (не копировать в `DATABASE_URL`). Telegram пушит; зеркало MAX: тот же URL + `MIGRATEBASE_PULL=1` (+ опционально `MIGRATEBASE_PULL_HOURS`).
- MAX: `MAX_BOT_TOKEN` (или `MAX_TOKEN`), `MAX_WEBHOOK_SECRET`, `WEBAPP_URL=https://…` для вебхука/мини-приложения; TLS-корень в `certs/` (см. 5.12). Токен MAX **не** класть в `BOT_TOKEN` как замену Telegram.
- `BETA_TEST=on` (+ `BETA_TESTERS`) — бета-панель, **только тестовый бот** (см. 5.11). Полный список переменных с примерами — `.env.example`.
- Не включать в проде: `ALLOW_UNSIGNED_TG_ID`, `DEV_ADMIN_FALLBACK` (открывают API для подмены личности). На боевом Telegram **не** ставить `MIGRATEBASE_PULL`. На **объединённом** прод-инстансе (TG+MAX, одна БД) `MIGRATEBASE_PULL` тоже запрещён; не поднимать два процесса с одним `BOT_TOKEN`/`MAX_BOT_TOKEN` до cutover. `BETA_TEST` в бою — off. За reverse-proxy: uvicorn `--proxy-headers` (см. `run.py`). Проверка безопасности: `python3 test_security.py`; MAX: `python3 test_max.py`; TLS Минцифры: `python3 scripts/check_max_tls.py [--probe]`.
- Колоночное шифрование (после стабилизации NL): `DATA_ENCRYPTION_KEY` + `PEPPER_KEY`, библиотека `app/core/crypto.py`, схема — Alembic `0001_encryption` / `_COLUMN_MIGRATIONS`. Не шифровать `group_name`/даты/оценки. Cutover MAX-привязок: `scripts/merge_max_identities.py` (dry-run по умолчанию).

---

## 9. Критически важные места (не ломать)

### Безопасность и доступ

1. **`app/core/security.py`** — `verify_telegram_auth`, `resolve_tg_id`, `get_authenticated_user` (без техработ), `get_current_user` (+техработы), `require_roles`, `verify_group_access`. Любой новый API-эндпоинт должен уважать RBAC и группу.  
2. **`AuthMiddleware` + `IsAdmin`** — инжект `user` / `is_admin` / `is_staff`; автосоздание админа из `ADMIN_IDS`. Не обходить фильтр админ-роутера.  
3. **Привязка `tg_id` + код входа** (`auth.py`) — пустой код не пускает; нельзя перепривязать чужой аккаунт без сброса.  
4. **VIP-контент** — `Homework.solution_text`, `SubjectMaterial.is_vip_only`: не отдавать без `is_vip` / admin.

### Данные и группы

5. **Реестр потоков/групп** (`app/core/groups.py`) — не хардкодь `"Р 26-1"`/`"Р 26-2"` и `GROUPS`; имена групп — глобально уникальные строки.  
6. **Фильтры по группе** — только через `scope_names` / `resolve_scope` / `can_access_scope` (см. 4.4) во всех выборках расписания, ДЗ, посещаемости, Excel-импорта (`excel_import` матчит студентов **только внутри группы** и проверяет, что предмет относится к этой группе).  
7. **`get_day_lessons`** (`schedule_utils.py`) — единый источник «какие пары сегодня»; приоритет `date_iso` над шаблоном недели. Тик, бот, API и опрос должны опираться на него (или явно документировать исключение).  
8. **`FIRST_WEEK_START` + `manual_week` в SystemSetting** — ломает нумерацию недель и шаблонное расписание при неверной дате.

### Планировщик и дедуп

9. **`notif_once` / `NotificationLog`** — UniqueConstraint `(day, kind, key)`. Менять семантику `kind`/`key` = спам или тишина уведомлений.  
10. **`tick` каждую минуту** — исключения глотаются намеренно; не бросать необработанные ошибки наружу так, чтобы убить scheduler. Учитывать `is_muted`, `is_blocked`, `notification_mode == "off"`, quiet_mode.  
11. **FSM = `MemoryStorage`** — состояния онбординга / мастера ДЗ живут в RAM процесса; рестарт = обрыв мастеров. Не предполагать Redis без явной миграции.

### Схема UI / callback / файлы

12. **Префиксы callback** в `keyboards.py` (`sch:`, `hw:`, `att:`, `cab:`, `tb:`, `adm:`, `hwd:`) — контракт бота.  
13. **Даты в attendance callback** часто без дефисов (`20261118`); парсер `_parse_day` в `attendance.py`.  
14. **Файлы ДЗ/материалов** — JSON со списком `{type, file_id, name}` + `tg_files.send_files`; `file_id` привязан к боту.  
15. **Бэкап / MIGRATEBASE** — `pg_dump -Fc`; restore в проде опасен (`restore_db_from_bytes` / `restore_from_migratebase`). Инстанс с `MIGRATEBASE_PULL=1` не должен пушить на зарубеж (затрёт дамп Telegram).

### БД и сидинг

16. **`_COLUMN_MIGRATIONS`** + **Alembic** — пока оба; runtime ALTER обязателен для старых БД без `alembic upgrade`. Шаги индексов после restore — через savepoint (`begin_nested`), иначе Postgres «transaction is aborted».  
17. **`seed_initial_data`** — идемпотентный сид списков студентов и дисциплин; не дублировать ФИО с другим `fio_norm`; Радостнов сидится как admin.  
18. **Каскады ORM** — удаление User/Subject/Lesson тянет связанные grades/attendance; осторожно с delete в admin API.  
18b. **Шифрование колонок** — только через `app/core/crypto.py` dual-read; не форсировать wipe plaintext без отдельной ревизии (`docs/encryption.md`).

### Дубли и ловушки легаси

19. **`app/bot/handlers/start.py` и `app/bot/handlers/admin.py` — LEGACY.** Не подключены в `run.py`. Старые callback (`btn_sch_today`, …). **Не «чинить прод», правя только их** — правь активные модули (`auth.py`, `menu.py`, `admin/`). Не подключай легаси параллельно: будет двойной `/start`.  
20. **Два фронта:** `static/` обслуживается FastAPI; `webapp/` лежит рядом, но **не mount**. Меняя UI Mini App, синхронизируй с тем, что реально открывает `WEBAPP_URL` (обычно static).  
21. **Дубль `PAIR_SLOTS`:** канон в `app/core/config.py` (и `schedule_utils`); в `app/api/schedule.py` есть **своя копия** словаря. Меняя сетку звонков — обновить оба места (или свести к одному импорту).  
22. **CORS `allow_origins=["*"]`** — осознанный текущий режим для Mini App; не ужесточать без проверки Telegram WebView.

### Прочее

23. **Время везде MSK** (`MSK` / `Europe/Moscow` в `schedule_utils.now()`). Не использовать UTC для сравнения «сейчас пара».  
24. **Оценки** — строковые значения (`"5"`, `"5/4"`, `"Н"`, `"Зач"`); парсер Excel (`parse_crazy_grade`) знает спецформаты.  
25. **`.env`, `*.db`, `service-account.json`** — в `.gitignore`; секреты не коммитить.  
26. **MAX TLS** — не отключать `verify`; корень Минцифры только в клиенте MAX (`max_api._ssl_context`). Не класть токен MAX в `BOT_TOKEN`.

---

## 10. Правила работы агента с этим репозиторием

- Не менять код без явной задачи; этот файл — карта, не лицензия на рефакторинг.  
- Перед правкой сценария бота: найти **активный** хендлер через `build_*_routers`, не легаси.  
- Перед правкой API: проверить `get_current_user` / `require_roles` / `verify_group_access`.  
- Перед правкой расписания/уведомлений: читать `schedule_utils.py` и `jobs.py`.  
- Новые колонки → модель **и** `_COLUMN_MIGRATIONS` (и Alembic-ревизия, если трогаете схему шифрования/индексы).  
- Сохранять изоляцию `Р 26-1` / `Р 26-2`.  
- Коммиты и push — только по просьбе пользователя.

---

## 11. Быстрый чеклист «куда смотреть»

| Задача | Куда идти |
|--------|-----------|
| ENV / группы / звонки | `app/core/config.py` |
| Потоки, группы, изоляция (`scope_names`, `resolve_scope`) | `app/core/groups.py`, `app/core/group_settings.py`, `app/api/groups.py` |
| OCR бумажного журнала | `app/api/ocr_diff.py`, `new-site/src/components/admin/OcrSec.tsx`, `test_ocr.py` |
| Схема БД | `app/models/models.py` + `database.py` |
| Онбординг | `app/bot/handlers/auth.py` |
| Меню и оценки в боте | `app/bot/handlers/menu.py` |
| Админка бота | `app/bot/handlers/admin/*` |
| Пуши по расписанию | `app/services/jobs.py` |
| Даты/пары/дедуп | `app/services/schedule_utils.py` |
| Auth API / RBAC | `app/core/security.py` |
| UI дневника и админки | `new-site/src` (после правок: `npm run build:site`) |
| Старый UI (legacy) | `static/index.html`, `static/admin.html` |
| Сид студентов | `app/core/seed_data.py` |
| Запуск всего | `run.py` |
| Входы с других платформ, сессии, MAX | `app/core/identity.py`, `app/api/auth.py`, `app/core/security.py` |
| Бот MAX (вебхук / polling / привязка) | `app/api/max_bot.py`, `app/services/max_api.py`, `test_max.py`, §5.12 |
| TLS Минцифры для MAX API | `certs/russian_trusted_root_ca.pem`, `max_api._ssl_context`, `Dockerfile` |
| MIGRATEBASE push (Telegram) / pull (зеркало) | `app/services/scheduler.py`, `run.py`, `admin/panel.py` (`adm:pull_mb` / `adm:push_mb`) |
| Статистика создателей | `app/api/owner.py`, `app/services/usage.py`, `new-site/src/components/admin/StatsSec.tsx`, `test_platforms.py` |
| Каналы уведомлений | `app/services/notify.py` (MAX есть; jobs ещё на aiogram) |
| Флаги функций / VIP по группам | `app/core/features.py`, `app/api/groups.py`, `FeaturesPanel.tsx` |
| Вступление по ссылке | `app/services/join.py`, `app/api/join.py`, `handlers/auth.py` |
| Стипендия | `app/services/scholarship.py` |
| Опрос посещаемости | `app/services/attendance_utils.py`, `AttendanceView.tsx` |
| Тема | `new-site/src/index.css`, `utils/theme.ts` |
| Бета-панель / сдвиг часов / демо-данные | `app/services/beta.py`, `app/api/beta.py`, `handlers/beta.py`, `BetaOverlay.tsx`, `test_beta.py` |
| Колоночное шифрование / Alembic | `app/core/crypto.py`, `docs/encryption.md`, `alembic/`, `test_crypto.py` |
| Merge MAX identities при cutover | `scripts/merge_max_identities.py` |
| TLS Минцифры (prep NL) | `scripts/check_max_tls.py`, `certs/russian_trusted_root_ca.pem` |
| Сборка и деплой | `Dockerfile` (этап Node собирает `new-site/dist`), `.dockerignore`, `.env.example`. Для выгрузки без Docker **`new-site/dist` лежит в git** — иначе на сервере снова старый `static/` |
