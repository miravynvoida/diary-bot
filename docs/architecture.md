# Архитектура: Инфобот / Электронный деканат ВВФ МТУСИ

Документ для людей: как устроен проект, где общая логика, где адаптеры платформ.  
Техническая карта для агентов по-прежнему в корневом `AGENTS.md`.

Версия продукта в коде: **V2.5 Multi-Group**. Один процесс: FastAPI + Telegram (aiogram) + MAX + планировщик + раздача Mini App.

---

## 1. Идея в одном абзаце

Студент = **одна строка** в таблице `users`. Оценки, ДЗ, расписание, настройки живут там.  
Telegram, MAX и сайт — только **способы войти и получить уведомление**.  
Дневник (UI) один: React-сборка `new-site/` → `new-site/dist`, её отдаёт FastAPI.  
Боты **не дублируют** журнал: они показывают краткое меню и открывают тот же Mini App.

Правило разработки: правим сервисы / API / `new-site` один раз → поведение меняется на всех платформах. В ботах трогаем только доставку (клавиатуры, тексты коротких ответов).

---

## 2. Стек и точка входа

| Слой | Технология |
|------|------------|
| Runtime | Python 3, один процесс (`run.py`) |
| HTTP / API / UI | FastAPI + Uvicorn |
| Telegram | aiogram 3.x, long polling |
| MAX | Bot API `platform-api2.max.ru` (webhook и/или long polling) |
| БД | SQLAlchemy 2 async → PostgreSQL (прод) / SQLite (dev) |
| Планировщик | APScheduler |
| Фронт | `new-site/` (React + Vite + Tailwind) |

`run.py` при старте:

1. поднимает lifespan: БД, сид, jobs;
2. регистрирует роутеры FastAPI (`/api/*`, webhook MAX, статика);
3. при валидном `BOT_TOKEN` — polling Telegram;
4. при `MAX_BOT_TOKEN` — webhook на `{WEBAPP_URL}/api/max/webhook` или long polling;
5. для MAX дополнительно резолвит `MAX_BOT_USERNAME` (ENV или `GET /me`) — нужен для кнопки `open_app`.

---

## 3. Слои кода (что за что отвечает)

```
┌─────────────────────────────────────────────────────────────┐
│  Клиенты                                                     │
│  Telegram │ MAX │ браузер / Mini App (new-site) │
└────────────┬──────────┬───────────────┬─────────────────────┘
             │          │               │
             ▼          ▼               ▼
┌────────────────┐ ┌────────────┐ ┌──────────────────────────┐
│ app/bot/*      │ │ app/api/   │ │ new-site + /api/*        │
│ aiogram        │ │ max_bot.py │ │ X-Tg-Init-Data /         │
│ handlers       │ │ webhook    │ │ X-Max-Init-Data / Bearer │
└───────┬────────┘ └─────┬──────┘ └────────────┬─────────────┘
        │                │                     │
        └────────────────┼─────────────────────┘
                         ▼
              ┌──────────────────────┐
              │ app/services/*       │  ← единая бизнес-логика
              │ schedule, jobs,      │
              │ notify, join,        │
              │ max_svc/menu, …      │
              └──────────┬───────────┘
                         ▼
              ┌──────────────────────┐
              │ app/core/* + models  │  config, security, DB
              └──────────────────────┘
```

| Папка | Роль |
|-------|------|
| `app/core/` | ENV, БД, группы/потоки, security, identity, crypto |
| `app/models/` | ORM-таблицы |
| `app/services/` | Расписание, опрос, ДЗ, notify, jobs, MAX-сервис |
| `app/api/` | HTTP: студент, журнал, auth, **max_bot**, admin… |
| `app/bot/` | Только Telegram (aiogram) |
| `new-site/` | Единственный боевой UI дневника |
| `static/` | Legacy UI (`/legacy`) |
| `certs/` | Корневой сертификат Минцифры для MAX TLS |

### 3.1. Один аккаунт — много платформ

- Telegram: колонка `users.tg_id`.
- MAX: таблица `user_identities` (`provider` + `external_id`).
- Сайт: `auth_sessions` (храним только sha256 токена).
- Склейка платформ: одноразовые `link_codes` (8 цифр, 5 минут) или ФИО + личный `users.code`.

Аутентификация Mini App / API (строго, без отката на слабый способ):

1. `Authorization: Bearer …` (сайт);
3. `X-Max-Init-Data` (подпись как у Telegram WebApp, ключ от `MAX_BOT_TOKEN`);
4. `X-Tg-Init-Data`.

Клиент (`new-site/src/api/client.ts` + `platformBridge.ts`) шлёт **ровно один** способ за запрос.

---

## 4. Потоки и группы

- Поток (`streams`) содержит группы (`groups`).
- В данных `group_name` — либо имя группы, либо тег потока (`all` / `all:<id>`).
- Выборки только через `scope_names` / `resolve_scope` / `can_access_scope` (`app/core/groups.py`).  
  Нельзя писать `or_(…, "all")` — утечка между потоками.

---

## 5. Telegram (кратко)

Порядок роутеров в `run.py` важен:

1. student (auth, schedule, homework, attendance, cabinet, materials);
2. admin (`adm:*`, фильтр `IsAdmin`);
3. menu (fallback: `home`, `grades`).

Онбординг: `/start` → ФИО → личный код → привязка `tg_id` (`app/bot/handlers/auth.py`).  
Команда `/max` в кабинете выдаёт одноразовый код для вставки в MAX (`cabinet.py` → `identity.create_link_code`).

Уведомления по расписанию пока в основном через aiogram; целевой путь — `notify_user` (`app/services/notify.py`) с каналами Telegram / MAX.

---

## 6. Mini App / сайт

- Сборка: `new-site/` → раздаётся с `/` и `/admin`.
- Внутри Telegram: `Telegram.WebApp.initData`.
- Внутри MAX: `window.WebApp.initData` → заголовок `X-Max-Init-Data`.
- Обычная https-ссылка в браузере **не** даёт initData → экран «нужен вход» (код `/web`, `/max`, `/tg` или ФИО+личный код, если включено).

Именно поэтому кнопка «Открыть дневник» в MAX должна быть типа **`open_app`**, а не обычный `link`: иначе пользователь попадает в дневник «гостем».

---

# 7. Глава MAX

## 7.1. Зачем отдельный адаптер

MAX — другой мессенджер и другой Bot API (`platform-api2.max.ru`):

- свои типы кнопок (`callback`, `link`, `open_app`, …);
- webhook и long polling **нельзя** включать вместе;
- TLS: сертификат НУЦ Минцифры (`certs/russian_trusted_root_ca.pem` + клиент в `max_api.py`);
- кнопка мини-приложения `open_app` **требует** поле `web_app` = публичный ник бота (или кабинет mini-app). Без него API отвечает 400, и клавиатура часто теряется.

Логика дневника не копируется в MAX: копируется только «тонкое меню» и привязка личности.

## 7.2. Файлы MAX

| Файл | Назначение |
|------|------------|
| `app/api/max_bot.py` | Вход: webhook `POST /api/max/webhook`, long polling, разбор update, привязка |
| `app/services/max_api.py` | HTTP-клиент MAX (send, /me, subscribe, answers) + TLS |
| `app/services/max_svc/service.py` | `MaxService`: меню, callback, /tg-код, welcome |
| `app/services/max_svc/buttons.py` | `NotifyButton` → inline_keyboard MAX; `open_app` / fallback |
| `app/services/max_svc/menu.py` | Тексты «расписание / ДЗ / оценки» из общих сервисов |
| `app/services/max_svc/attendance.py` | Быстрый опрос без FSM |
| `app/services/max_svc/join_flow.py` | Вступление по `join_<token>` |
| `app/services/notify.py` | `MaxChannel` + универсальные кнопки |
| `new-site/src/utils/platformBridge.ts` | Детект MAX WebApp / initData |
| `test_max.py` | Смоук-тесты подписи и кнопок |

ENV (прод, один сервер TG+MAX):

- `MAX_BOT_TOKEN` (или `MAX_TOKEN`);
- `MAX_WEBHOOK_SECRET` + `WEBAPP_URL=https://…` для webhook;
- `MAX_BOT_USERNAME` — ник без `@` (если пусто/плейсхолдер — при старте берётся из `GET /me`);
- **не** ставить `MIGRATEBASE_PULL` на объединённом проде.

## 7.3. Доставка событий

При старте (`run.py`):

1. TLS-проверка корня Минцифры;
2. `resolve_bot_username()`;
3. если есть https `WEBAPP_URL` и секрет — `POST /subscriptions` на `/api/max/webhook`;
4. иначе — `clear_subscriptions` + `poll_forever()` (`GET /updates`).

Входящий update → `_handle` в `max_bot.py`.

## 7.4. Способы войти в MAX

Пока в `user_identities` нет пары `(provider=max, external_id=<max_user_id>)`, бот считает пользователя **непривязанным** и предлагает:

1. ссылку-приглашение группы (`join_<token>`);
2. сообщение `ФИО личный_код`;
3. одноразовый 8-значный код из Telegram (`/max`) → `consume_link_code`.

После успеха `_attach` пишет строку в `user_identities`. Дальше любой `/start` идёт по ветке «уже свой».

Обратно в Telegram: в MAX команда `/tg` или кнопка «Код для Telegram» → тот же `link_codes`, вставить в TG-бота.

## 7.5. Кнопки и Mini App

Универсальная модель: `NotifyButton(callback=… | url=… | open_app=True)` в `notify.py`.  
Рендер для MAX: `render_max_keyboard` / `menu_keyboard` в `buttons.py`.

- `callback` → событие `message_callback` → `MaxService.handle_callback`;
- `open_app` → мини-приложение с initData (**нужен ник** `MAX_BOT_USERNAME`);
- если ника нет — fallback `link` на `WEBAPP_URL` (откроет браузер **без** подписи → «войдите через Telegram»).

При 400 от API клиент сначала убирает `open_app` и пробует ещё раз, потом шлёт текст без клавиатуры (`max_api.send_message`).

## 7.6. Что уже паритетно с Telegram, что ещё нет

| Есть в MAX | Пока слабее / иначе |
|------------|---------------------|
| Привязка, /start для своих, тонкое меню | Полное FSM-меню как в aiogram |
| Расписание / ДЗ / оценки текстом | Файлы ДЗ — в дневнике |
| Быстрый опрос (full/sick/none) | late/partial — в Mini App |
| Join по ссылке | Пуши jobs всё ещё в основном через aiogram |
| Кнопка дневника (если open_app принят) | Капризность API к `open_app` / кабинету mini-app |

---

## 8. Разбор: `/start` → «Дневник на месте…»

Это путь **уже привязанного** пользователя MAX. Текст сейчас такой:

```text
Дневник на месте, {ФИО}.
Меню ниже. Чтобы открыть тот же аккаунт в Telegram — кнопка «Код для Telegram» или /tg.
```

(В клиенте MAX длинный текст иногда выглядит короче; смысл тот же.)

### 8.1. Цепочка вызовов

```
MAX (пользователь пишет /start или жмёт «Старт»)
        │
        ▼
platform-api2.max.ru
        │  webhook POST /api/max/webhook
        │  (или long polling GET /updates → тот же _handle)
        ▼
app/api/max_bot.py
  max_webhook()  ──проверяет X-Max-Bot-Api-Secret──► _handle(update)
        │
        ▼
  _sender(update)  →  (max_id, text="/start", callback_id=None, …)
        │
        ├─ не callback
        ├─ не join_<token>
        ▼
  user_by_identity(db, "max", str(max_id))   # app/core/identity.py
        │
        │  нашёлся User (есть строка в user_identities)
        ▼
  MaxService.handle_text(max_id, "/start")   # app/services/max_svc/service.py
        │
        │  low == "/start"  →  True
        ▼
  MaxService.send_linked_welcome(max_id, user)
        │
        │  текст «Дневник на месте, {full_name}…»
        │  attachments = menu_keyboard()      # buttons.py
        ▼
  MaxService.send_message → max_api.send_message
        │
        ▼
  Сообщение в чат MAX (+ inline-кнопки, если API их принял)
```

### 8.2. Соответствие строкам кода

1. **Вход webhook** — `app/api/max_bot.py`, `max_webhook` → `_handle`.
2. **Разбор update** — `_sender`: для `message_created` берёт `message.sender.user_id` и текст; для `bot_started` — `user.user_id` и payload/`/start`.
3. **Поиск личности** — `user_by_identity(..., "max", str(max_id))`.  
   Если записи нет — это **другая** ветка: приветствие «как войти» / код / ФИО (не «Дневник на месте»).
4. **Уже свой** — блок `if user:` → `svc.handle_text(...)`.  
   Если `handle_text` вернул `False`, всё равно вызывается `send_linked_welcome` (запасной путь).
5. **Команда /start** — в `MaxService.handle_text`:  
   `low in ("/start", "start", "привет", …)` → `await self.send_linked_welcome(max_id, user)` → `return True`.
6. **Текст ответа** — `MaxService.send_linked_welcome`: f-string с `user.full_name` + `attachments=menu_keyboard()`.
7. **Клавиатура** — `menu_keyboard()` в `buttons.py`: расписание, ДЗ, оценки, опрос, код для Telegram, `open_app` «Открыть дневник».
8. **Отправка** — `max_api.send_message` на `POST …/messages?user_id=…`.

### 8.3. Две ветки `/start` (важно не путать)

| Состояние | Что видит пользователь | Где в коде |
|-----------|------------------------|------------|
| MAX ещё **не** привязан | Текст «Как войти: join / ФИО+код / код из /max» | `max_bot._handle`, ветка `linked is None`, константа `_WELCOME` |
| MAX **привязан** | «Дневник на месте, …» + меню | `send_linked_welcome` |

Повторная привязка ФИО+кодом сначала шлёт «Готово, {ФИО}…», затем тот же `send_linked_welcome`.

### 8.4. Почему иногда «на месте», а кнопок нет

Ответ текстом уходит даже если MAX отклонил `attachments`.  
Типичная причина: `open_app` без валидного `web_app` / mini-app в кабинете → 400 → retry без open_app или совсем без клавиатуры.  
Дневник по обычной ссылке без initData кажется «разлогином», хотя `user_identities` на месте (следующий `/start` снова скажет «Дневник на месте»).

---

## 9. Фоновые задачи

`app/services/jobs.py` + `scheduler.py`: минутный tick по группам (опрос, напоминания пар, ДЗ на завтра), бэкапы, опционально MIGRATEBASE push/pull.  
На объединённом NL-сервере pull с зарубежки не включают — одна локальная БД на TG и MAX.

---

## 10. Как правильно менять поведение «на всех платформах»

| Хотите изменить | Куда идти |
|-----------------|-----------|
| Экран дневника, журнал, админ UI | `new-site/src/…`, потом `npm run build:site` |
| API / права / вход | `app/api/*`, `app/core/security.py`, `identity.py` |
| Расписание, дедуп пушей, «сейчас» | `app/services/schedule_utils.py`, `jobs.py` |
| Текст/кнопки тонкого меню MAX | `max_svc/menu.py`, `buttons.py`, `service.py` |
| Онбординг Telegram | `app/bot/handlers/auth.py` (не legacy `start.py`) |
| Привязка MAX / webhook | `app/api/max_bot.py`, `max_api.py` |

Не копировать одну и ту же бизнес-логику во второй бот: добавить канал в `notify` / вызвать общий сервис из `MaxService`.

---

## 11. Быстрый указатель «куда смотреть»

| Тема | Файлы |
|------|--------|
| Entry + lifespan | `run.py` |
| Карта для агентов | `AGENTS.md` |
| MAX webhook и /start | `app/api/max_bot.py` §8 этого документа |
| «Дневник на месте» | `app/services/max_svc/service.py` → `send_linked_welcome` |
| Кнопки MAX | `app/services/max_svc/buttons.py` |
| Подпись Mini App MAX | `app/core/security.py`, `new-site/src/utils/platformBridge.ts` |
| Тесты MAX | `test_max.py` |
