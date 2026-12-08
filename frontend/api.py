"""HTTP client. This module never calls Gemini or opens the database."""

import os
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
READ_TIMEOUT = max(1, int(os.getenv("GEMINI_TIMEOUT_SECONDS", "40"))) * 2 + 30


class APIError(Exception):
    pass


def request(method: str, path: str, **kwargs):
    read_timeout = READ_TIMEOUT if path in {"/upload", "/dispatch/start"} else 20
    try:
        response = requests.request(
            method,
            f"{BACKEND_URL}{path}",
            timeout=(5, read_timeout),
            **kwargs,
        )
    except requests.Timeout:
        raise APIError(
            "The request timed out. Refresh receipt history before retrying; "
            "processing may have finished on the server."
        ) from None
    except requests.ConnectionError:
        raise APIError(
            "The receipt service is unavailable. Start the backend and try again."
        ) from None
    except requests.RequestException:
        raise APIError("Could not contact the receipt service. Please try again.") from None
    try:
        payload = response.json()
    except ValueError:
        raise APIError("The receipt service returned an unexpected response.") from None
    if not response.ok:
        detail = payload.get("detail", {}) if isinstance(payload, dict) else {}
        message = detail.get("message") if isinstance(detail, dict) else None
        raise APIError(message or "The receipt request could not be completed.")
    return payload


def upload_receipt(filename: str, data: bytes, mime_type: str):
    return request("POST", "/upload", files={"file": (filename, data, mime_type)})


def get_receipts(offset: int = 0):
    return request("GET", "/receipts", params={"limit": 100, "offset": offset})


def start_dispatch(filename: str, data: bytes, receipt_ids: list[int], dry_run: bool):
    return request(
        "POST",
        "/dispatch/start",
        files={
            "file": (
                filename,
                data,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        data={
            "receipt_ids": ",".join(str(item) for item in receipt_ids),
            "dry_run": "true" if dry_run else "false",
        },
    )


def decide_dispatch(run_id: int, approved: bool, note: str | None = None):
    return request(
        "POST",
        f"/dispatch/{run_id}/decision",
        json={"approved": approved, "note": note or None},
    )


def get_dispatch_runs(offset: int = 0):
    return request("GET", "/dispatch/runs", params={"limit": 50, "offset": offset})
