"""Критерии автомата: общие по предмету и отдельные для группы."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import SubjectGroupRequirement, SubjectRequirement

DEFAULT_MIN_GRADE = 4.0
DEFAULT_MIN_ATTENDANCE = 50


def _pack(row) -> dict:
    enabled = True if row is None else bool(getattr(row, "automat_enabled", True))
    return {
        "min_grade": row.min_grade if row else DEFAULT_MIN_GRADE,
        "min_attendance": row.min_attendance if row else DEFAULT_MIN_ATTENDANCE,
        "conditions_text": (row.conditions_text if row else "") or "",
        "automat_enabled": enabled,
    }


async def resolve_requirement(db: AsyncSession, subject_id: int, group_name: str | None) -> dict:
    if group_name:
        over = (
            await db.execute(
                select(SubjectGroupRequirement).where(
                    SubjectGroupRequirement.subject_id == subject_id,
                    SubjectGroupRequirement.group_name == group_name,
                )
            )
        ).scalar_one_or_none()
        if over:
            return _pack(over)
    base = (
        await db.execute(select(SubjectRequirement).where(SubjectRequirement.subject_id == subject_id))
    ).scalar_one_or_none()
    return _pack(base)


async def save_requirement(
    db: AsyncSession,
    *,
    subject_id: int,
    group_name: str | None,
    min_grade: float,
    min_attendance: int,
    conditions_text: str,
    automat_enabled: bool,
) -> None:
    if group_name:
        row = (
            await db.execute(
                select(SubjectGroupRequirement).where(
                    SubjectGroupRequirement.subject_id == subject_id,
                    SubjectGroupRequirement.group_name == group_name,
                )
            )
        ).scalar_one_or_none()
        if row:
            row.min_grade = min_grade
            row.min_attendance = min_attendance
            row.conditions_text = conditions_text
            row.automat_enabled = automat_enabled
        else:
            db.add(SubjectGroupRequirement(
                subject_id=subject_id,
                group_name=group_name,
                min_grade=min_grade,
                min_attendance=min_attendance,
                conditions_text=conditions_text,
                automat_enabled=automat_enabled,
            ))
        return

    row = (
        await db.execute(select(SubjectRequirement).where(SubjectRequirement.subject_id == subject_id))
    ).scalar_one_or_none()
    if row:
        row.min_grade = min_grade
        row.min_attendance = min_attendance
        row.conditions_text = conditions_text
        row.automat_enabled = automat_enabled
    else:
        db.add(SubjectRequirement(
            subject_id=subject_id,
            min_grade=min_grade,
            min_attendance=min_attendance,
            conditions_text=conditions_text,
            automat_enabled=automat_enabled,
        ))
