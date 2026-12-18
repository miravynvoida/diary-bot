# Колоночное шифрование (фаза 2)

После стабилизации единого NL-инстанса. **Не в окне cutover.**

## Что шифруется

| Поле | Колонки | Поиск |
|------|---------|--------|
| ФИО | `users.full_name` (legacy) + `fio_enc` / `fio_hash` | exact по `fio_hash`; ILIKE → выборка группы + decrypt в Python |
| Код входа | `users.code` (legacy) + `login_code_hash` | hash + перевыпуск (`reissue_login_code`) |
| Причина опроса | `attendance.reason` + `reason_enc` | dual-read |
| Тикеты | `tickets.subject` + `subject_enc`; `ticket_replies.text` + `text_enc` | dual-read |

**Не шифруем:** `group_name`, даты, оценки, номера пар, статусы — иначе ломаются индексы / стипендия / расписание.

Формат ciphertext: `v1:<nonce_b64url>:<ct_b64url>` (AES-256-GCM).  
ENV: `DATA_ENCRYPTION_KEY`, `PEPPER_KEY` (base64 / hex / длинная строка → 32 байта).

Библиотека: `app/core/crypto.py` (`encrypt_text` / `decrypt_text` / `blind_hmac` / dual-read setters).

## Сосуществование миграций

1. **Runtime (как сейчас):** `Base.metadata.create_all` + `_COLUMN_MIGRATIONS` в `app/core/database.py` — при старте добавит nullable-колонки, если их нет.
2. **Alembic (новый канон для схемы):** `alembic upgrade head` → ревизия `0001_encryption` (те же колонки + индексы `fio_hash` / `login_code_hash`).

Оба пути **additive и идемпотентны**. Не удаляйте `_COLUMN_MIGRATIONS`, пока Alembic не станет единственным способом эволюции на всех инстансах. Новые шифро-колонки дублируйте в оба места до полного перехода.

```bash
# опционально после деплоя (Postgres)
DATABASE_URL='postgresql+asyncpg://…' alembic upgrade head
```

## Rollout (безопасный)

1. Выставить `DATA_ENCRYPTION_KEY` и `PEPPER_KEY` в ENV (бэкап ключей офлайн; смена pepper инвалидирует все hash).
2. Задеплоить код с колонками + dual-read helpers (plaintext ещё читается).
3. Постепенно писать через `set_user_fio_fields` / `set_attendance_reason` / … (dual-write).
4. Backfill скриптом (отдельная задача): заполнить `*_enc` / `*_hash` для старых строк; **не** дропать plaintext в том же PR.
5. Когда 100% строк имеют enc/hash и все call-sites на helpers — отдельная Alembic-ревизия: очистить plaintext / сузить колонки.
6. `User.code`: предпочитать `login_code_hash` + разовый перевыпуск кодов студентам; plaintext `code` обнулять только после миграции входов.

Без ключей в ENV шифрование **не включается** (passthrough) — можно катить схему заранее.

## Ручной cutover NL (не автоматизировано здесь)

См. план unification: stop старых → dump TG → restore NL → `merge_max_identities` → DNS → smoke. Шифрование колонок — **после** этого.
