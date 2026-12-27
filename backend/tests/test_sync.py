from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.routers.sync import (
    SyncOperationInput,
    _decode_cursor,
    _encode_cursor,
    _request_hash,
    _validate_operation_payload,
    _visible_to_role,
)


def test_sync_cursor_round_trip():
    for value in (0, 1, 42, 987654321):
        assert _decode_cursor(_encode_cursor(value)) == value


def test_sync_cursor_rejects_invalid_input():
    with pytest.raises(Exception):
        _decode_cursor("not-a-cursor")


def test_sync_operation_requires_supported_entity_and_action():
    with pytest.raises(ValidationError):
        SyncOperationInput(
            operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c1",
            entity_type="unknown",
            local_id="17",
            action="upsert",
            expected_version=0,
            payload={},
        )


def test_sync_operation_hash_is_deterministic():
    operation = SyncOperationInput(
        operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c1",
        entity_type="client",
        local_id="17",
        action="upsert",
        expected_version=0,
        payload={"name": "Ali", "phone": "+998901234567"},
    )
    assert _request_hash(operation) == _request_hash(operation)

def test_transaction_status_update_is_a_versioned_upsert():
    operation = SyncOperationInput(
        operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c2",
        entity_type="transaction",
        local_id="qf-transaction-uuid",
        action="upsert",
        expected_version=3,
        payload={
            "client_local_id": "qf-client-uuid",
            "kind": "debt",
            "amount": "125000",
            "currency": "UZS",
            "status": "O'chirildi / Bekor qilindi",
            "person_name": "Ali",
            "person_phone": "+998901234567",
            "sms_enabled": False,
        },
    )
    assert operation.expected_version == 3
    assert operation.payload["status"].startswith("O'chirildi")


def test_sync_operation_payload_validation_is_per_operation():
    operation = SyncOperationInput(
        operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c1",
        entity_type="client",
        local_id="17",
        action="upsert",
        expected_version=0,
        payload={"notes": "x" * 66000},
    )
    assert _validate_operation_payload(operation) == "Sync payload must not exceed 64 KiB"


def test_invalid_cash_entry_payload_is_reported_without_rejecting_batch_model():
    operation = SyncOperationInput(
        operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c2",
        entity_type="cash_entry",
        local_id="qf-cash-entry",
        action="upsert",
        expected_version=0,
        payload={
            "direction": "in",
            "category": "X" * 81,
            "amount": "100",
            "currency": "UZS",
        },
    )
    assert _validate_operation_payload(operation) == "category must contain at most 80 characters"



def test_cashier_pull_includes_customer_debt_payment_and_cash_records():
    client = SimpleNamespace(entity_type="client", payload={"name": "Ali"})
    debt = SimpleNamespace(entity_type="transaction", payload={"kind": "debt"})
    payment = SimpleNamespace(entity_type="transaction", payload={"kind": "payment"})
    cash = SimpleNamespace(entity_type="cash_entry", payload={"amount": "100"})
    assert _visible_to_role("cashier", client)
    assert _visible_to_role("cashier", debt)
    assert _visible_to_role("cashier", payment)
    assert _visible_to_role("cashier", cash)


def test_cashier_explicit_visibility_permissions_are_respected():
    client = SimpleNamespace(entity_type="client", payload={"name": "Ali"})
    debt = SimpleNamespace(entity_type="transaction", payload={"kind": "debt"})
    assert not _visible_to_role("cashier", client, '{"view_customers": false}')
    assert not _visible_to_role("cashier", debt, '{"view_debts": false}')
    assert _visible_to_role("cashier", client, '{"view_customers": true}')
    assert _visible_to_role("cashier", debt, '{"view_debts": true}')


def test_employee_has_no_sync_pull_visibility():
    change = SimpleNamespace(entity_type="client", payload={"name": "Ali"})
    assert not _visible_to_role("employee", change)



def test_cashier_explicit_permission_can_hide_cash_data():
    cash = SimpleNamespace(entity_type="cash_entry", payload={"amount": "100"})
    assert _visible_to_role("cashier", cash)
    assert not _visible_to_role("cashier", cash, '{"cash_operations": false}')


def test_employee_can_pull_only_explicitly_granted_entities():
    client = SimpleNamespace(entity_type="client", payload={"name": "Ali"})
    assert not _visible_to_role("employee", client)
    assert _visible_to_role("employee", client, '{"view_customers": true}')
