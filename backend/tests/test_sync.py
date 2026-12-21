from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.routers.sync import (
    SyncOperationInput,
    _decode_cursor,
    _encode_cursor,
    _request_hash,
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


def test_sync_operation_rejects_oversized_payload():
    with pytest.raises(ValidationError):
        SyncOperationInput(
            operation_id="e5a49f80-02f3-4e56-9e4a-0b0a8ec6a0c1",
            entity_type="client",
            local_id="17",
            action="upsert",
            expected_version=0,
            payload={"notes": "x" * 66000},
        )



def test_cashier_pull_hides_debt_transactions():
    debt = SimpleNamespace(entity_type="transaction", payload={"kind": "debt"})
    payment = SimpleNamespace(entity_type="transaction", payload={"kind": "payment"})
    cash = SimpleNamespace(entity_type="cash_entry", payload={"amount": "100"})
    assert not _visible_to_role("cashier", debt)
    assert _visible_to_role("cashier", payment)
    assert _visible_to_role("cashier", cash)


def test_employee_has_no_sync_pull_visibility():
    change = SimpleNamespace(entity_type="client", payload={"name": "Ali"})
    assert not _visible_to_role("employee", change)
