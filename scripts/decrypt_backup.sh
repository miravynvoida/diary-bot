#!/usr/bin/env bash
# Расшифровка age-бэкапа дневника и (опционально) restore в тестовую БД.
#
# Требования: age + (для restore) postgresql-client (pg_restore).
# Приватный ключ — ТОЛЬКО офлайн / на машине админа, не на сервере бота.
#
# Примеры:
#   ./scripts/decrypt_backup.sh diary_backup_2026-12-03_21-00.dump.age ./out.dump
#   AGE_IDENTITY=~/.config/age/key.txt ./scripts/decrypt_backup.sh in.dump.age out.dump
#   RESTORE_URL=postgresql://user:pass@127.0.0.1:5432/diary_test \
#     ./scripts/decrypt_backup.sh in.dump.age /tmp/restored.dump --restore
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "Usage: $0 <backup.dump.age> <out.dump> [--restore]" >&2
  exit 2
fi

IN="$1"
OUT="$2"
DO_RESTORE="${3:-}"
IDENTITY="${AGE_IDENTITY:-${AGE_KEY_FILE:-$HOME/.config/age/key.txt}}"

if [[ ! -f "$IN" ]]; then
  echo "нет файла: $IN" >&2
  exit 1
fi
if [[ ! -f "$IDENTITY" ]]; then
  echo "нет age identity: $IDENTITY (задайте AGE_IDENTITY=...)" >&2
  exit 1
fi
if ! command -v age >/dev/null 2>&1; then
  echo "нужен бинарь age (brew install age / apt install age)" >&2
  exit 1
fi

age -d -i "$IDENTITY" -o "$OUT" "$IN"
echo "✅ расшифровано → $OUT ($(wc -c <"$OUT") bytes)"

if [[ "$DO_RESTORE" == "--restore" ]]; then
  if [[ -z "${RESTORE_URL:-}" ]]; then
    echo "для --restore задайте RESTORE_URL=postgresql://..." >&2
    exit 1
  fi
  # Не восстанавливайте в боевую БД этим скриптом — только тестовый URL.
  echo "→ pg_restore --clean --if-exists в RESTORE_URL (проверьте, что это ТЕСТ)"
  pg_restore --clean --if-exists --no-owner --no-acl -d "$RESTORE_URL" "$OUT"
  echo "✅ restore ok"
fi
