"""Сборка .xlsx с кодами входа: ФИО | Логин | Код."""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook

from app.core.login_gen import safe_excel_filename


def build_codes_xlsx(
    rows: list[dict],
    *,
    sheet_title: str | None = None,
    filename: str | None = None,
) -> tuple[bytes, str]:
    """rows: [{full_name|fullName, login, code}, ...] → (bytes, filename.xlsx)."""
    wb = Workbook()
    ws = wb.active
    title = (sheet_title or "Коды").strip()[:31] or "Коды"
    ws.title = title
    ws.append(["ФИО", "Логин", "Код входа"])
    for row in rows or []:
        fio = (row.get("full_name") or row.get("fullName") or "").strip()
        login = (row.get("login") or "").strip()
        code = (row.get("code") or "").strip()
        if fio or login or code:
            ws.append([fio, login, code])
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 14
    buf = BytesIO()
    wb.save(buf)
    fname = safe_excel_filename(filename or sheet_title or "codes")
    return buf.getvalue(), fname
