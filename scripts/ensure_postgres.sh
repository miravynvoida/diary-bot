#!/usr/bin/env bash
# Поднимает локальный PostgreSQL через docker compose, если его ещё нет / не отвечает.
# DATABASE_URL по умолчанию: postgresql+asyncpg://infobot:infobot@127.0.0.1:5432/diary
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Не трогаем, если явно SQLite
if [[ "${USE_SQLITE:-}" == "1" || "${USE_SQLITE:-}" == "true" ]]; then
  echo "→ USE_SQLITE=1 — Postgres не нужен"
  exit 0
fi

# Если DATABASE_URL указывает не на localhost — считаем, что БД уже внешняя/настроенная
DB_URL="${DATABASE_URL:-${DB_URL:-}}"
if [[ -n "$DB_URL" ]] && ! echo "$DB_URL" | grep -Eqi '@(127\.0\.0\.1|localhost|db)(:|/|$)'; then
  echo "→ DATABASE_URL не localhost — ensure_postgres пропускаю"
  exit 0
fi

compose() {
  if docker compose version >/dev/null 2>&1; then
    docker compose "$@"
  elif command -v docker-compose >/dev/null 2>&1; then
    docker-compose "$@"
  else
    return 127
  fi
}

have_docker=0
if command -v docker >/dev/null 2>&1 && compose version >/dev/null 2>&1; then
  have_docker=1
fi

pg_ready() {
  if command -v pg_isready >/dev/null 2>&1; then
    pg_isready -h 127.0.0.1 -p 5432 -U infobot -d diary >/dev/null 2>&1 && return 0
  fi
  if [[ "$have_docker" -eq 1 ]]; then
    compose exec -T db pg_isready -U infobot -d diary >/dev/null 2>&1 && return 0
  fi
  # python fallback
  python3 - <<'PY' >/dev/null 2>&1 && return 0
import socket
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", 5432))
except Exception:
    raise SystemExit(1)
finally:
    s.close()
PY
  return 1
}

if pg_ready; then
  echo "→ PostgreSQL на :5432 уже доступен"
  exit 0
fi

if [[ "$have_docker" -ne 1 ]]; then
  echo "❌ Нет локального Postgres и нет Docker."
  echo "   Установите Docker Desktop / docker+compose и повторите, либо задайте DATABASE_URL."
  exit 1
fi

echo "→ Поднимаю Postgres (docker compose up -d db)…"
mkdir -p data/pg
compose up -d db

echo -n "→ Жду готовности"
for i in $(seq 1 40); do
  if pg_ready; then
    echo " OK"
    exit 0
  fi
  echo -n "."
  sleep 1
done
echo
echo "❌ Postgres не поднялся за ~40с. Смотри: docker compose logs db"
exit 1
