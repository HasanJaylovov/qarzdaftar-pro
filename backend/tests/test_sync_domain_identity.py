from app.models import CashEntry, Product


def _unique_constraints(model):
    return {
        tuple(constraint.columns.keys())
        for constraint in model.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }


def test_products_have_nullable_tenant_scoped_sync_identity():
    assert Product.__table__.c.local_id.nullable is True
    assert ("store_id", "local_id") in _unique_constraints(Product)


def test_cash_entries_have_nullable_tenant_scoped_sync_identity():
    assert CashEntry.__table__.c.local_id.nullable is True
    assert ("store_id", "local_id") in _unique_constraints(CashEntry)
