from io import BytesIO

import pytest
from PIL import Image

from backend.schemas import Receipt


@pytest.fixture
def image_bytes():
    buffer = BytesIO()
    Image.new("RGB", (200, 120), "white").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def receipt():
    return Receipt.model_validate(
        {
            "document_type": "receipt",
            "merchant_name": "Corner Cafe",
            "date": "2026-12-08",
            "line_items": [
                {"name": "Coffee", "price": "120.00"},
                {"name": "Sandwich", "price": "180.00"},
            ],
            "total_amount": "315.00",
            "tax": "15.00",
            "tip": None,
            "currency": "INR",
            "warnings": [],
        }
    )
