import smtplib
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.config import Settings
from backend.database import Database
from backend.dispatcher.agents import (
    BatchCategorizationResult,
    ExpenseAgents,
    NarrativeResult,
    ReceiptCategoryAssignment,
)
from backend.dispatcher.excel import parse_recipients_excel
from backend.dispatcher.graph import DispatcherService
from backend.errors import AppError
from backend.main import create_app


def _make_excel(rows: list[list[str | None]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _FakeStructuredLLM:
    def __init__(self, output):
        self.output = output

    def invoke(self, prompt):
        return self.output


class _FakeLLM:
    def with_structured_output(self, schema):
        if schema is BatchCategorizationResult:
            return _FakeStructuredLLM(
                BatchCategorizationResult(
                    assignments=[
                        ReceiptCategoryAssignment(
                            receipt_id=1,
                            category="Meals & Dining",
                            rationale="Coffee and sandwich purchase.",
                        ),
                        ReceiptCategoryAssignment(
                            receipt_id=2,
                            category="Travel & Transport",
                            rationale="Taxi fare.",
                        ),
                    ]
                )
            )
        if schema is NarrativeResult:
            return _FakeStructuredLLM(
                NarrativeResult(
                    subject="Weekly Expense Summary",
                    executive_summary="Two validated receipts across Meals and Travel.",
                )
            )
        raise AssertionError(f"Unexpected schema: {schema}")


def test_parse_recipients_excel_valid_and_invalid():
    xlsx = _make_excel(
        [
            ["Name", "Email", "Department"],
            ["Alice", "alice@example.com", "Finance"],
            ["Bob", "not-an-email", "Ops"],
            ["Alice Dup", "ALICE@example.com", "Finance"],
            ["No Email", None, "HR"],
        ]
    )
    parsed = parse_recipients_excel(xlsx, "recipients.xlsx")
    assert len(parsed["valid"]) == 1
    assert parsed["valid"][0]["email"] == "alice@example.com"
    assert len(parsed["invalid"]) == 3


@pytest.mark.parametrize(
    "filename,data,status",
    [
        ("list.csv", b"email\na@b.com", 415),
        ("empty.xlsx", b"", 400),
        ("bad.xlsx", b"not-a-zip", 400),
    ],
)
def test_parse_recipients_excel_rejects_bad_files(filename, data, status):
    with pytest.raises(AppError) as exc:
        parse_recipients_excel(data, filename)
    assert exc.value.status_code == status


def test_parse_recipients_excel_requires_email_column():
    xlsx = _make_excel([["Name", "Department"], ["Alice", "Finance"]])
    with pytest.raises(AppError) as exc:
        parse_recipients_excel(xlsx, "recipients.xlsx")
    assert exc.value.code == "missing_email_column"


def test_agent1_and_agent2_separate_currencies_and_escape_html(tmp_path, receipt):
    db = Database(tmp_path / "receipts.db")
    db.initialize()
    r1 = db.save("cafe.png", receipt.model_copy(update={"merchant_name": "<script>alert(1)</script>"}))
    usd_receipt = receipt.model_copy(
        update={
            "merchant_name": "City Cab",
            "currency": "USD",
        }
    )
    r2 = db.save("cab.png", usd_receipt)
    agents = ExpenseAgents(Settings(database_path=tmp_path / "receipts.db"), llm=_FakeLLM())
    analysis = agents.analyze_expenses([r1, r2])
    assert analysis["totals_by_currency"] == {"INR": "315.00", "USD": "315.00"}
    report = agents.generate_report(analysis)
    assert "<script>" not in report["report_html"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report["report_html"]


def test_langgraph_hitl_approve_and_review_flows(tmp_path, receipt, image_bytes):
    settings = Settings(
        database_path=tmp_path / "receipts.db",
        smtp_username="bot@example.com",
        smtp_password="secret",
        dispatch_dry_run=False,
    )
    db = Database(settings.database_path)
    db.initialize()
    extractor = MagicMock()
    extractor.extract.return_value = receipt
    agents = ExpenseAgents(settings, llm=_FakeLLM())
    dispatcher = DispatcherService(settings, db, agents=agents)

    xlsx = _make_excel(
        [
            ["Name", "Email", "Department"],
            ["Alice", "alice@example.com", "Finance"],
            ["Bob", "bob@example.com", "Audit"],
        ]
    )

    with TestClient(create_app(settings, extractor, dispatcher=dispatcher)) as client:
        upload_resp = client.post("/upload", files={"file": ("cafe.png", image_bytes, "image/png")})
        assert upload_resp.status_code == 201
        rec_id = upload_resp.json()["id"]

        # 1) Start & reject -> Review (0 emails sent)
        start_reject = client.post(
            "/dispatch/start",
            files={"file": ("recipients.xlsx", xlsx)},
            data={"receipt_ids": str(rec_id), "dry_run": "true"},
        )
        assert start_reject.status_code == 201
        run1 = start_reject.json()
        assert run1["status"] == "pending_approval"
        assert run1["log_counts"] == {"sent": 0, "failed": 0, "pending": 2}

        reject_resp = client.post(
            f"/dispatch/{run1['id']}/decision",
            json={"approved": False, "note": "Verify tip first."},
        )
        assert reject_resp.status_code == 200
        assert reject_resp.json()["status"] == "review"
        assert reject_resp.json()["reviewer_note"] == "Verify tip first."
        assert reject_resp.json()["log_counts"] == {"sent": 0, "failed": 0, "pending": 2}

        # Re-deciding an already-decided run returns 409
        dup_resp = client.post(f"/dispatch/{run1['id']}/decision", json={"approved": True})
        assert dup_resp.status_code == 409

        # 2) Start & approve with live SMTP mocked (1 sent, 1 failed -> partial_failure)
        start_approve = client.post(
            "/dispatch/start",
            files={"file": ("recipients.xlsx", xlsx)},
            data={"receipt_ids": str(rec_id), "dry_run": "false"},
        )
        assert start_approve.status_code == 201
        run2_id = start_approve.json()["id"]

        smtp_instance = MagicMock()
        smtp_instance.__enter__.return_value = smtp_instance
        smtp_instance.send_message.side_effect = [None, smtplib.SMTPException("mailbox full")]
        with patch("backend.dispatcher.mailer.smtplib.SMTP", return_value=smtp_instance):
            approve_resp = client.post(
                f"/dispatch/{run2_id}/decision",
                json={"approved": True, "note": "Looks good."},
            )
        assert approve_resp.status_code == 200
        body = approve_resp.json()
        assert body["status"] == "partial_failure"
        assert body["log_counts"] == {"sent": 1, "failed": 1, "pending": 0}

    # 3) Verify persistence after backend restart
    with TestClient(create_app(settings, extractor, dispatcher=dispatcher)) as restarted:
        runs = restarted.get("/dispatch/runs").json()
        assert len(runs) == 2
        fetched = restarted.get(f"/dispatch/runs/{run2_id}").json()
        assert fetched["status"] == "partial_failure"
        assert [entry["status"] for entry in fetched["execution_logs"]] == ["sent", "failed"]
