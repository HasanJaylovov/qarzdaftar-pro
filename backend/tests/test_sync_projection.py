import pytest

from app.sync_projection import _datetime, _decimal
from app.sync_validation import validate_sync_payload


def test_projection_datetime_accepts_iso8601_and_rejects_other_values():
    assert _datetime("2026-12-21T10:30:00Z").tzinfo is not None
    with pytest.raises(ValueError, match="ISO-8601"):
        _datetime("yesterday")


def test_projection_decimal_is_finite():
    assert str(_decimal({"amount": "12.50"}, "amount")) == "12.50"
    with pytest.raises(ValueError, match="finite"):
        _decimal({"amount": "NaN"}, "amount")


def test_sync_rejects_domain_text_that_exceeds_database_columns():
    with pytest.raises(ValueError, match="name"):
        validate_sync_payload("product", "upsert", {
            "name": "x" * 161, "currency": "UZS",
        })
    with pytest.raises(ValueError, match="category"):
        validate_sync_payload("cash_entry", "upsert", {
            "amount": "1", "currency": "UZS", "direction": "in",
            "category": "x" * 81,
        })


def test_sync_rejects_non_boolean_supplier_flag():
    with pytest.raises(ValueError, match="is_supplier"):
        validate_sync_payload("client", "upsert", {
            "name": "Ali", "is_supplier": "false",
        })

def test_employee_sync_payload_is_validated_for_offline_migration():
    validate_sync_payload("employee", "upsert", {
        "legacy_id": "employee-17",
        "name": "Dilshod",
        "phone": "+998901112233",
        "role": "Sotuvchi",
        "salary_type": "Oylik",
    })


def test_employee_sync_payload_rejects_invalid_role():
    with pytest.raises(ValueError, match="role"):
        validate_sync_payload("employee", "upsert", {
            "legacy_id": "employee-17",
            "name": "Dilshod",
            "role": "",
            "salary_type": "Oylik",
        })
