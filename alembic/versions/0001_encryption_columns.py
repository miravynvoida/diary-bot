"""Additive encryption columns (dual-read). Does not wipe plaintext.

Revision ID: 0001_encryption
Revises:
Create Date: 2026-03-26

Сосуществует с `_COLUMN_MIGRATIONS` в app/core/database.py: те же колонки
добавляются при старте, если Alembic ещё не гоняли. Эта ревизия — канон для
индексов и будущих шагов (backfill / drop plaintext — отдельные ревизии).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_encryption"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table: str, column: str) -> bool:
    if table not in inspector.get_table_names():
        return False
    return column in {c["name"] for c in inspector.get_columns(table)}


def _has_index(inspector, table: str, name: str) -> bool:
    if table not in inspector.get_table_names():
        return False
    return name in {ix["name"] for ix in inspector.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    cols = [
        ("users", "fio_enc", sa.Text(), None),
        ("users", "fio_hash", sa.String(64), None),
        ("users", "login_code_hash", sa.String(64), None),
        ("attendance", "reason_enc", sa.Text(), None),
        ("tickets", "subject_enc", sa.Text(), None),
        ("ticket_replies", "text_enc", sa.Text(), None),
    ]
    for table, column, coltype, _ in cols:
        if not _has_column(insp, table, column):
            op.add_column(table, sa.Column(column, coltype, nullable=True))

    # blind-index helpers (exact match); не уникальные — коллизии HMAC крайне редки, тёзки живут в разных группах
    if not _has_index(insp, "users", "ix_users_fio_hash"):
        op.create_index("ix_users_fio_hash", "users", ["fio_hash"], unique=False)
    if not _has_index(insp, "users", "ix_users_login_code_hash"):
        op.create_index("ix_users_login_code_hash", "users", ["login_code_hash"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if _has_index(insp, "users", "ix_users_login_code_hash"):
        op.drop_index("ix_users_login_code_hash", table_name="users")
    if _has_index(insp, "users", "ix_users_fio_hash"):
        op.drop_index("ix_users_fio_hash", table_name="users")
    for table, column in (
        ("ticket_replies", "text_enc"),
        ("tickets", "subject_enc"),
        ("attendance", "reason_enc"),
        ("users", "login_code_hash"),
        ("users", "fio_hash"),
        ("users", "fio_enc"),
    ):
        if _has_column(insp, table, column):
            op.drop_column(table, column)
