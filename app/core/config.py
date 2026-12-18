import os
from datetime import timezone, timedelta, date
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()

# 3 Главных администратора (доступ ко всем группам потока)
raw_admin_ids = os.getenv("ADMIN_IDS", "8411029132")
ADMIN_IDS = [int(x.strip()) for x in raw_admin_ids.split(",") if x.strip().isdigit()]
if not ADMIN_IDS:
    ADMIN_IDS = [8411029132]
ADMIN_TG_ID = ADMIN_IDS[0]

def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")

# --- Аутентификация API -------------------------------------------------------
# Боевой режим: личность берётся ТОЛЬКО из подписанного Telegram initData (заголовок X-Tg-Init-Data).
# ?tg_id= / ?admin_tg_id= в запросе не подписаны — любой мог представиться админом.
# Неподписанный tg_id принимается ТОЛЬКО при явном ALLOW_UNSIGNED_TG_ID=1 (не включать в проде).
# Раньше unsigned включался молча при пустом/битом BOT_TOKEN — это открывало подмену личности.
BOT_TOKEN_VALID = bool(BOT_TOKEN and ":" in BOT_TOKEN and "DEV_PLACEHOLDER" not in BOT_TOKEN)
ALLOW_UNSIGNED_TG_ID = _env_flag("ALLOW_UNSIGNED_TG_ID")
# Только для локальной разработки: без tg_id и подписи действовать как ADMIN_IDS[0].
# Работает лишь вместе с ALLOW_UNSIGNED_TG_ID=1.
DEV_ADMIN_FALLBACK = _env_flag("DEV_ADMIN_FALLBACK")
# Максимальный возраст подписи initData (auth_date), сек. Защита от повторного использования утёкшей подписи.
INITDATA_MAX_AGE = int(os.getenv("INITDATA_MAX_AGE", "86400"))

# --- Создатели (владельцы проекта): видят статистику по ВСЕМ потокам и платформам ---------------------------
# По умолчанию — те же, что ADMIN_IDS. Отдельный список нужен, если админов больше, чем создателей.
_raw_owner_ids = os.getenv("OWNER_IDS", "")
OWNER_IDS = [int(x.strip()) for x in _raw_owner_ids.split(",") if x.strip().isdigit()] or list(ADMIN_IDS)

# --- Бета-тест (только для ТЕСТОВОГО бота/сервера!) -----------------------------------------------------------
# BETA_TEST=on включает отладочную панель: в боте — команда /beta и кнопка в меню, в Mini App — плавающий значок
# «🧪 BETA» (сдвиг времени, тестовые уведомления себе, демо-данные, лог запросов). Доступна админам, создателям и
# Telegram ID из BETA_TESTERS. В боевом боте держите выключенным: панель двигает «часы» планировщика.
BETA_TEST = _env_flag("BETA_TEST")
_raw_beta_testers = os.getenv("BETA_TESTERS", "")
BETA_TESTERS = [int(x.strip()) for x in _raw_beta_testers.split(",") if x.strip().isdigit()]

# --- Мульти-платформа: сайт ---------------------------------------------------------------------------
# Вход на сайте по ФИО + код / одноразовому коду из бота. Выключен по умолчанию: включайте осознанно.
WEB_LOGIN_ENABLED = _env_flag("WEB_LOGIN_ENABLED")
SESSION_TTL_DAYS = int(os.getenv("SESSION_TTL_DAYS", "30"))
# Бот в мессенджере MAX (platform-api2.max.ru). Пустой токен = MAX выключен, Telegram не трогается.
# Bothost для бота «Max» кладёт токен и в MAX_TOKEN, и иногда в BOT_TOKEN без двоеточия (это не токен Telegram).
_max_token = os.getenv("MAX_BOT_TOKEN", "").strip() or os.getenv("MAX_TOKEN", "").strip()
if not _max_token:
    _maybe = os.getenv("BOT_TOKEN", "").strip()
    if _maybe and ":" not in _maybe and "DEV_PLACEHOLDER" not in _maybe:
        _max_token = _maybe
MAX_BOT_TOKEN = _max_token
MAX_WEBHOOK_SECRET = os.getenv("MAX_WEBHOOK_SECRET", "").strip()
MAX_API_BASE = os.getenv("MAX_API_BASE", "https://platform-api2.max.ru").rstrip("/")
# Ник бота в MAX для диплинков https://max.ru/<name>?start=… (без @). Пусто = кнопка MAX на /join без прямой ссылки.
MAX_BOT_USERNAME = os.getenv("MAX_BOT_USERNAME", "").strip().lstrip("@")
# Сколько дней хранить события статистики входов/активности
USAGE_RETENTION_DAYS = int(os.getenv("USAGE_RETENTION_DAYS", "400"))
# Колоночное шифрование (опционально; без ключей dual-read = plaintext). См. docs/encryption.md
DATA_ENCRYPTION_KEY = os.getenv("DATA_ENCRYPTION_KEY", "").strip()
PEPPER_KEY = os.getenv("PEPPER_KEY", "").strip()

WEBAPP_URL = os.getenv("WEBAPP_URL", "http://localhost:3000").rstrip("/")
PORT = int(os.getenv("PORT", "3000"))
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()

# Автосид студентов/предметов/групп Р 26-* при старте. По умолчанию ВЫКЛ:
# пустая БД = только таблицы; данные — из MIGRATEBASE (кнопка в админке) или руками.
# Включи SEED_INITIAL_DATA=1 только для локальной демо-базы / тестов.
SEED_INITIAL_DATA = _env_flag("SEED_INITIAL_DATA")

# Московское время (GMT+3)
MSK = timezone(timedelta(hours=3))

# Группы 1 курса ВВФ МТУСИ
GROUPS = ["Р 26-1", "Р 26-2"]
# Начальные данные для сидинга: поток по умолчанию с этими группами. Дальше потоки и группы
# создаются в админке (таблицы streams/groups); актуальный список — app/core/groups.py, а не GROUPS.
DEFAULT_STREAM_NAME = os.getenv("DEFAULT_STREAM_NAME", "1 курс ВВФ")

def _normalize_pg_url(url: str) -> str:
    """postgres:// / postgresql:// → postgresql+asyncpg:// для SQLAlchemy."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    if url.startswith("postgresql://") and not url.startswith("postgresql+"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _in_docker() -> bool:
    return os.path.exists("/.dockerenv") or os.getenv("IN_DOCKER", "").strip() in ("1", "true", "yes")


def _embedded_postgres() -> bool:
    """Postgres внутри того же контейнера (один контейнер на хостинге)."""
    v = os.getenv("EMBEDDED_POSTGRES", "1" if _in_docker() else "0").strip().lower()
    return v in ("1", "true", "yes", "on")


def _dockerize_db_host(url: str) -> str:
    """При отдельном сервисе db (compose) подменяем localhost→db.
    При EMBEDDED_POSTGRES=1 оставляем 127.0.0.1 — Postgres в этом же контейнере."""
    if not url or not _in_docker() or _embedded_postgres():
        return url
    import re
    host = (os.getenv("DOCKER_DB_HOST") or "db").strip() or "db"
    new_url, n = re.subn(r"@(127\.0\.0\.1|localhost)(?=:/|:/|/|:)", f"@{host}", url, count=1)
    if n == 0:
        new_url, n = re.subn(r"@(127\.0\.0\.1|localhost)(:\d+)?/", rf"@{host}\2/", url, count=1)
    if n:
        print(f"🐳 DATABASE_URL: localhost→{host} (отдельный сервис db)")
    return new_url


# Путь к БД и драйвер (PostgreSQL asyncpg — основной; SQLite — только явно, для локальных тестов)
# DATABASE_URL — локальная/рабочая БД рядом с ботом. MIGRATEBASE_URL — зарубежный cold-backup (только синк дампа).
raw_db_url = os.getenv("DATABASE_URL") or os.getenv("DB_URL", "")
raw_migrate_url = (os.getenv("MIGRATEBASE_URL") or os.getenv("MIGRATE_BASE_URL") or "").strip()

# Если переданы параметры Cloud SQL / PostgreSQL по отдельности
sql_host = os.getenv("SQL_HOST")
sql_user = os.getenv("SQL_USER")
sql_pass = os.getenv("SQL_PASSWORD")
sql_db = os.getenv("SQL_DB_NAME")

USE_SQLITE = os.getenv("USE_SQLITE", "").strip() in ("1", "true", "yes")

# Постоянное хранилище на bot-host: /app/data (видно в файловом менеджере).
# Postgres → DATA_DIR/pg, файлы → DATA_DIR/files, SQLite-dev → DATA_DIR/diary.db
DATA_DIR = os.getenv("DATA_DIR", "/app/data" if os.path.isdir("/app/data") else ".")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(os.path.join(DATA_DIR, "files"), exist_ok=True)
os.makedirs(os.path.join(DATA_DIR, "pg"), exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "diary.db")
# Маркер для файлового менеджера: если его не видно — процесс пишет не в тот том
_marker = os.path.join(DATA_DIR, ".bot_data_here")
try:
    with open(_marker, "w", encoding="utf-8") as f:
        f.write(f"ok\nDATA_DIR={os.path.realpath(DATA_DIR)}\n")
except OSError as e:
    print(f"⚠️ Не удалось записать {_marker}: {e}")
print(
    f"📁 DATA_DIR={DATA_DIR} realpath={os.path.realpath(DATA_DIR)} "
    f"(pg → {os.path.join(DATA_DIR, 'pg')}, files → {os.path.join(DATA_DIR, 'files')})"
)

DB_URL: str
if sql_host and sql_user and sql_db:
    host = sql_host
    if _in_docker() and not _embedded_postgres() and host in ("127.0.0.1", "localhost"):
        host = (os.getenv("DOCKER_DB_HOST") or "db").strip() or "db"
        print(f"🐳 SQL_HOST: localhost→{host}")
    DB_URL = f"postgresql+asyncpg://{sql_user}:{sql_pass}@{host}/{sql_db}"
elif raw_db_url:
    DB_URL = _dockerize_db_host(_normalize_pg_url(raw_db_url))
elif USE_SQLITE:
    DB_URL = f"sqlite+aiosqlite:///{DB_PATH}"
else:
    # SQLite — явный dev-фолбэк. В проде обязательно задать DATABASE_URL / SQL_*.
    print("⚠️ DATABASE_URL/SQL_* не заданы — использую локальный SQLite (только для разработки!). "
          "Для продакшена настрой PostgreSQL (asyncpg) или явно включи USE_SQLITE=1.")
    DB_URL = f"sqlite+aiosqlite:///{DB_PATH}"

# Режим PostgreSQL или SQLite
IS_POSTGRES = DB_URL.startswith("postgresql")

# Зарубежная БД только для cold-backup (pg_restore), бот к ней в рантайме не ходит
# asyncpg-нормализация не нужна для pg_restore — храним как есть после postgres://→postgresql://
MIGRATEBASE_URL = ""
if raw_migrate_url:
    mu = raw_migrate_url
    if mu.startswith("postgres://"):
        mu = "postgresql://" + mu[len("postgres://"):]
    MIGRATEBASE_URL = mu  # libpq / pg_restore; sslmode добавит scheduler при необходимости
# Тестовый MAX (и подобные зеркала): зарубеж → локально при старте и по крону.
# На боевом Telegram НЕ включать — иначе локалку перезапишет cold-backup.
# Инстанс с флагом не пушит обратно на MIGRATEBASE (источник правды — Telegram).
MIGRATEBASE_PULL = _env_flag("MIGRATEBASE_PULL")
MIGRATEBASE_PULL_HOURS = max(1, int(os.getenv("MIGRATEBASE_PULL_HOURS", "3") or "3"))

# Шифрование бэкапов age (публичный ключ получателя). Приватный ключ только офлайн.
# После стабильных .dump.age в Telegram имеет смысл пересмотреть нужность открытого
# MIGRATEBASE push (не ломаем текущий sync, пока флаг/ключ не отключат явно).
BACKUP_AGE_RECIPIENT = os.getenv("BACKUP_AGE_RECIPIENT", "").strip()
# Если 1 и задан BACKUP_AGE_RECIPIENT — не пушить открытый дамп на MIGRATEBASE (только age→Telegram).
BACKUP_SKIP_MIGRATEBASE = _env_flag("BACKUP_SKIP_MIGRATEBASE")

# --- Академический календарь и опрос посещаемости (портировано из инфобота) ---
def _parse_iso_env(name: str, default: date) -> date:
    raw = os.getenv(name, "").strip()
    if raw:
        try:
            parts = [int(p) for p in raw.split("-")]
            if len(parts) == 3:
                return date(parts[0], parts[1], parts[2])
        except ValueError:
            pass
    return default

# Первый день семестра (начало 1-й недели); от него считается номер учебной недели
FIRST_WEEK_START = _parse_iso_env("FIRST_WEEK_START", date(2026, 9, 2))

# Опрос посещаемости
ATTENDANCE_ASK_MINUTES = int(os.getenv("ATTENDANCE_ASK_MINUTES", "60"))       # за 60 мин до 1-й пары
_raw_reminds = os.getenv("ATTENDANCE_REMIND_MINUTES", "40,20,10")
ATTENDANCE_REMIND_MINUTES = [int(x) for x in _raw_reminds.split(",") if x.strip().isdigit()]
ATTENDANCE_SUMMARY_MINUTES = int(os.getenv("ATTENDANCE_SUMMARY_MINUTES", "5"))  # сводка старосте за 5 мин

# Время автоархива ДЗ (HH:MM по МСК)
HW_ARCHIVE_TIME = os.getenv("HW_ARCHIVE_TIME", "18:00")

# Сетка звонков (7 пар, как в инфоботе; журнальные 6 — подмножество)
PAIR_SLOTS = {
    1: ("08:30", "10:00"),
    2: ("10:10", "11:40"),
    3: ("11:50", "13:20"),
    4: ("13:50", "15:20"),
    5: ("15:30", "17:00"),
    6: ("17:10", "18:40"),
    7: ("18:50", "20:20"),
}

WEEKDAYS_RU = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]  # datetime.weekday() → код дня

# Базовый список аудиторий кампуса (через запятую). Дополняется system_settings.campus_rooms
# и всеми room из расписания потока. Env CAMPUS_ROOMS перекрывает дефолт, если задан.
_DEFAULT_CAMPUS_ROOMS = "302,303,404,405,406,411,412,413,414,415,416,417,С/зал"
CAMPUS_ROOMS = [
    x.strip()
    for x in os.getenv("CAMPUS_ROOMS", _DEFAULT_CAMPUS_ROOMS).split(",")
    if x.strip()
]

# Версия продукта (показ в /health, бета-HUD, /beta). Сборку задайте APP_BUILD=… при деплое
# или оставьте пустым — возьмём короткий git SHA, иначе «local».
APP_VERSION = os.getenv("APP_VERSION", "4.8").strip() or "4.8"


def _detect_app_build() -> str:
    env = os.getenv("APP_BUILD", "").strip()
    if env:
        return env
    # Числовой билд по умолчанию (не git SHA) — удобнее в архивах и бета-HUD.
    return "2843"


APP_BUILD = _detect_app_build()


def app_version_label() -> str:
    """Короткая метка для UI: V4.8 · 2840"""
    return f"V{APP_VERSION} · {APP_BUILD}"
