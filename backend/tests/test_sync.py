import pytest
from pydantic import ValidationError

from app.routers.sync import (
    SyncOperationInput,
    _decode_cursor,
    _encode_cursor,
    _request_hash,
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
