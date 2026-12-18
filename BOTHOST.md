# Деплой на Bothost ([документация](https://bothost.ru/docs/))

## Схема

**Один** бот на Bothost (платформа в форме = Telegram) + **одна** Postgres с тарифа.

| Канал | Как |
|--------|-----|
| Telegram | `BOT_TOKEN` |
| MAX | `MAX_BOT_TOKEN` + `MAX_BOT_USERNAME` + `MAX_WEBHOOK_SECRET` |
| Сайт + Mini App | один `WEBAPP_URL=https://…` (домен Bothost / привязанный к Mini App) |

Сайт и Telegram Mini App — **один и тот же HTTPS-домен** (`WEBAPP_URL`). В BotFather → Mini App URL = этот же адрес. В кабинете MAX → URL мини-приложения = он же.

## GitHub

Репозиторий: https://github.com/miravynvoida/diary-bot-1342 (private).  
В Bothost: «Подключение приватного репозитория» + deploy key / токен.

## ENV на Bothost (вставить в панель)

```env
BOT_TOKEN=<токен Telegram>
BOT_USERNAME=vvf_mtuci_edbot
ADMIN_IDS=8580512680,8411029132
OWNER_IDS=8580512680,8411029132

WEBAPP_URL=https://<ваш-домен-bothost-или-кастом>
PORT=8000

WEB_LOGIN_ENABLED=1

MAX_BOT_TOKEN=<токен MAX>
MAX_BOT_USERNAME=se14458358_bot
MAX_WEBHOOK_SECRET=<длинная случайная строка>

DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<host>:5432/<db>
# или SQL_HOST / SQL_USER / SQL_PASSWORD / SQL_DB_NAME — как выдаст Bothost Postgres

SEED_INITIAL_DATA=0
BETA_TEST=0
ALLOW_UNSIGNED_TG_ID=0
DEV_ADMIN_FALLBACK=0
```

Не ставить `MIGRATEBASE_PULL` на этом инстансе (одна живая БД).

## После деплоя

1. BotFather → Menu Button / Mini App → `WEBAPP_URL`
2. MAX кабинет → URL мини-приложения → `WEBAPP_URL`
3. Первый `/start` от каждого создателя (tg id из `OWNER_IDS`) — появится учётка создателя
4. Дальше в админке: потоки, группы, студенты (без автосида ФИО)

## Локально подогнать .env

```bash
python scripts/apply_prod_env.py https://ВАШ-ДОМЕН
```

Скрипт выставит двух создателей, MAX-ник, сайт, выключит сид/бету/dev-флаги; токены не трогает.
