"""SQLite persistence. Amounts use text to preserve exact decimal values."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
            connection.execute("""
                CREATE TABLE IF NOT EXISTS dispatch_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL,
                    receipt_ids_json TEXT NOT NULL,
                    analysis_json TEXT,
                    report_subject TEXT,
                    report_markdown TEXT,
                    report_html TEXT,
                    recipients_json TEXT,
                    reviewer_note TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS execution_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    recipient_name TEXT,
                    recipient_email TEXT NOT NULL,
                    department TEXT,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    logged_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES dispatch_runs(id)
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

    def get_receipts_by_ids(self, receipt_ids: list[int] | None = None) -> list[ReceiptRecord]:
        if receipt_ids is not None and not receipt_ids:
            return []
        with self.connection() as connection:
            if receipt_ids is None:
                rows = connection.execute(
                    "SELECT * FROM receipts ORDER BY id DESC"
                ).fetchall()
            else:
                placeholders = ",".join("?" for _ in receipt_ids)
                rows = connection.execute(
                    f"SELECT * FROM receipts WHERE id IN ({placeholders}) ORDER BY id DESC",
                    tuple(receipt_ids),
                ).fetchall()
        return [self.record(row) for row in rows]

    def create_dispatch_run(
        self,
        thread_id: str,
        status: str,
        dry_run: bool,
        receipt_ids: list[int],
        analysis: dict[str, Any],
        report_subject: str,
        report_markdown: str,
        report_html: str,
        recipients: dict[str, Any],
    ) -> int:
        now = datetime.now(UTC).isoformat()
        with self.connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO dispatch_runs (
                    thread_id, status, dry_run, receipt_ids_json, analysis_json,
                    report_subject, report_markdown, report_html, recipients_json,
                    reviewer_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    thread_id,
                    status,
                    1 if dry_run else 0,
                    json.dumps(receipt_ids),
                    json.dumps(analysis),
                    report_subject,
                    report_markdown,
                    report_html,
                    json.dumps(recipients),
                    now,
                    now,
                ),
            )
            assert cursor.lastrowid is not None
            return int(cursor.lastrowid)

    def update_dispatch_run(
        self, run_id: int, status: str, reviewer_note: str | None = None
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self.connection() as connection:
            connection.execute(
                """
                UPDATE dispatch_runs
                SET status = ?, reviewer_note = COALESCE(?, reviewer_note), updated_at = ?
                WHERE id = ?
                """,
                (status, reviewer_note, now, run_id),
            )

    def replace_execution_logs(self, run_id: int, entries: list[dict[str, Any]]) -> None:
        with self.connection() as connection:
            connection.execute("DELETE FROM execution_logs WHERE run_id = ?", (run_id,))
            connection.executemany(
                """
                INSERT INTO execution_logs (
                    run_id, recipient_name, recipient_email, department,
                    status, error_message, logged_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        entry.get("recipient_name"),
                        entry["recipient_email"],
                        entry.get("department"),
                        entry["status"],
                        entry.get("error_message"),
                        entry["logged_at"],
                    )
                    for entry in entries
                ],
            )

    @staticmethod
    def _hydrate_run(row: sqlite3.Row, logs: list[sqlite3.Row]) -> dict[str, Any]:
        log_items = [dict(item) for item in logs]
        counts = {"sent": 0, "failed": 0, "pending": 0}
        for item in log_items:
            status = item["status"]
            if status in counts:
                counts[status] += 1
        return {
            "id": row["id"],
            "thread_id": row["thread_id"],
            "status": row["status"],
            "dry_run": bool(row["dry_run"]),
            "receipt_ids": json.loads(row["receipt_ids_json"]),
            "analysis": json.loads(row["analysis_json"]) if row["analysis_json"] else {},
            "report_subject": row["report_subject"] or "",
            "report_markdown": row["report_markdown"] or "",
            "report_html": row["report_html"] or "",
            "recipients": json.loads(row["recipients_json"]) if row["recipients_json"] else {},
            "reviewer_note": row["reviewer_note"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "log_counts": counts,
            "execution_logs": log_items,
        }

    def get_dispatch_run(self, run_id: int) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM dispatch_runs WHERE id = ?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            logs = connection.execute(
                "SELECT * FROM execution_logs WHERE run_id = ? ORDER BY id ASC", (run_id,)
            ).fetchall()
        return self._hydrate_run(row, logs)

    def list_dispatch_runs(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM dispatch_runs ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            if not rows:
                return []
            run_ids = [row["id"] for row in rows]
            placeholders = ",".join("?" for _ in run_ids)
            logs = connection.execute(
                f"SELECT * FROM execution_logs WHERE run_id IN ({placeholders}) ORDER BY id ASC",
                tuple(run_ids),
            ).fetchall()
        logs_by_run: dict[int, list[sqlite3.Row]] = {}
        for log in logs:
            logs_by_run.setdefault(log["run_id"], []).append(log)
        return [self._hydrate_run(row, logs_by_run.get(row["id"], [])) for row in rows]
