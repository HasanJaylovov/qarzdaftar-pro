import pytest

from app.sync_validation import validate_sync_payload


def test_client_opening_balances_keep_currencies_separate():
    validate_sync_payload("client", "upsert", {
        "name": "Ali",
        "opening_balances": {"UZS": "150000.00", "USD": "12.50"},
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
        "amount": "50000", "currency": "UZS", "direction": "in",
    })


def test_cash_rejects_unknown_direction():
    with pytest.raises(ValueError, match="direction must be in or out"):
        validate_sync_payload("cash_entry", "upsert", {
            "amount": "50000", "currency": "UZS", "direction": "kirim",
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
