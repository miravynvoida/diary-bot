"""Хранилище вложений: локальный диск (DATA_DIR/files) и опционально S3.

Канон: строка StoredFile + байты в сторе. Telegram/MAX file_id|token — только кэш отправки.
Раздача всегда через RBAC `/api/files/{id}` (публичных VIP-URL в S3 нет).
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Iterator

from fastapi import HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import DATA_DIR
from app.models.models import StoredFile

logger = logging.getLogger(__name__)

FILES_ROOT = Path(DATA_DIR) / "files"
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "150")) * 1024 * 1024
TG_OPTIONAL_MAX = 45 * 1024 * 1024
# Лимит Bot API getFile / download — файлы больше не скачать через Telegram.
TG_GETFILE_MAX = 20 * 1024 * 1024
CHUNK = 1024 * 1024

_SAFE = re.compile(r"[^A-Za-z0-9._\-\u0400-\u04FF]+")

# ── S3 (опционально) ─────────────────────────────────────────────────────────
S3_BUCKET = (os.getenv("S3_BUCKET") or "").strip()
S3_ENDPOINT = (os.getenv("S3_ENDPOINT") or "").strip() or None
S3_ACCESS_KEY = (os.getenv("S3_ACCESS_KEY") or os.getenv("AWS_ACCESS_KEY_ID") or "").strip()
S3_SECRET_KEY = (os.getenv("S3_SECRET_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY") or "").strip()
S3_REGION = (os.getenv("S3_REGION") or os.getenv("AWS_REGION") or "auto").strip() or "auto"
S3_PREFIX = (os.getenv("S3_PREFIX") or "files/").strip()
if S3_PREFIX and not S3_PREFIX.endswith("/"):
    S3_PREFIX += "/"
# SSE-S3 (AES256). Пусто / 0 / off — без шифрования на стороне сервера.
_SSE_RAW = (os.getenv("S3_SSE") or "AES256").strip()
S3_SSE = "" if _SSE_RAW.lower() in ("", "0", "off", "false", "none") else _SSE_RAW
# По умолчанию при S3 локальную копию после upload удаляем (экономия диска).
S3_KEEP_LOCAL = os.getenv("S3_KEEP_LOCAL", "").strip().lower() in ("1", "true", "yes")

S3_ENABLED = bool(S3_BUCKET and S3_ACCESS_KEY and S3_SECRET_KEY)

_s3_client = None


def ensure_files_root() -> Path:
    FILES_ROOT.mkdir(parents=True, exist_ok=True)
    return FILES_ROOT


def _safe_name(name: str | None) -> str:
    base = os.path.basename(name or "file")
    cleaned = _SAFE.sub("_", base).strip("._") or "file"
    return cleaned[:120]


def _new_rel_path(safe: str) -> str:
    year = str(datetime.utcnow().year)
    return f"{year}/{uuid.uuid4().hex}_{safe}".replace("\\", "/")


def _s3_object_key(rel: str) -> str:
    return f"{S3_PREFIX}{rel.lstrip('/')}"


def get_s3_client():
    """Ленивый boto3-клиент (sync). Вызывать через asyncio.to_thread."""
    global _s3_client
    if not S3_ENABLED:
        raise RuntimeError("S3 не настроен (нужны S3_BUCKET + S3_ACCESS_KEY + S3_SECRET_KEY)")
    if _s3_client is None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as e:
            raise RuntimeError("Для S3 установите boto3: pip install boto3") from e
        kwargs: dict = {
            "service_name": "s3",
            "aws_access_key_id": S3_ACCESS_KEY,
            "aws_secret_access_key": S3_SECRET_KEY,
            "region_name": S3_REGION if S3_REGION != "auto" else "us-east-1",
            "config": Config(signature_version="s3v4"),
        }
        if S3_ENDPOINT:
            kwargs["endpoint_url"] = S3_ENDPOINT
        _s3_client = boto3.client(**kwargs)
    return _s3_client


def _put_s3_file(key: str, path: Path, mime: str) -> None:
    client = get_s3_client()
    extra: dict = {"ContentType": mime or "application/octet-stream"}
    if S3_SSE:
        extra["ServerSideEncryption"] = S3_SSE
    client.upload_file(str(path), S3_BUCKET, key, ExtraArgs=extra)


def _get_s3_stream(key: str):
    client = get_s3_client()
    return client.get_object(Bucket=S3_BUCKET, Key=key)


def _delete_s3_key(key: str) -> None:
    client = get_s3_client()
    client.delete_object(Bucket=S3_BUCKET, Key=key)


def _download_s3_to_path(key: str, dest: Path) -> None:
    client = get_s3_client()
    dest.parent.mkdir(parents=True, exist_ok=True)
    client.download_file(S3_BUCKET, key, str(dest))


async def _maybe_upload_s3(row: StoredFile, abs_path: Path) -> None:
    if not S3_ENABLED:
        return
    key = _s3_object_key(row.storage_path)
    try:
        await asyncio.to_thread(_put_s3_file, key, abs_path, row.mime or "application/octet-stream")
    except Exception as e:
        logger.exception("S3 upload failed for %s", key)
        raise HTTPException(status_code=500, detail=f"Не удалось загрузить в S3: {e}") from e
    row.s3_key = key
    if not S3_KEEP_LOCAL:
        try:
            abs_path.unlink(missing_ok=True)
        except OSError:
            pass


async def save_upload(
    db: AsyncSession,
    upload: UploadFile,
    *,
    uploaded_by: int | None,
    group_name: str,
    tg_file_id: str | None = None,
) -> StoredFile:
    """Стримит UploadFile на диск (и в S3, если настроен) и создаёт StoredFile (без commit)."""
    ensure_files_root()
    safe = _safe_name(upload.filename)
    rel = _new_rel_path(safe)
    abs_path = FILES_ROOT / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)

    size = 0
    try:
        with open(abs_path, "wb") as out:
            while True:
                chunk = await upload.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close()
                    try:
                        abs_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise HTTPException(
                        status_code=413,
                        detail=f"Файл больше лимита {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ",
                    )
                out.write(chunk)
    except HTTPException:
        raise
    except Exception as e:
        try:
            abs_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail=f"Не удалось сохранить файл: {e}") from e

    mime = (upload.content_type or "application/octet-stream")[:120]
    row = StoredFile(
        storage_path=rel,
        original_name=safe,
        mime=mime,
        size=size,
        uploaded_by=uploaded_by,
        group_name=group_name[:20],
        tg_file_id=(tg_file_id or None),
    )
    db.add(row)
    await db.flush()
    await _maybe_upload_s3(row, abs_path)
    return row


async def save_bytes(
    db: AsyncSession,
    data: bytes,
    *,
    name: str,
    mime: str = "application/octet-stream",
    uploaded_by: int | None,
    group_name: str,
    tg_file_id: str | None = None,
) -> StoredFile:
    """Пишет готовые байты в стор (локально → опционально S3). Без commit."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Файл больше лимита {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ",
        )
    ensure_files_root()
    safe = _safe_name(name)
    rel = _new_rel_path(safe)
    abs_path = FILES_ROOT / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        abs_path.write_bytes(data)
    except Exception as e:
        try:
            abs_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail=f"Не удалось сохранить файл: {e}") from e

    row = StoredFile(
        storage_path=rel,
        original_name=safe,
        mime=(mime or "application/octet-stream")[:120],
        size=len(data),
        uploaded_by=uploaded_by,
        group_name=group_name[:20],
        tg_file_id=(tg_file_id or None),
    )
    db.add(row)
    await db.flush()
    await _maybe_upload_s3(row, abs_path)
    return row


def absolute_path(row: StoredFile) -> Path:
    return FILES_ROOT / row.storage_path


def has_local_bytes(row: StoredFile) -> bool:
    try:
        return absolute_path(row).is_file()
    except OSError:
        return False


def has_s3(row: StoredFile) -> bool:
    return bool(getattr(row, "s3_key", None) and S3_ENABLED)


def content_available(row: StoredFile) -> bool:
    return has_local_bytes(row) or has_s3(row)


async def materialize_path(row: StoredFile) -> tuple[Path, bool]:
    """Локальный Path для отправки в бота. Возвращает (path, is_temp).

    is_temp=True — вызывающий обязан удалить файл после использования.
    """
    path = absolute_path(row)
    if path.is_file():
        return path, False
    key = getattr(row, "s3_key", None)
    if key and S3_ENABLED:
        suffix = Path(row.original_name or "file").suffix or ""
        fd, tmp_name = tempfile.mkstemp(prefix="stored_", suffix=suffix)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            await asyncio.to_thread(_download_s3_to_path, key, tmp)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return tmp, True
    raise FileNotFoundError(f"StoredFile#{row.id}: нет локальных байт и S3")


def iter_s3_body(key: str, chunk_size: int = CHUNK) -> Iterator[bytes]:
    obj = _get_s3_stream(key)
    body = obj["Body"]
    while True:
        chunk = body.read(chunk_size)
        if not chunk:
            break
        yield chunk


async def open_for_response(row: StoredFile) -> tuple[str, Path | None, Iterator[bytes] | None]:
    """Для HTTP-отдачи: ('local', path, None) | ('s3', None, iterator)."""
    path = absolute_path(row)
    if path.is_file():
        return "local", path, None
    key = getattr(row, "s3_key", None)
    if key and S3_ENABLED:
        # get_object sync — в to_thread нельзя держать открытый стрим удобно;
        # читаем в память чанками через sync iterator, завёрнутый лениво.
        def _gen() -> Iterator[bytes]:
            yield from iter_s3_body(key)

        return "s3", None, _gen()
    raise FileNotFoundError("file missing")


def delete_file(row: StoredFile) -> None:
    try:
        absolute_path(row).unlink(missing_ok=True)
    except OSError:
        pass
    key = getattr(row, "s3_key", None)
    if key and S3_ENABLED:
        try:
            _delete_s3_key(key)
        except Exception:
            logger.exception("S3 delete failed for %s", key)


def attachment_dict(
    stored: StoredFile,
    *,
    ftype: str = "document",
    file_id: str | None = None,
) -> dict:
    """Дескриптор для JSON Homework/Material.files: storage_id канон, file_id — кэш."""
    fid = file_id or getattr(stored, "tg_file_id", None) or None
    return {
        "type": ftype,
        "name": stored.original_name or "файл",
        "storage_id": stored.id,
        "url": f"/api/files/{stored.id}",
        "size": stored.size,
        "file_id": fid,
    }


async def save_telegram_file(
    db: AsyncSession,
    bot,
    file_id: str,
    *,
    name: str,
    mime: str = "application/octet-stream",
    uploaded_by: int | None,
    group_name: str,
    ftype: str = "document",
) -> dict:
    """Скачивает file_id через Bot API → StoredFile. Возвращает attachment_dict.

    При ошибке/лимите 20 МБ пробрасывает исключение — вызывающий может оставить
    только file_id как fallback.
    """
    buf = io.BytesIO()
    try:
        await bot.download(file_id, destination=buf)
    except Exception as e:
        # Telegram часто отвечает File is too big для >20 МБ
        raise RuntimeError(f"Telegram download failed ({file_id[:24]}…): {e}") from e
    data = buf.getvalue()
    if not data:
        raise RuntimeError("Telegram вернул пустой файл")
    if len(data) > TG_GETFILE_MAX:
        # На всякий случай, если download всё же отдал крупный буфер
        raise RuntimeError(f"Файл {len(data)} байт > лимита getFile {TG_GETFILE_MAX}")
    stored = await save_bytes(
        db,
        data,
        name=name,
        mime=mime,
        uploaded_by=uploaded_by,
        group_name=group_name,
        tg_file_id=file_id,
    )
    return attachment_dict(stored, ftype=ftype, file_id=file_id)
