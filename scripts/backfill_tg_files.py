#!/usr/bin/env python3
"""Бэкфилл старых Telegram file_id → StoredFile (канон стора).

Скачивает вложения ДЗ / материалов / конспектов, у которых есть file_id
без storage_id, и дописывает storage_id (+ url) в JSON. file_id остаётся
как кэш отправки.

Лимит Bot API getFile = 20 МБ: каждый файл в своём try/except; ошибки
логируются для ручной перезаливки через сайт, скрипт не падает целиком.

Использование:
  BOT_TOKEN=123:ABC python3 scripts/backfill_tg_files.py
  BOT_TOKEN=… DRY_RUN=1 python3 scripts/backfill_tg_files.py   # только отчёт
  BOT_TOKEN=… LIMIT=50 python3 scripts/backfill_tg_files.py    # первые N кандидатов

Нужен рабочий DATABASE_URL / SQL_* / USE_SQLITE как у основного приложения.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from dataclasses import dataclass, field

# Корень репо в PYTHONPATH
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("backfill_tg_files")

DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes")
LIMIT = int(os.getenv("LIMIT", "0") or "0")


@dataclass
class Stats:
    scanned: int = 0
    candidates: int = 0
    ok: int = 0
    skipped: int = 0
    failed: list[str] = field(default_factory=list)


def _has_storage(item: dict) -> bool:
    raw = item.get("storage_id", item.get("storage_file_id"))
    try:
        return raw is not None and int(raw) > 0
    except (TypeError, ValueError):
        return False


def _file_id(item: dict) -> str | None:
    fid = (item.get("file_id") or "").strip()
    return fid or None


def _guess_mime(name: str, ftype: str) -> str:
    lower = (name or "").lower()
    if ftype == "photo" or lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".pdf"):
        return "application/pdf"
    if ftype == "video" or lower.endswith((".mp4", ".mov")):
        return "video/mp4"
    if ftype == "audio":
        return "audio/mpeg"
    if ftype == "voice":
        return "audio/ogg"
    return "application/octet-stream"


async def _backfill_item(
    session,
    bot,
    item: dict,
    *,
    uploaded_by: int | None,
    group_name: str,
    stats: Stats,
    label: str,
) -> dict:
    """Возвращает обновлённый дескриптор (или исходный при skip/fail)."""
    stats.scanned += 1
    fid = _file_id(item)
    if not fid:
        return item
    if _has_storage(item):
        stats.skipped += 1
        return item

    stats.candidates += 1
    if LIMIT and stats.candidates > LIMIT:
        stats.skipped += 1
        return item

    name = item.get("name") or "файл"
    ftype = (item.get("type") or "document").strip().lower()
    mime = item.get("mime") or _guess_mime(name, ftype)

    if DRY_RUN:
        log.info("[dry-run] %s → скачал бы file_id=%s… name=%s", label, fid[:20], name)
        stats.ok += 1
        return item

    try:
        from app.services.file_store import save_telegram_file, TG_GETFILE_MAX

        att = await save_telegram_file(
            session,
            bot,
            fid,
            name=name,
            mime=mime,
            uploaded_by=uploaded_by,
            group_name=group_name or "all",
            ftype=ftype,
        )
        # сохраняем прочие поля (если были)
        merged = dict(item)
        merged.update(att)
        stats.ok += 1
        log.info("OK %s → storage_id=%s (%s, %s байт)", label, att["storage_id"], name, att.get("size"))
        return merged
    except Exception as e:
        msg = f"{label} file_id={fid[:24]}… name={name}: {e}"
        stats.failed.append(msg)
        log.warning("FAIL %s (лимит getFile=%s МБ — перезалейте вручную через сайт)", msg, TG_GETFILE_MAX // (1024 * 1024))
        return item


async def _process_files_json(
    session,
    bot,
    raw: str | None,
    *,
    uploaded_by: int | None,
    group_name: str,
    stats: Stats,
    label: str,
) -> tuple[str | None, bool]:
    """Возвращает (новый_json|None, changed)."""
    from app.services.tg_files import parse_files

    items = parse_files(raw)
    if not items:
        return raw, False
    changed = False
    out: list[dict] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        had = _has_storage(item)
        new_item = await _backfill_item(
            session,
            bot,
            item,
            uploaded_by=uploaded_by,
            group_name=group_name,
            stats=stats,
            label=f"{label}[{i}]",
        )
        if not had and _has_storage(new_item):
            changed = True
        out.append(new_item)
    if not changed:
        return raw, False
    return json.dumps(out, ensure_ascii=False), True


async def run() -> int:
    from aiogram import Bot
    from sqlalchemy import select

    from app.core.config import BOT_TOKEN
    from app.core.database import AsyncSessionLocal, init_db_and_migrate
    from app.models.models import Homework, SubjectMaterial, LectureNote
    from app.services.file_store import TG_GETFILE_MAX, save_telegram_file

    token = (BOT_TOKEN or os.getenv("BOT_TOKEN") or "").strip()
    if not token or ":" not in token or "DEV_PLACEHOLDER" in token:
        log.error("Нужен валидный BOT_TOKEN (Telegram) для getFile/download")
        return 2

    await init_db_and_migrate()
    bot = Bot(token=token)
    stats = Stats()

    try:
        async with AsyncSessionLocal() as session:
            # ── Homework.files ────────────────────────────────────────────
            hws = (await session.execute(select(Homework))).scalars().all()
            log.info("Homework rows: %s", len(hws))
            for hw in hws:
                new_json, changed = await _process_files_json(
                    session,
                    bot,
                    hw.files,
                    uploaded_by=None,
                    group_name=hw.group_name or "all",
                    stats=stats,
                    label=f"homework#{hw.id}",
                )
                if changed and not DRY_RUN:
                    hw.files = new_json

            # ── SubjectMaterial.files + одиночный file_id ─────────────────
            mats = (await session.execute(select(SubjectMaterial))).scalars().all()
            log.info("SubjectMaterial rows: %s", len(mats))
            for mat in mats:
                new_json, changed = await _process_files_json(
                    session,
                    bot,
                    getattr(mat, "files", None),
                    uploaded_by=mat.uploaded_by,
                    group_name=mat.group_name or "all",
                    stats=stats,
                    label=f"material#{mat.id}.files",
                )
                if changed and not DRY_RUN:
                    mat.files = new_json

                # Legacy: одна колонка file_id без storage_file_id
                if mat.file_id and not mat.storage_file_id:
                    stats.scanned += 1
                    stats.candidates += 1
                    if LIMIT and stats.candidates > LIMIT:
                        stats.skipped += 1
                    elif DRY_RUN:
                        log.info("[dry-run] material#%s.file_id → StoredFile", mat.id)
                        stats.ok += 1
                    else:
                        try:
                            att = await save_telegram_file(
                                session,
                                bot,
                                mat.file_id,
                                name=mat.title or "материал",
                                mime="application/octet-stream",
                                uploaded_by=mat.uploaded_by,
                                group_name=mat.group_name or "all",
                                ftype="document",
                            )
                            mat.storage_file_id = att["storage_id"]
                            stats.ok += 1
                            log.info(
                                "OK material#%s.file_id → storage_file_id=%s",
                                mat.id,
                                att["storage_id"],
                            )
                        except Exception as e:
                            msg = f"material#{mat.id}.file_id: {e}"
                            stats.failed.append(msg)
                            log.warning(
                                "FAIL %s (лимит getFile=%s МБ — перезалейте вручную)",
                                msg,
                                TG_GETFILE_MAX // (1024 * 1024),
                            )

            # ── LectureNote.files ─────────────────────────────────────────
            notes = (await session.execute(select(LectureNote))).scalars().all()
            log.info("LectureNote rows: %s", len(notes))
            for note in notes:
                new_json, changed = await _process_files_json(
                    session,
                    bot,
                    note.files,
                    uploaded_by=note.created_by,
                    group_name=note.group_name or "all",
                    stats=stats,
                    label=f"note#{note.id}",
                )
                if changed and not DRY_RUN:
                    note.files = new_json

            if not DRY_RUN:
                await session.commit()
                log.info("commit OK")
            else:
                await session.rollback()
                log.info("dry-run — rollback")
    finally:
        await bot.session.close()

    log.info(
        "Готово: scanned=%s candidates=%s ok=%s skipped=%s failed=%s",
        stats.scanned,
        stats.candidates,
        stats.ok,
        stats.skipped,
        len(stats.failed),
    )
    if stats.failed:
        log.warning("── Файлы для ручной перезаливки (%s) ──", len(stats.failed))
        for line in stats.failed:
            log.warning("  • %s", line)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
