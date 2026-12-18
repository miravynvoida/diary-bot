#!/usr/bin/env bash
# Один контейнер: Postgres внутри (EMBEDDED_POSTGRES=1, по умолчанию) + бот.
# EMBEDDED_POSTGRES=0 — ждать внешний DATABASE_URL (compose-сервис db).
set -euo pipefail

# Та же папка, что в файловом менеджере хостинга (/app/data). Без Docker VOLUME.
export DATA_DIR="${DATA_DIR:-/app/data}"
export PGDATA="${PGDATA:-$DATA_DIR/pg}"
mkdir -p "$DATA_DIR" "$DATA_DIR/files" "$PGDATA"
# Явный маркер: открой /app/data в ФМ — должен быть файл .bot_data_here
echo "embedded=$(date -u +%Y-%m-%dT%H:%M:%SZ) pgdata=$PGDATA" > "$DATA_DIR/.bot_data_here" || true
ls -la "$DATA_DIR" || true
PG_USER="${PG_USER:-infobot}"
PG_PASSWORD="${PG_PASSWORD:-infobot}"
PG_DATABASE="${PG_DATABASE:-diary}"
DB_HOST="127.0.0.1"
DB_PORT="5432"
echo "📁 Данные: DATA_DIR=$DATA_DIR  PGDATA=$PGDATA (должно быть видно в ФМ как /app/data)"

# Разбор DATABASE_URL → переменные окружения ENTRY_*
eval "$(python3 - <<'PY'
import os
from urllib.parse import unquote, urlparse, quote
url = os.getenv("DATABASE_URL") or os.getenv("DB_URL") or ""
if not url or "://" not in url:
    raise SystemExit(0)
norm = url.replace("postgresql+asyncpg://", "postgresql://", 1)
if norm.startswith("postgres://"):
    norm = "postgresql://" + norm[len("postgres://"):]
u = urlparse(norm)
def esc(s):
    return "'" + (s or "").replace("'", "'\\''") + "'"
print(f"ENTRY_HOST={esc(u.hostname or '')}")
print(f"ENTRY_PORT={esc(str(u.port or 5432))}")
print(f"ENTRY_USER={esc(unquote(u.username or ''))}")
print(f"ENTRY_PASS={esc(unquote(u.password or ''))}")
print(f"ENTRY_DB={esc((u.path or '/').lstrip('/').split('/', 1)[0])}")
PY
)" || true

[[ -n "${ENTRY_HOST:-}" ]] && DB_HOST="$ENTRY_HOST"
[[ -n "${ENTRY_PORT:-}" ]] && DB_PORT="$ENTRY_PORT"
[[ -n "${ENTRY_USER:-}" ]] && PG_USER="$ENTRY_USER"
[[ -n "${ENTRY_PASS:-}" ]] && PG_PASSWORD="$ENTRY_PASS"
[[ -n "${ENTRY_DB:-}" ]] && PG_DATABASE="$ENTRY_DB"

if [[ "${USE_SQLITE:-}" =~ ^(1|true|yes)$ ]]; then
  echo "→ USE_SQLITE — Postgres не стартуем"
  exec python3 run.py
fi

is_local() {
  case "${1:-}" in 127.0.0.1|localhost|"") return 0 ;; *) return 1 ;; esac
}

EMBEDDED="${EMBEDDED_POSTGRES:-1}"
# Удалённый хост в DATABASE_URL → не поднимаем embedded
if ! is_local "$DB_HOST" && [[ "$DB_HOST" != "db" ]]; then
  EMBEDDED=0
  echo "→ DATABASE_URL → $DB_HOST (внешний), embedded выключен"
fi
# Явно выключен для docker compose + сервис db
if [[ "${EMBEDDED_POSTGRES:-}" == "0" ]]; then
  EMBEDDED=0
fi

wait_tcp() {
  local host="$1" port="$2" secs="${3:-60}"
  echo "→ Жду Postgres ${host}:${port} …"
  python3 - "$host" "$port" "$secs" <<'PY'
import socket, sys, time
host, port, secs = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
deadline = time.time() + secs
while time.time() < deadline:
    try:
        with socket.create_connection((host, port), timeout=2):
            print(f"→ Postgres {host}:{port} доступен", flush=True)
            raise SystemExit(0)
    except OSError:
        time.sleep(1)
print(f"❌ Нет Postgres на {host}:{port}", file=sys.stderr)
raise SystemExit(1)
PY
}

start_embedded() {
  echo "→ Встроенный Postgres в этом контейнере (один контейнер на хостинге)"
  mkdir -p "$PGDATA" /var/run/postgresql
  # Хостинг часто монтирует /app/data от root — без chown+700 postgres падает после старта
  if ! chown -R postgres:postgres "$PGDATA" /var/run/postgresql 2>/dev/null; then
    echo "⚠️ chown postgres на $PGDATA не удался — проверь права тома" >&2
  fi
  chmod 700 "$PGDATA" 2>/dev/null || true

  PG_BIN="$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1 || true)"
  if [[ -z "$PG_BIN" || ! -x "$PG_BIN/initdb" ]]; then
    echo "❌ В образе нет PostgreSQL server — пересобери Docker image"
    exit 1
  fi
  export PG_BIN

  # Пустая/битая папка без PG_VERSION (маркер ФМ, мусор) — initdb откажется
  if [[ ! -f "$PGDATA/PG_VERSION" ]]; then
    if [[ -n "$(ls -A "$PGDATA" 2>/dev/null || true)" ]]; then
      bak="${PGDATA}.bak.$(date -u +%Y%m%d%H%M%S)"
      echo "→ $PGDATA не пуста и без PG_VERSION — перенос в $bak"
      mv "$PGDATA" "$bak"
      mkdir -p "$PGDATA"
      chown postgres:postgres "$PGDATA"
      chmod 700 "$PGDATA"
    fi
    echo "→ initdb → $PGDATA"
    gosu postgres "$PG_BIN/initdb" -D "$PGDATA" --encoding=UTF8 --locale=C --auth-local=trust --auth-host=md5
    {
      echo "listen_addresses = '127.0.0.1'"
      echo "unix_socket_directories = '/var/run/postgresql'"
    } >> "$PGDATA/postgresql.conf"
  fi

  # Стейл postmaster.pid после редеплоя → ложный «уже запущен» / отказ старта
  if [[ -f "$PGDATA/postmaster.pid" ]] && ! gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
    echo "→ удаляю стейл postmaster.pid"
    rm -f "$PGDATA/postmaster.pid"
  fi

  if ! gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
    echo "→ pg_ctl start"
    gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" \
      -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=/var/run/postgresql" \
      -w start
  else
    echo "→ Postgres уже запущен"
  fi

  wait_tcp 127.0.0.1 "$DB_PORT" 45

  # роль + БД (пароль через dollar-quoting, без инъекций в простой SQL)
  gosu postgres psql -v ON_ERROR_STOP=1 -d postgres <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${PG_USER//\'/\'\'}') THEN
    CREATE ROLE ${PG_USER} LOGIN PASSWORD '${PG_PASSWORD//\'/\'\'}';
  ELSE
    ALTER ROLE ${PG_USER} WITH LOGIN PASSWORD '${PG_PASSWORD//\'/\'\'}';
  END IF;
END
\$\$;
SQL
  if [[ "$(gosu postgres psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='${PG_DATABASE}'")" != "1" ]]; then
    gosu postgres createdb -O "$PG_USER" "$PG_DATABASE"
    echo "→ БД ${PG_DATABASE} создана"
  fi
  if ! grep -qE '^host\s+all\s+all\s+127\.0\.0\.1/32\s+md5' "$PGDATA/pg_hba.conf" 2>/dev/null; then
    echo "host all all 127.0.0.1/32 md5" >> "$PGDATA/pg_hba.conf"
    gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" reload || true
  fi

  # Если postgres умрёт (OOM/права) — поднимем снова, иначе API даёт Connection refused / 500
  (
    while true; do
      sleep 8
      if ! gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
        echo "⚠️ Postgres упал — перезапуск…" >&2
        rm -f "$PGDATA/postmaster.pid"
        gosu postgres "$PG_BIN/pg_ctl" -D "$PGDATA" \
          -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=/var/run/postgresql" \
          -w start || echo "❌ pg_ctl start не удался" >&2
      fi
    done
  ) &

  export EMBEDDED_POSTGRES=1
  DATABASE_URL="$(
    PG_USER="$PG_USER" PG_PASSWORD="$PG_PASSWORD" DB_PORT="$DB_PORT" PG_DATABASE="$PG_DATABASE" python3 <<'PY'
from urllib.parse import quote
import os
empty = ""
u = quote(os.environ["PG_USER"], safe=empty)
p = quote(os.environ["PG_PASSWORD"], safe=empty)
port = os.environ["DB_PORT"]
db = os.environ["PG_DATABASE"]
print(f"postgresql+asyncpg://{u}:{p}@127.0.0.1:{port}/{db}")
PY
  )"
  export DATABASE_URL
  echo "→ Embedded OK: ${PG_USER}@127.0.0.1:${DB_PORT}/${PG_DATABASE} (данные в ${PGDATA})"
}

if [[ "$EMBEDDED" == "1" ]]; then
  start_embedded
else
  if is_local "$DB_HOST"; then
    DB_HOST="${DOCKER_DB_HOST:-db}"
  fi
  if ! wait_tcp "$DB_HOST" "$DB_PORT" 60; then
    echo "❌ Внешний Postgres недоступен. На хосте с ОДНИМ контейнером оставь EMBEDDED_POSTGRES=1." >&2
    exit 1
  fi
fi

exec python3 run.py
