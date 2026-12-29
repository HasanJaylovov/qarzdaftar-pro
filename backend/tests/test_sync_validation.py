import pytest

from app.sync_validation import validate_sync_payload


def test_client_opening_balances_keep_currencies_separate():
    validate_sync_payload("client", "upsert", {
        "name": "Ali",
        "opening_balances": {"UZS": "150000.00", "USD": "12.50"},
    })


def test_client_opening_balances_accept_signed_legacy_values():
    validate_sync_payload("client", "upsert", {
        "name": "Ali",
        "opening_balances": {"UZS": "-150000.00", "USD": "-12.50"},
    })


def test_client_rejects_unsupported_opening_balance_currency():
    with pytest.raises(ValueError, match="Unsupported opening-balance currency"):
        validate_sync_payload("client", "upsert", {
            "name": "Ali",
            "opening_balances": {"EUR": "10"},
        })


def test_transaction_requires_currency_and_positive_amount():
    validate_sync_payload("transaction", "upsert", {
        "client_local_id": "42",
        "kind": "debt",
        "amount": "125000.00",
        "currency": "UZS",
    })


def test_transaction_rejects_zero_amount():
    with pytest.raises(ValueError, match="greater than zero"):
        validate_sync_payload("transaction", "upsert", {
            "client_local_id": "42",
            "kind": "payment",
            "amount": "0",
            "currency": "UZS",
        })


def test_cash_accepts_canonical_direction():
    validate_sync_payload("cash_entry", "upsert", {
        "amount": "50000", "currency": "UZS", "direction": "in", "category": "Savdo",
    })


def test_cash_rejects_unknown_direction():
    with pytest.raises(ValueError, match="direction must be in or out"):
        validate_sync_payload("cash_entry", "upsert", {
            "amount": "50000", "currency": "UZS", "direction": "kirim", "category": "Savdo",
        })


def test_transaction_rejects_unknown_kind():
    with pytest.raises(ValueError, match="kind must be debt or payment"):
        validate_sync_payload("transaction", "upsert", {
            "client_local_id": "42", "kind": "refund", "amount": "50000", "currency": "UZS",
        })


def test_amount_rejects_more_than_two_decimal_places():
    with pytest.raises(ValueError, match="too many decimal places"):
        validate_sync_payload("transaction", "upsert", {
            "client_local_id": "42", "kind": "debt", "amount": "1.234", "currency": "UZS",
        })


def test_product_quantity_allows_three_decimal_places():
    validate_sync_payload("product", "upsert", {
        "name": "Olma", "currency": "UZS", "quantity": "1.125", "sale_price": "1000.00",
    })


def test_delete_requires_empty_payload():
    validate_sync_payload("client", "delete", {})
    with pytest.raises(ValueError, match="empty payload"):
        validate_sync_payload("client", "delete", {"name": "Ali"})


def test_client_rejects_oversized_name_and_phone():
    with pytest.raises(ValueError, match="Client name"):
        validate_sync_payload("client", "upsert", {"name": "A" * 161})
    with pytest.raises(ValueError, match="phone"):
        validate_sync_payload("client", "upsert", {"name": "Ali", "phone": "1" * 25})


def test_client_accepts_v24_profile_fields():
    validate_sync_payload("client", "upsert", {
        "name": "Ali", "phone": "+998901234567", "address": "Bukhara",
        "folder": "Doimiy", "due_date": "2027-01-01", "opening_balances": {"UZS": "1000"},
    })


def test_cash_requires_category_and_validates_creator_label():
    with pytest.raises(ValueError, match="category is required"):
        validate_sync_payload("cash_entry", "upsert", {
            "amount": "100", "currency": "UZS", "direction": "in",
        })
    with pytest.raises(ValueError, match="creator_label"):
        validate_sync_payload("cash_entry", "upsert", {
            "amount": "100", "currency": "UZS", "direction": "in",
            "category": "Savdo", "creator_label": "x" * 161,
        })


def test_product_unit_length_is_bounded():
    with pytest.raises(ValueError, match="unit"):
        validate_sync_payload("product", "upsert", {
            "name": "Olma", "currency": "UZS", "unit": "x" * 25,
        })


def test_transaction_can_disable_customer_sms_without_breaking_sync():
    validate_sync_payload("transaction", "upsert", {
        "client_local_id": "42", "kind": "debt", "amount": "50000",
        "currency": "UZS", "sms_enabled": False,
    })


def test_transaction_sms_preference_must_be_boolean():
    with pytest.raises(ValueError, match="sms_enabled"):
        validate_sync_payload("transaction", "upsert", {
            "client_local_id": "42", "kind": "debt", "amount": "50000",
            "currency": "UZS", "sms_enabled": "no",
        })
