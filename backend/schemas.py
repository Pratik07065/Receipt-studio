"""The extraction contract, shared by Gemini, validation, and API documentation."""

from datetime import date as Date
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Money = Annotated[Decimal, Field(allow_inf_nan=False, max_digits=14, decimal_places=4)]


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=300)
    price: Money | None = Field(
        description="Printed line total, not unit price; null if unreadable."
    )


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_type: Literal["receipt", "not_receipt", "multiple_receipts"]
    merchant_name: str | None = Field(max_length=300)
    date: Date | None = Field(description="YYYY-MM-DD only when unambiguous; otherwise null.")
    line_items: list[LineItem] = Field(max_length=300)
    total_amount: Money | None
    tax: Money | None
    tip: Money | None
    currency: str | None = Field(
        description="ISO currency code only when identifiable.", max_length=3
    )
    warnings: list[str] = Field(max_length=20)

    @field_validator("merchant_name")
    @classmethod
    def empty_merchant_is_missing(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) != 3 or not value.isascii() or not value.isalpha():
            raise ValueError("Currency must be a three-letter code or null.")
        return value.upper()

    @field_validator("warnings")
    @classmethod
    def bound_warnings(cls, values: list[str]) -> list[str]:
        if any(len(value) > 500 for value in values):
            raise ValueError("Warning is too long.")
        return list(dict.fromkeys(value.strip() for value in values if value.strip()))


class ReceiptRecord(BaseModel):
    id: int
    filename: str
    merchant_name: str | None
    date: Date | None
    total_amount: Money | None
    extracted_json: Receipt
    created_at: datetime


def check_consistency(receipt: Receipt) -> Receipt:
    """Flag possible issues without overwriting model-extracted values."""
    notes = list(receipt.warnings)
    for field, label in (
        ("merchant_name", "Merchant"),
        ("date", "Date"),
        ("total_amount", "Total"),
    ):
        if getattr(receipt, field) is None:
            notes.append(f"{label} could not be read confidently; review the original receipt.")
    if not receipt.line_items:
        notes.append("No line items were identified.")
    elif any(item.price is None for item in receipt.line_items):
        notes.append("Some line-item prices could not be read.")
    elif receipt.total_amount is not None:
        subtotal = sum(
            (item.price for item in receipt.line_items if item.price is not None), Decimal("0")
        )
        # Tax may already be included in line prices. Accept either interpretation.
        candidates = {
            subtotal,
            subtotal + (receipt.tax or Decimal("0")),
            subtotal + (receipt.tip or Decimal("0")),
            subtotal + (receipt.tax or Decimal("0")) + (receipt.tip or Decimal("0")),
        }
        if not any(abs(value - receipt.total_amount) <= Decimal("0.02") for value in candidates):
            notes.append(
                "Line items, tax and tip do not reconcile with the total. "
                "Check discounts, fees, rounding, or missing items."
            )
    return receipt.model_copy(update={"warnings": list(dict.fromkeys(notes))[-20:]})
