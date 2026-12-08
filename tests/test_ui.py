from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from frontend.api import APIError

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_upload_and_reruns_do_not_repeat_inference(receipt, image_bytes):
    record = {
        "id": 1,
        "filename": "cafe.png",
        "merchant_name": receipt.merchant_name,
        "date": "2026-12-08",
        "total_amount": "315.00",
        "created_at": "2026-12-08T10:00:00+00:00",
        "extracted_json": receipt.model_dump(mode="json"),
    }
    with (
        patch("frontend.api.get_receipts", return_value=[record]),
        patch("frontend.api.upload_receipt", return_value=record) as upload,
    ):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        assert not app.exception
        assert app.button(key="extract_receipt").disabled
        app.file_uploader(key="receipt_file").upload("cafe.png", image_bytes).run()
        assert not app.exception
        upload.assert_not_called()
        app.button(key="extract_receipt").click().run()
        assert not app.exception
        assert app.button(key="extract_receipt").disabled
        assert app.session_state["latest_receipt"]["id"] == 1
        app.button(key="refresh_history").click().run()
        app.run()
        assert not app.exception
        upload.assert_called_once()


def test_backend_unavailable_shows_error():
    with patch("frontend.api.get_receipts", side_effect=APIError("Service unavailable.")):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        assert not app.exception
        assert any("Service unavailable" in alert.value for alert in app.error)


def test_failed_upload_can_be_retried(image_bytes):
    with (
        patch("frontend.api.get_receipts", return_value=[]),
        patch("frontend.api.upload_receipt", side_effect=APIError("Quota exhausted.")),
    ):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        app.file_uploader(key="receipt_file").upload("test.png", image_bytes).run()
        app.button(key="extract_receipt").click().run()
        assert not app.exception
        assert not app.button(key="extract_receipt").disabled
        assert any("Quota exhausted" in alert.value for alert in app.error)


def test_expense_dispatcher_ui_flow(receipt):
    record = {
        "id": 1,
        "filename": "cafe.png",
        "merchant_name": receipt.merchant_name,
        "date": "2026-12-08",
        "total_amount": "315.00",
        "created_at": "2026-12-08T10:00:00+00:00",
        "extracted_json": receipt.model_dump(mode="json"),
    }
    pending_run = {
        "id": 10,
        "thread_id": "abc",
        "status": "pending_approval",
        "dry_run": True,
        "receipt_ids": [1],
        "analysis": {
            "receipt_count": 1,
            "categorized_items": [
                {
                    "receipt_id": 1,
                    "filename": "cafe.png",
                    "merchant_name": "Corner Cafe",
                    "date": "2026-12-08",
                    "currency": "INR",
                    "total_amount": "315.00",
                    "category": "Meals & Dining",
                    "rationale": "Cafe meal.",
                }
            ],
            "totals_by_currency": {"INR": "315.00"},
            "validation_flags": [],
        },
        "report_subject": "Expense Summary",
        "report_markdown": "## Expense Summary",
        "recipients": {
            "valid": [
                {
                    "row_number": 2,
                    "name": "Alice",
                    "email": "alice@example.com",
                    "department": "Finance",
                }
            ],
            "invalid": [],
        },
        "reviewer_note": None,
        "updated_at": "2026-12-08T10:05:00+00:00",
        "log_counts": {"sent": 0, "failed": 0, "pending": 1},
        "execution_logs": [
            {
                "recipient_name": "Alice",
                "recipient_email": "alice@example.com",
                "department": "Finance",
                "status": "pending",
                "error_message": None,
                "logged_at": "2026-12-08T10:05:00+00:00",
            }
        ],
    }
    sent_run = {
        **pending_run,
        "status": "sent",
        "log_counts": {"sent": 1, "failed": 0, "pending": 0},
        "execution_logs": [{**pending_run["execution_logs"][0], "status": "sent"}],
    }
    with (
        patch("frontend.api.get_receipts", return_value=[record]),
        patch("frontend.api.start_dispatch", return_value=pending_run) as start_mock,
        patch("frontend.api.decide_dispatch", return_value=sent_run) as decide_mock,
    ):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        app.file_uploader(key="recipients_excel").upload("recipients.xlsx", b"PK\x03\x04test").run()
        app.button(key="start_dispatch").click().run()
        assert not app.exception
        start_mock.assert_called_once()
        assert app.session_state["active_dispatch_run"]["status"] == "pending_approval"

        app.button(key="approve_dispatch_10").click().run()
        assert not app.exception
        decide_mock.assert_called_once_with(10, True, "")
        assert app.session_state["active_dispatch_run"]["status"] == "sent"
