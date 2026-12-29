from decimal import Decimal, InvalidOperation
from typing import Any

SUPPORTED_CURRENCIES = {"UZS", "USD"}


def validate_sync_payload(entity_type: str, action: str, payload: dict[str, Any]) -> None:
    if action == "delete":
        if payload:
            raise ValueError("Delete operations must have an empty payload")
        return

    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object")

    if entity_type == "client":
        if not isinstance(payload.get("name"), str) or not payload["name"].strip() or len(payload["name"]) > 160:
            raise ValueError("Client name must contain 1 to 160 characters")
        _optional_text(payload, "phone", max_length=24)
        _optional_text(payload, "address", max_length=2000)
        _optional_text(payload, "folder", max_length=120)
        _optional_text(payload, "due_date", max_length=40)
        _optional_text(payload, "note", max_length=2000)
        _optional_bool(payload, "is_supplier")
        balances = payload.get("opening_balances", {})
        if not isinstance(balances, dict):
            raise ValueError("opening_balances must be an object")
        for currency, amount in balances.items():
            if currency not in SUPPORTED_CURRENCIES:
                raise ValueError(f"Unsupported opening-balance currency: {currency}")
            _decimal(amount, "opening balance", allow_zero=True, allow_negative=True)
    elif entity_type == "transaction":
        _required_text(payload, "client_local_id")
        if payload.get("kind") not in {"debt", "payment"}:
            raise ValueError("transaction kind must be debt or payment")
        _currency(payload)
        _decimal(payload.get("amount"), "transaction amount", allow_zero=False)
        _optional_text(payload, "note", max_length=2000)
        _optional_text(payload, "due_date", max_length=40)
        _optional_text(payload, "status", max_length=40)
        _optional_text(payload, "person_name", max_length=160)
        _optional_text(payload, "person_phone", max_length=24)
        _optional_text(payload, "person_name_snapshot", max_length=160)
        _optional_text(payload, "person_phone_snapshot", max_length=24)
        _optional_bool(payload, "is_supplier")
        _optional_bool(payload, "sms_enabled")
        _optional_text(payload, "date", max_length=40)
        _optional_text(payload, "occurred_at", max_length=40)
    elif entity_type == "product":
        _required_text(payload, "name", max_length=160)
        _currency(payload)
        _decimal(payload.get("quantity", 0), "product quantity", allow_zero=True, scale=3)
        _decimal(payload.get("sale_price", 0), "product sale_price", allow_zero=True)
        _decimal(payload.get("cost_price", 0), "product cost_price", allow_zero=True)
        _optional_text(payload, "barcode", max_length=100)
        _optional_text(payload, "supplier", max_length=160)
        _optional_text(payload, "unit", max_length=24)
    elif entity_type == "cash_entry":
        _currency(payload)
        _decimal(payload.get("amount"), "cash amount", allow_zero=False)
        if payload.get("direction") not in {"in", "out"}:
            raise ValueError("cash direction must be in or out")
        _required_text(payload, "category", max_length=80)
        _optional_text(payload, "note", max_length=2000)
        _optional_text(payload, "date", max_length=40)
        _optional_text(payload, "occurred_at", max_length=40)
        _optional_text(payload, "payment_type", max_length=80)
        _optional_text(payload, "creator_label", max_length=160)
        _optional_text(payload, "register_id", max_length=36)
    elif entity_type == "employee":
        _required_text(payload, "name", max_length=160)
        _required_text(payload, "role", max_length=80)
        _optional_text(payload, "phone", max_length=24)
        _optional_text(payload, "salary_type", max_length=80)
        _optional_text(payload, "legacy_id", max_length=80)
    else:
        raise ValueError("Unsupported entity type")


def _required_text(payload: dict[str, Any], key: str, *, max_length: int | None = None) -> None:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    if max_length is not None and len(value) > max_length:
        raise ValueError(f"{key} must contain at most {max_length} characters")


def _optional_text(payload: dict[str, Any], key: str, *, max_length: int) -> None:
    value = payload.get(key)
    if value is not None and (not isinstance(value, str) or len(value) > max_length):
        raise ValueError(f"{key} must be text with at most {max_length} characters")


def _currency(payload: dict[str, Any]) -> None:
    currency = payload.get("currency")
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError("currency must be UZS or USD")


def _decimal(value: Any, field: str, *, allow_zero: bool, allow_negative: bool = False, scale: int = 2) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid decimal number")
    maximum = Decimal(10) ** (18 - scale) - Decimal(1).scaleb(-scale)
    if (
        not number.is_finite()
        or abs(number) > maximum
        or (number < 0 and not allow_negative)
        or (not allow_zero and number == 0)
    ):
        comparator = "a signed finite number" if allow_negative else ("non-negative" if allow_zero else "greater than zero")
        raise ValueError(f"{field} must be {comparator}")
    if number.as_tuple().exponent < -scale:
        raise ValueError(f"{field} has too many decimal places")
    return number


def _optional_bool(payload: dict[str, Any], key: str) -> None:
    value = payload.get(key)
    if value is not None and not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
