"""SQLite persistence. Amounts use text to preserve exact decimal values."""

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from backend.schemas import Receipt, ReceiptRecord


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS receipts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    merchant_name TEXT,
                    date TEXT,
                    total_amount TEXT,
                    extracted_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

    @staticmethod
    def record(row: sqlite3.Row) -> ReceiptRecord:
        data = dict(row)
        data["extracted_json"] = Receipt.model_validate_json(data["extracted_json"])
        return ReceiptRecord.model_validate(data)

    def save(self, filename: str, receipt: Receipt) -> ReceiptRecord:
        with self.connection() as connection:
            cursor = connection.execute(
                "INSERT INTO receipts "
                "(filename, merchant_name, date, total_amount, extracted_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    filename,
                    receipt.merchant_name,
                    receipt.date.isoformat() if receipt.date else None,
                    str(receipt.total_amount) if receipt.total_amount is not None else None,
                    receipt.model_dump_json(),
                    datetime.now(UTC).isoformat(),
                ),
            )
            row = connection.execute(
                "SELECT * FROM receipts WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return self.record(row)

    def list_receipts(self, limit: int = 100, offset: int = 0) -> list[ReceiptRecord]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM receipts ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
            ).fetchall()
        return [self.record(row) for row in rows]
