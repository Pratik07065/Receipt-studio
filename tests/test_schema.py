from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.schemas import Receipt, check_consistency


def test_missing_tax_and_tip_remain_null(receipt):
    changed = receipt.model_copy(update={"tax": None, "tip": None, "total_amount": Decimal("300")})
    checked = check_consistency(changed)
    assert checked.tax is None and checked.tip is None
    assert checked.warnings == []


def test_tax_inclusive_and_exclusive_totals(receipt):
    assert check_consistency(receipt).warnings == []
    inclusive = receipt.model_copy(update={"total_amount": Decimal("300")})
    assert check_consistency(inclusive).warnings == []


def test_mismatch_warns_without_changing_amount(receipt):
    changed = receipt.model_copy(update={"total_amount": Decimal("999")})
    result = check_consistency(changed)
    assert any("do not reconcile" in warning for warning in result.warnings)
    assert result.total_amount == Decimal("999")


@pytest.mark.parametrize(
    "field,value",
    [
        ("total_amount", "NaN"),
        ("total_amount", "Infinity"),
        ("date", "2026-02-30"),
        ("currency", "$$$"),
    ],
)
def test_invalid_values_rejected(receipt, field, value):
    data = receipt.model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        Receipt.model_validate(data)


def test_negative_discount_is_valid(receipt):
    data = receipt.model_dump()
    data["line_items"].append({"name": "Discount", "price": "-10.00"})
    assert Receipt.model_validate(data).line_items[-1].price == Decimal("-10")
