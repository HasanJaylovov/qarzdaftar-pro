from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.routers.pos import SaleCreate, SaleItemIn, SalePaymentIn


def test_pos_sale_accepts_split_tender_and_nasiya():
    payload = SaleCreate(
        items=[SaleItemIn(product_id=uuid4(), quantity=Decimal("2"))],
        payments=[
            SalePaymentIn(method="cash", amount=Decimal("25000")),
            SalePaymentIn(method="card", amount=Decimal("15000")),
            SalePaymentIn(method="debt", amount=Decimal("10000")),
        ],
        client_id=uuid4(),
        register_id=uuid4(),
    )
    assert len(payload.payments) == 3
    assert sum((p.amount for p in payload.payments), Decimal("0")) == Decimal("50000")


def test_pos_sale_rejects_unknown_payment_method():
    with pytest.raises(ValidationError):
        SalePaymentIn(method="transfer", amount=Decimal("1000"))


def test_pos_sale_rejects_zero_or_negative_quantity():
    with pytest.raises(ValidationError):
        SaleItemIn(product_id=uuid4(), quantity=Decimal("0"))
    with pytest.raises(ValidationError):
        SaleItemIn(product_id=uuid4(), quantity=Decimal("-1"))


def test_pos_sale_requires_at_least_one_item_and_payment():
    with pytest.raises(ValidationError):
        SaleCreate(items=[], payments=[], register_id=uuid4())
