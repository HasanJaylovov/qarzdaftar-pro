from decimal import Decimal
import pytest
from pydantic import ValidationError
from app.routers.inventory import StockAdjustment, ProductCreate
from app.routers.cash import CashEntryCreate


def test_stock_adjustment_rejects_zero_delta():
    with pytest.raises(ValidationError):
        StockAdjustment(delta=Decimal("0"), reason="count")


def test_stock_adjustment_accepts_negative_delta():
    value = StockAdjustment(delta=Decimal("-2"), reason="damaged stock")
    assert value.delta == Decimal("-2")


def test_product_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        ProductCreate(name="Tea", quantity=Decimal("-1"))


def test_cash_entry_requires_positive_amount():
    with pytest.raises(ValidationError):
        CashEntryCreate(amount=Decimal("0"), direction="in", category="sale")
