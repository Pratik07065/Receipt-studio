"""Parse and validate recipient spreadsheets (.xlsx) for expense dispatch."""

import re
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from backend.errors import AppError

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EXCEL_BYTES = 5 * 1024 * 1024
MAX_ROWS = 500


def _normalize_header(value: Any) -> str:
    return str(value or "").strip().lower().replace("_", " ").replace("-", " ")


def _find_column(headers: list[str], candidates: set[str]) -> int | None:
    for index, header in enumerate(headers):
        if header in candidates:
            return index
    return None


def parse_recipients_excel(data: bytes, filename: str = "recipients.xlsx") -> dict[str, Any]:
    """Read recipient rows from an .xlsx workbook and separate valid vs. invalid emails."""
    if not filename.lower().endswith(".xlsx"):
        raise AppError(415, "unsupported_recipients_file", "Upload an .xlsx recipients spreadsheet.")
    if not data:
        raise AppError(400, "empty_recipients_file", "The recipients Excel file is empty.")
    if len(data) > MAX_EXCEL_BYTES:
        raise AppError(413, "recipients_file_too_large", "Excel file must be 5 MB or smaller.")
    if not data.startswith(b"PK"):
        raise AppError(400, "invalid_excel", "The file is not a valid .xlsx workbook.")

    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError, KeyError):
        raise AppError(
            400, "invalid_excel", "The Excel workbook is damaged or cannot be opened."
        ) from None

    try:
        sheet = workbook.active
        if sheet is None:
            raise AppError(400, "empty_recipients_file", "The Excel workbook has no worksheet.")
        rows = list(sheet.iter_rows(values_only=True, max_row=MAX_ROWS + 1))
    finally:
        workbook.close()

    if not rows:
        raise AppError(400, "empty_recipients_file", "The Excel worksheet is empty.")

    headers = [_normalize_header(cell) for cell in rows[0]]
    email_col = _find_column(headers, {"email", "e mail", "email address", "recipient email"})
    if email_col is None:
        raise AppError(
            400,
            "missing_email_column",
            "Excel header row must include an 'email' column.",
        )
    name_col = _find_column(headers, {"name", "full name", "recipient", "recipient name"})
    dept_col = _find_column(headers, {"department", "team", "role"})

    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    seen_emails: set[str] = set()

    for row_number, row in enumerate(rows[1:], start=2):
        if row is None or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        raw_email = str(row[email_col]).strip() if email_col < len(row) and row[email_col] else ""
        name = str(row[name_col]).strip() if name_col is not None and name_col < len(row) and row[name_col] else ""
        dept = str(row[dept_col]).strip() if dept_col is not None and dept_col < len(row) and row[dept_col] else ""

        if not raw_email:
            invalid.append({"row_number": row_number, "email": "", "reason": "Missing email address"})
            continue
        if not EMAIL_PATTERN.match(raw_email):
            invalid.append(
                {"row_number": row_number, "email": raw_email, "reason": "Invalid email format"}
            )
            continue
        normalized = raw_email.lower()
        if normalized in seen_emails:
            invalid.append(
                {"row_number": row_number, "email": raw_email, "reason": "Duplicate email"}
            )
            continue
        seen_emails.add(normalized)
        valid.append(
            {
                "row_number": row_number,
                "name": name or raw_email.split("@")[0],
                "email": raw_email,
                "department": dept or "General",
            }
        )

    return {"valid": valid, "invalid": invalid}

