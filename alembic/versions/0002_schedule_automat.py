"""Room-change column, automat flags, per-group automat criteria.

Revision ID: 0002_schedule_automat
Revises: 0001_encryption
Create Date: 2026-12-21

Сосуществует с `_COLUMN_MIGRATIONS` и `create_all` в app/core/database.py.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_schedule_automat"
down_revision: Union[str, None] = "0001_encryption"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table: str, column: str) -> bool:
    if table not in inspector.get_table_names():
        return False
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "schedules" in tables and not _has_column(insp, "schedules", "previous_room"):
        op.add_column("schedules", sa.Column("previous_room", sa.String(length=30), nullable=True))
    if "subject_requirements" in tables and not _has_column(insp, "subject_requirements", "automat_enabled"):
        op.add_column(
            "subject_requirements",
            sa.Column("automat_enabled", sa.Boolean(), server_default=sa.true(), nullable=True),
        )
    if "subject_group_requirements" not in tables:
        op.create_table(
            "subject_group_requirements",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subjects.id"), nullable=False),
            sa.Column("group_name", sa.String(length=20), nullable=False),
            sa.Column("min_grade", sa.Float(), nullable=False, server_default="4"),
            sa.Column("min_attendance", sa.Integer(), nullable=False, server_default="50"),
            sa.Column("conditions_text", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("automat_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint("subject_id", "group_name", name="uq_subject_group_requirement"),
        )
        op.create_index("ix_subject_group_requirements_subject_id", "subject_group_requirements", ["subject_id"])
        op.create_index("ix_subject_group_requirements_group_name", "subject_group_requirements", ["group_name"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "subject_group_requirements" in tables:
        op.drop_table("subject_group_requirements")
    if "subject_requirements" in tables and _has_column(insp, "subject_requirements", "automat_enabled"):
        op.drop_column("subject_requirements", "automat_enabled")
    if "schedules" in tables and _has_column(insp, "schedules", "previous_room"):
        op.drop_column("schedules", "previous_room")
