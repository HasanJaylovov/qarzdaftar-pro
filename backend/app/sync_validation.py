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
        if not isinstance(payload.get("name"), str) or not payload["name"].strip():
            raise ValueError("Client payload requires a non-empty name")
        balances = payload.get("opening_balances", {})
        if not isinstance(balances, dict):
            raise ValueError("opening_balances must be an object")
        for currency, amount in balances.items():
            if currency not in SUPPORTED_CURRENCIES:
                raise ValueError(f"Unsupported opening-balance currency: {currency}")
            _decimal(amount, "opening balance", allow_zero=True)
    elif entity_type == "transaction":
        _required_text(payload, "client_local_id")
        _required_text(payload, "kind")
        _currency(payload)
        _decimal(payload.get("amount"), "transaction amount", allow_zero=False)
    elif entity_type == "product":
        _required_text(payload, "name")
        _currency(payload)
        _decimal(payload.get("quantity", 0), "product quantity", allow_zero=True)
        _decimal(payload.get("sale_price", 0), "product sale_price", allow_zero=True)
        _decimal(payload.get("cost_price", 0), "product cost_price", allow_zero=True)
    elif entity_type == "cash_entry":
        _currency(payload)
        _decimal(payload.get("amount"), "cash amount", allow_zero=False)
        if payload.get("direction") not in {"in", "out", "income", "expense"}:
            raise ValueError("Cash direction must be in, out, income, or expense")
    elif entity_type == "employee":
        _required_text(payload, "name")
        _required_text(payload, "role")
    else:
        raise ValueError("Unsupported entity type")


def _required_text(payload: dict[str, Any], key: str) -> None:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")


def _currency(payload: dict[str, Any]) -> None:
    currency = payload.get("currency")
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError("currency must be UZS or USD")


def _decimal(value: Any, field: str, *, allow_zero: bool) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid decimal number")
    if not number.is_finite() or number < 0 or (not allow_zero and number == 0):
        comparator = "non-negative" if allow_zero else "greater than zero"
        raise ValueError(f"{field} must be {comparator}")
    return number
