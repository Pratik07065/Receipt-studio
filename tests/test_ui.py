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
