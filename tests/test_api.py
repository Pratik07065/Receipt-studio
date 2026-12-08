from dataclasses import replace
from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.config import Settings
from backend.errors import AppError
from backend.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(database_path=tmp_path / "receipts.db", max_upload_mb=1, max_pdf_pages=2)


def test_upload_history_and_restart(settings, receipt, image_bytes):
    extractor = Mock()
    extractor.extract.return_value = receipt
    with TestClient(create_app(settings, extractor)) as client:
        assert client.get("/receipts").json() == []
        for name in ["first.png", "../../second.png"]:
            response = client.post("/upload", files={"file": (name, image_bytes, "image/png")})
            assert response.status_code == 201
            assert response.json()["extracted_json"]["tip"] is None
            assert response.json()["total_amount"] == "315.00"
        assert response.json()["filename"] == "second.png"
        assert extractor.extract.call_count == 2
    with TestClient(create_app(settings, extractor)) as restarted:
        records = restarted.get("/receipts").json()
        assert [r["filename"] for r in records] == ["second.png", "first.png"]
        assert len(restarted.get("/receipts?limit=1&offset=1").json()) == 1
        assert restarted.get("/receipts?limit=0").status_code == 422


@pytest.mark.parametrize(
    "filename,data,status",
    [
        ("file.txt", b"receipt", 415),
        ("file.png", b"", 400),
        ("file.png", b"bad image", 400),
        ("file.pdf", b"%PDF-broken", 400),
        ("file.pdf", b"not a pdf", 400),
        ("file.png", b"x" * (1024 * 1024 + 1), 413),
    ],
)
def test_rejects_invalid_files_before_inference(settings, filename, data, status):
    extractor = Mock()
    with TestClient(create_app(settings, extractor)) as client:
        response = client.post("/upload", files={"file": (filename, data)})
        assert response.status_code == status
        assert response.json()["detail"]["message"]
        assert client.get("/receipts").json() == []
    extractor.extract.assert_not_called()


def test_extension_mismatch(settings, image_bytes):
    with TestClient(create_app(settings, Mock())) as client:
        response = client.post("/upload", files={"file": ("fake.jpg", image_bytes)})
        assert response.status_code == 400


def test_pdf_pages_and_jpeg(settings, receipt):
    extractor = Mock()
    extractor.extract.return_value = receipt
    pages = [Image.new("RGB", (100, 100), "white") for _ in range(3)]
    with TestClient(create_app(settings, extractor)) as client:
        for count, status in [(1, 201), (2, 201), (3, 400)]:
            buffer = BytesIO()
            pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:count])
            response = client.post("/upload", files={"file": ("receipt.pdf", buffer.getvalue())})
            assert response.status_code == status
        buffer = BytesIO()
        pages[0].save(buffer, format="JPEG")
        for extension in ["jpg", "jpeg"]:
            response = client.post(
                "/upload", files={"file": (f"receipt.{extension}", buffer.getvalue())}
            )
            assert response.status_code == 201


@pytest.mark.parametrize("kind", ["not_receipt", "multiple_receipts"])
def test_non_receipt_not_saved(settings, receipt, image_bytes, kind):
    extractor = Mock()
    extractor.extract.return_value = receipt.model_copy(update={"document_type": kind})
    with TestClient(create_app(settings, extractor)) as client:
        response = client.post("/upload", files={"file": ("receipt.png", image_bytes)})
        assert response.status_code == 422
        assert client.get("/receipts").json() == []


def test_provider_error_does_not_save(settings, image_bytes):
    extractor = Mock()
    extractor.extract.side_effect = AppError(429, "quota_exceeded", "Retry later.")
    with TestClient(create_app(settings, extractor)) as client:
        response = client.post("/upload", files={"file": ("receipt.png", image_bytes)})
        assert response.status_code == 429
        assert client.get("/receipts").json() == []


def test_missing_key_safe_error(settings, image_bytes):
    with TestClient(create_app(replace(settings, api_key=""))) as client:
        response = client.post("/upload", files={"file": ("receipt.png", image_bytes)})
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "missing_api_key"
