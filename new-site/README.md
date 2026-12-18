# Электронный журнал ВВФ МТУСИ — фронтенд

React 19 + Vite + Tailwind 4. Единый интерфейс для студентов, старост, преподавателей и администраторов.
Работает поверх FastAPI-бэкенда из корня репозитория (`/api/...`).

## Сборка и запуск в проде

```bash
npm run build:site        # из корня: ставит зависимости и собирает new-site/dist
python3 run.py            # FastAPI раздаёт new-site/dist на / и /admin
```

- Старые страницы (`static/index.html`, `static/admin.html`) доступны на `/legacy` и `/legacy/admin`.
- `USE_LEGACY_UI=1` (или отсутствие `new-site/dist`) возвращает старый UI на `/`.

## Разработка

```bash
python3 run.py                         # бэкенд на :3000
cd new-site && npm install && npm run dev   # фронт на :5173, /api проксируется на :3000
```

Вход: приложение открывается из Telegram (Mini App, подпись `initData`) или по ссылке `?tg_id=<id>`
(только для разработки). Для dev можно задать `VITE_DEV_TG_ID` в `new-site/.env.local`.

| Переменная | Назначение |
|---|---|
| `VITE_API_PROXY` | адрес бэкенда для dev-прокси (по умолчанию `http://localhost:3000`) |
| `VITE_DEV_TG_ID` | Telegram ID для локальной разработки без Telegram |
| `VITE_BOT_USERNAME` | username бота для ссылок «Открыть в боте» |

## Проверки

```bash
npm run lint   # tsc --noEmit
npm test       # unit-тесты утилит
```

## Структура

- `src/api/` — клиент и типизированные обёртки над `/api/*` (snake_case → camelCase).
- `src/context/JournalContext.tsx` — единое состояние, загрузка данных по группе и действия.
- `src/components/student|admin|teacher|common` — экраны по ролям.
- `src/utils/` — расчёты оценок, календарь учебных недель, режимы обслуживания.
