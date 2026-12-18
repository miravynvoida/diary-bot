# Деплой на Bothost ([документация](https://bothost.ru/docs/))

## Варианты

1. **GitHub** — подключите репозиторий в дашборде Bothost (ветка `main` / `master`).
2. **Архив** — загрузите `.zip` через «Загрузка бота из архива».

В проекте уже есть `Dockerfile` (сборка `new-site` + Python + embedded Postgres).

## Обязательные ENV

| Переменная | Значение |
|------------|----------|
| `BOT_TOKEN` | токен Telegram-бота |
| `ADMIN_IDS` | ваш Telegram ID (создатель) |
| `OWNER_IDS` | то же или список создателей |
| `WEBAPP_URL` | `https://ваш-домен.bothost…` |
| `PORT` | обычно `8000` (см. проброс портов Bothost) |
| `BOT_USERNAME` | имя бота без `@` |
| `SEED_INITIAL_DATA` | **не ставить** или `0` — пустая БД; роли создаёте сами |

Опционально: `MAX_BOT_TOKEN`, `MAX_WEBHOOK_SECRET`, `MIGRATEBASE_URL` (не путать с `DATABASE_URL`).

## Данные

- Persistent path: `/app/data` (`DATA_DIR`) — БД между обновлениями.
- В архиве **нет** `.env`, `*.db`, списков реальных студентов.
- Создатель из `ADMIN_IDS`/`OWNER_IDS` появляется при первом `/start`; дальше — потоки, группы, студенты в админке.

## Точка входа

`run.py` (через entrypoint Docker). Главный файл в Bothost: не нужен, если используется Dockerfile.
