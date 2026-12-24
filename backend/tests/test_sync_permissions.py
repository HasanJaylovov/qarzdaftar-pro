import json
from types import SimpleNamespace

from app.routers.sync import _visible_to_role


def change(entity_type: str, payload: dict | None = None):
    return SimpleNamespace(entity_type=entity_type, payload=payload or {})


def test_owner_visibility_cannot_be_removed_by_staff_overrides():
    assert _visible_to_role(
        "owner",
        change("client"),
        json.dumps({"view_customers": False}),
    )


def test_manager_can_be_restricted_by_explicit_visibility_override():
    assert not _visible_to_role(
        "manager",
        change("client"),
        json.dumps({"view_customers": False}),
    )
    assert _visible_to_role(
        "manager",
        change("client"),
        json.dumps({"view_customers": True}),
    )


def test_cashier_sees_customers_debts_payments_and_cash_changes_by_default():
    assert _visible_to_role("cashier", change("client"))
    assert _visible_to_role("cashier", change("cash_entry"))
    assert _visible_to_role("cashier", change("transaction", {"kind": "payment"}))
    assert _visible_to_role("cashier", change("transaction", {"kind": "debt"}))
    assert not _visible_to_role("cashier", change("client"))


def test_employee_visibility_requires_explicit_permission():
    assert not _visible_to_role("employee", change("client"))
    assert _visible_to_role(
        "employee",
        change("client"),
        json.dumps({"view_customers": True}),
    )
