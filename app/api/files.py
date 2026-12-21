"""Раздача локальных / S3 файлов по auth + group scope.

Файл прикола и VIP-материал не отдаются по голому номеру: id сквозные, перебор
обходил бы проверки /api/prank/{id}/media и is_vip_only у методички.

Публичных pre-signed VIP URL в S3 нет — только этот RBAC-эндпоинт.
"""
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_

from app.core.database import get_db
from app.core.features import vip_access
from app.core.security import get_current_user, verify_group_access
from app.models.models import User, StoredFile, SubjectMaterial, Prank
from app.services.file_store import content_available, open_for_response

router = APIRouter(prefix="/api/files", tags=["Files"])


def _material_references(material: SubjectMaterial, file_id: int) -> bool:
    if material.storage_file_id == file_id:
        return True
    try:
        items = json.loads(material.files or "[]")
    except Exception:
        return False
    if not isinstance(items, list):
        return False
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = item.get("storage_id", item.get("storage_file_id"))
        try:
            if int(raw) == file_id:
                return True
        except (TypeError, ValueError):
            continue
    return False


@router.get("/{file_id}")
async def download_stored_file(
    file_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(select(StoredFile).where(StoredFile.id == file_id))).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Файл не найден")

    # Прикол смотрит только цель и только через /api/prank/{id}/media.
    prank = (await db.execute(select(Prank.id).where(Prank.storage_file_id == row.id))).first()
    if prank:
        raise HTTPException(status_code=404, detail="Файл не найден")

    if not verify_group_access(user, row.group_name):
        raise HTTPException(status_code=403, detail="Нет доступа к файлу")

    vip_rows = (await db.execute(
        select(SubjectMaterial).where(
            SubjectMaterial.is_vip_only.is_(True),
            or_(
                SubjectMaterial.storage_file_id == row.id,
                SubjectMaterial.files.contains(str(row.id)),
            ),
        )
    )).scalars().all()
    if any(_material_references(m, row.id) for m in vip_rows):
        if not await vip_access(db, user):
            raise HTTPException(status_code=403, detail="Материал доступен только VIP")

    if not content_available(row):
        raise HTTPException(status_code=404, detail="Файл отсутствует в хранилище")

    media = row.mime or "application/octet-stream"
    filename = row.original_name or "file"

    try:
        kind, path, iterator = await open_for_response(row)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Файл отсутствует в хранилище")

    if kind == "local" and path is not None:
        inline = (media or "").startswith("application/pdf") or filename.lower().endswith(".pdf")
        return FileResponse(
            path,
            media_type=media if not inline else "application/pdf",
            filename=filename,
            content_disposition_type="inline" if inline else "attachment",
        )

    # Sync-итератор S3: Starlette крутит его в threadpool.
    assert iterator is not None
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(iterator, media_type=media, headers=headers)
