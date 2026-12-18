#!/usr/bin/env python3
"""Слияние user_identities (provider=max) из старой MAX-БД в целевую (после restore TG → NL).

Sanity: матч по (fio_norm, group_name); user_id из источника используется только после
проверки, что ФИО/группа совпадают с целевым пользователем. Конфликты uq
(provider,external_id) и (user_id,provider) — лог + skip строки (SAVEPOINT), без abort.

По умолчанию dry-run (ничего не пишет).

Примеры:
  # только отчёт
  python3 scripts/merge_max_identities.py \\
    --source 'postgresql+asyncpg://…@max-old/diary' \\
    --target 'postgresql+asyncpg://…@nl/diary'

  # применить
  python3 scripts/merge_max_identities.py --source … --target … --apply

  # или через ENV
  SOURCE_DATABASE_URL=… TARGET_DATABASE_URL=… python3 scripts/merge_max_identities.py --apply
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.seed_data import normalize_fio
from app.models.models import User, UserIdentity


def _norm_url(url: str) -> str:
    u = (url or "").strip()
    if u.startswith("postgres://"):
        u = "postgresql+asyncpg://" + u[len("postgres://") :]
    elif u.startswith("postgresql://") and "+asyncpg" not in u:
        u = "postgresql+asyncpg://" + u[len("postgresql://") :]
    return u


def _fold(v: str) -> str:
    return normalize_fio(v or "").replace("ё", "е")


@dataclass
class MergeStats:
    source_rows: int = 0
    would_insert: int = 0
    inserted: int = 0
    skipped_no_match: int = 0
    skipped_fio_mismatch: int = 0
    skipped_uq_external: int = 0
    skipped_uq_user: int = 0
    skipped_other: int = 0


def _engine_kwargs(url: str) -> dict:
    kw: dict = {"echo": False}
    if "sqlite" in url:
        return kw
    try:
        from urllib.parse import urlparse

        host = (urlparse(url.replace("postgresql+asyncpg://", "postgresql://", 1)).hostname or "").lower()
    except Exception:  # noqa: BLE001
        host = ""
    if host in ("127.0.0.1", "localhost"):
        kw["connect_args"] = {"ssl": False}
    return kw


async def _load_source_rows(session: AsyncSession) -> list[dict]:
    """Строки max-identity + fio/group из users источника."""
    q = text(
        """
        SELECT ui.id AS identity_id,
               ui.user_id AS source_user_id,
               ui.external_id,
               ui.created_at,
               ui.last_seen_at,
               u.full_name,
               u.fio_norm,
               u.group_name
        FROM user_identities ui
        JOIN users u ON u.id = ui.user_id
        WHERE ui.provider = 'max'
        ORDER BY ui.id
        """
    )
    rows = (await session.execute(q)).mappings().all()
    return [dict(r) for r in rows]


async def _find_target_user(
    session: AsyncSession,
    *,
    fio_norm: str,
    group_name: str,
    source_user_id: int,
) -> tuple[User | None, str]:
    """Ищет пользователя в target. Возвращает (user, reason_if_none)."""
    want_fio = _fold(fio_norm)
    want_group = (group_name or "").strip()

    # 1) primary: (fio_norm, group_name) с fold ё/е
    candidates = (
        await session.execute(select(User).where(User.group_name == want_group))
    ).scalars().all()
    by_fio = [u for u in candidates if _fold(u.fio_norm or u.full_name) == want_fio]
    if len(by_fio) == 1:
        return by_fio[0], ""
    if len(by_fio) > 1:
        return None, f"ambiguous fio+group ({len(by_fio)} users)"

    # 2) secondary: тот же user_id — только если ФИО/группа совпали
    by_id = (
        await session.execute(select(User).where(User.id == source_user_id))
    ).scalars().first()
    if by_id is not None:
        if _fold(by_id.fio_norm or by_id.full_name) == want_fio and (by_id.group_name or "").strip() == want_group:
            return by_id, ""
        return None, (
            f"source user_id={source_user_id} exists in target but fio/group mismatch "
            f"(target={by_id.fio_norm!r}/{by_id.group_name!r})"
        )

    return None, "no target user with same fio_norm+group_name"


async def merge(*, source_url: str, target_url: str, apply: bool, log_path: Path | None) -> MergeStats:
    stats = MergeStats()
    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    src_eng = create_async_engine(_norm_url(source_url), **_engine_kwargs(source_url))
    tgt_eng = create_async_engine(_norm_url(target_url), **_engine_kwargs(target_url))
    SrcSession = async_sessionmaker(src_eng, expire_on_commit=False, class_=AsyncSession)
    TgtSession = async_sessionmaker(tgt_eng, expire_on_commit=False, class_=AsyncSession)

    mode = "APPLY" if apply else "DRY-RUN"
    log(f"=== merge_max_identities [{mode}] ===")
    log(f"source: …@{_norm_url(source_url).split('@')[-1]}")
    log(f"target: …@{_norm_url(target_url).split('@')[-1]}")

    async with SrcSession() as src, TgtSession() as tgt:
        rows = await _load_source_rows(src)
        stats.source_rows = len(rows)
        log(f"source max identities: {stats.source_rows}")

        for row in rows:
            ext = str(row["external_id"])
            fio = row.get("fio_norm") or row.get("full_name") or ""
            group = row.get("group_name") or ""
            sid = int(row["source_user_id"])

            target_user, why = await _find_target_user(
                tgt, fio_norm=fio, group_name=group, source_user_id=sid
            )
            if target_user is None:
                if "mismatch" in why:
                    stats.skipped_fio_mismatch += 1
                else:
                    stats.skipped_no_match += 1
                log(f"SKIP match  external_id={ext} source_user_id={sid} fio={fio!r} group={group!r}: {why}")
                continue

            # Уже есть?
            existing_ext = (
                await tgt.execute(
                    select(UserIdentity).where(
                        UserIdentity.provider == "max",
                        UserIdentity.external_id == ext,
                    )
                )
            ).scalars().first()
            if existing_ext is not None:
                stats.skipped_uq_external += 1
                log(
                    f"SKIP uq(provider,external_id) external_id={ext} "
                    f"already → user_id={existing_ext.user_id} (wanted {target_user.id})"
                )
                continue

            existing_user = (
                await tgt.execute(
                    select(UserIdentity).where(
                        UserIdentity.provider == "max",
                        UserIdentity.user_id == target_user.id,
                    )
                )
            ).scalars().first()
            if existing_user is not None:
                stats.skipped_uq_user += 1
                log(
                    f"SKIP uq(user_id,provider) user_id={target_user.id} "
                    f"already linked external_id={existing_user.external_id} (wanted {ext})"
                )
                continue

            stats.would_insert += 1
            preview = (
                f"INSERT max external_id={ext} → target_user_id={target_user.id} "
                f"({target_user.fio_norm!r} / {target_user.group_name!r}) "
                f"[source_user_id={sid}]"
            )
            if not apply:
                log(f"DRY  {preview}")
                continue

            # per-row savepoint: IntegrityError не валит всю транзакцию
            async with tgt.begin_nested():
                try:
                    ident = UserIdentity(
                        user_id=target_user.id,
                        provider="max",
                        external_id=ext,
                        created_at=row.get("created_at") or datetime.utcnow(),
                        last_seen_at=row.get("last_seen_at"),
                    )
                    tgt.add(ident)
                    await tgt.flush()
                    stats.inserted += 1
                    log(f"OK   {preview}")
                except IntegrityError as e:
                    msg = str(getattr(e, "orig", e)).lower()
                    if "uq_identity_provider_external" in msg or (
                        "provider" in msg and "external" in msg
                    ):
                        stats.skipped_uq_external += 1
                        log(f"SKIP race uq(provider,external_id) external_id={ext}: {e}")
                    elif "uq_identity_user_provider" in msg or (
                        "user_id" in msg and "provider" in msg
                    ):
                        stats.skipped_uq_user += 1
                        log(f"SKIP race uq(user_id,provider) user_id={target_user.id}: {e}")
                    else:
                        stats.skipped_other += 1
                        log(f"SKIP IntegrityError external_id={ext}: {e}")

        if apply:
            await tgt.commit()
        else:
            await tgt.rollback()

    await src_eng.dispose()
    await tgt_eng.dispose()

    log("--- summary ---")
    log(f"source_rows={stats.source_rows}")
    log(f"would_insert={stats.would_insert}")
    if apply:
        log(f"inserted={stats.inserted}")
    log(f"skipped_no_match={stats.skipped_no_match}")
    log(f"skipped_fio_mismatch={stats.skipped_fio_mismatch}")
    log(f"skipped_uq_external={stats.skipped_uq_external}")
    log(f"skipped_uq_user={stats.skipped_uq_user}")
    log(f"skipped_other={stats.skipped_other}")

    if log_path:
        log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        print(f"log written: {log_path}")

    return stats


def main() -> int:
    p = argparse.ArgumentParser(description="Merge MAX user_identities into target DB")
    p.add_argument("--source", default=os.getenv("SOURCE_DATABASE_URL", ""), help="URL БД старого MAX")
    p.add_argument("--target", default=os.getenv("TARGET_DATABASE_URL") or os.getenv("DATABASE_URL", ""), help="URL целевой NL БД")
    p.add_argument("--apply", action="store_true", help="Записать (без флага — dry-run)")
    p.add_argument("--dry-run", action="store_true", help="Явный dry-run (по умолчанию и так)")
    p.add_argument("--log", default="", help="Путь к файлу лога")
    args = p.parse_args()

    if not args.source or not args.target:
        print("Нужны --source и --target (или SOURCE_DATABASE_URL / TARGET_DATABASE_URL).", file=sys.stderr)
        return 2
    if args.apply and args.dry_run:
        print("Укажите либо --apply, либо --dry-run, не оба.", file=sys.stderr)
        return 2

    apply = bool(args.apply) and not args.dry_run
    log_path = Path(args.log) if args.log else None
    asyncio.run(merge(source_url=args.source, target_url=args.target, apply=apply, log_path=log_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
