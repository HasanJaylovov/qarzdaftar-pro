from datetime import datetime
import hashlib
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog, CashEntry, CashRegister, Client, ClientOpeningBalance, Employee, SmsOutbox,
    FinancialTransaction, Product, Store, SyncEntityIdentity,
)


async def _resolve_domain_id(db: AsyncSession, store_id: UUID, device_id: UUID, entity_type: str, local_id: str):
    # First resolve the device-scoped alias. A synced record pulled from another
    # phone keeps its original sync_key, so the receiving phone may legitimately
    # submit that same local_id without having created a new server-side alias yet.
    exact = await db.scalar(select(SyncEntityIdentity.domain_entity_id).where(
        SyncEntityIdentity.store_id == store_id,
        SyncEntityIdentity.device_id == device_id,
        SyncEntityIdentity.entity_type == entity_type,
        SyncEntityIdentity.local_id == local_id,
    ))
    if exact:
        return exact

    # Cross-device fallback is safe only when this store/entity/local_id maps to
    # exactly one domain row. Numeric legacy IDs can collide between devices;
    # in that case refuse to guess and preserve device isolation.
    aliases = await db.scalars(select(SyncEntityIdentity.domain_entity_id).where(
        SyncEntityIdentity.store_id == store_id,
        SyncEntityIdentity.entity_type == entity_type,
        SyncEntityIdentity.local_id == local_id,
    ).distinct())
    domain_ids = set(aliases.all())
    return next(iter(domain_ids)) if len(domain_ids) == 1 else None


async def _save_identity(db: AsyncSession, store_id: UUID, device_id: UUID, entity_type: str, local_id: str, domain_entity_id: str):
    row = await db.scalar(select(SyncEntityIdentity).where(
        SyncEntityIdentity.store_id == store_id,
        SyncEntityIdentity.device_id == device_id,
        SyncEntityIdentity.entity_type == entity_type,
        SyncEntityIdentity.local_id == local_id,
    ).with_for_update())
    if row is None:
        db.add(SyncEntityIdentity(
            store_id=store_id, device_id=device_id, entity_type=entity_type,
            local_id=local_id, domain_entity_id=str(domain_entity_id),
        ))
    elif row.domain_entity_id != str(domain_entity_id):
        raise ValueError("This device sync identity is already linked to a different record")


def _datetime(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("date fields must be ISO-8601 strings")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("date fields must be valid ISO-8601 strings") from exc
    return parsed


def _decimal(payload, key, default="0"):
    try:
        value = Decimal(str(payload.get(key, default)))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a valid decimal") from exc
    if not value.is_finite():
        raise ValueError(f"{key} must be finite")
    return value


async def project_sync_operation(
    db: AsyncSession,
    *,
    store_id: UUID,
    actor_user_id: UUID,
    operation_id: UUID,
    entity_type: str,
    local_id: str,
    action: str,
    payload: dict,
    device_id: UUID | None = None,
    allow_legacy_identity: bool = False,
) -> None:
    """Project a validated sync document into the tenant's relational domain tables.

    Caller owns the transaction. Do not commit here: the sync record, operation
    receipt, change-feed row, and domain projection must commit atomically.
    """
    # Calls from the pre-device migration/import path retain their historical
    # identifiers. All authenticated device pushes pass device_id and receive a
    # collision-safe namespace.
    source_device_id = device_id or UUID(int=0)
    scoped_local_id = hashlib.sha256(f"{source_device_id}:{local_id}".encode("utf-8")).hexdigest() if device_id is not None else local_id
    model_by_type = {
        "client": Client,
        "product": Product,
        "cash_entry": CashEntry,
        "employee": Employee,
    }

    if entity_type == "transaction":
        if action != "upsert":
            raise ValueError("Financial transactions must be reversed, not deleted")
        client_local_id = payload["client_local_id"]
        client_domain_id = None

        # A cashier may transact against a customer originally created on the
        # owner's phone. Resolve the explicit source-device alias first; this is
        # exact even when the customer has no phone number.
        client_source_device = payload.get("client_source_device_id")
        client_source_local = payload.get("client_source_local_id")
        client_legacy_local = payload.get("client_legacy_local_id")
        if client_source_device and client_source_local:
            try:
                referenced_device_id = UUID(str(client_source_device))
            except (TypeError, ValueError) as exc:
                raise ValueError("client_source_device_id must be a valid device UUID") from exc
            client_domain_id = await _resolve_domain_id(
                db, store_id, referenced_device_id, "client", str(client_source_local)
            )
            if not client_domain_id:
                raise ValueError("Referenced customer identity is not available on the server")
        elif client_legacy_local:
            legacy_client_id = await db.scalar(select(Client.id).where(
                Client.store_id == store_id,
                Client.legacy_id == str(client_legacy_local),
                Client.is_active.is_(True),
            ).with_for_update())
            if legacy_client_id is None:
                raise ValueError("Referenced legacy customer is not available on the server")
            client_domain_id = str(legacy_client_id)
        else:
            client_domain_id = await _resolve_domain_id(
                db, store_id, source_device_id, "client", client_local_id
            )

        client_query = select(Client).where(Client.store_id == store_id, Client.is_active.is_(True))
        if client_domain_id:
            client_query = client_query.where(Client.id == UUID(client_domain_id))
        elif allow_legacy_identity:
            client_query = client_query.where(or_(
                Client.legacy_id == scoped_local_id,
                Client.legacy_id == client_local_id,
            ))
        else:
            client_query = client_query.where(Client.legacy_id == scoped_local_id)
        client = await db.scalar(client_query.with_for_update())
        if client is None:
            raise ValueError(
                f"Client {client_local_id} is not available; sync the client before its transactions"
            )

        # Transaction identity and financial facts are immutable. Existing rows may
        # only receive a status transition; correcting an amount/type requires a
        # compensating ledger entry rather than rewriting history.
        transaction_domain_id = await _resolve_domain_id(db, store_id, source_device_id, "transaction", local_id)
        transaction_conditions = [
            FinancialTransaction.legacy_tx_id == scoped_local_id,
            FinancialTransaction.idempotency_key == f"sync:transaction:{scoped_local_id}",
        ]
        if transaction_domain_id:
            transaction_conditions.append(FinancialTransaction.id == UUID(transaction_domain_id))
        if allow_legacy_identity:
            transaction_conditions.extend([
                FinancialTransaction.legacy_tx_id == local_id,
                FinancialTransaction.idempotency_key == f"sync:transaction:{local_id}",
            ])
        existing_transaction = await db.scalar(select(FinancialTransaction).where(
            FinancialTransaction.store_id == store_id,
            or_(*transaction_conditions),
        ).with_for_update())
        if existing_transaction is not None:
            incoming_amount = _decimal(payload, "amount")
            if (
                existing_transaction.client_id != client.id
                or existing_transaction.amount != incoming_amount
                or existing_transaction.kind != payload["kind"]
                or existing_transaction.currency != payload["currency"]
                or existing_transaction.is_supplier != bool(payload.get("is_supplier", False))
            ):
                raise ValueError(
                    "A synced financial entry is immutable; only its status may be changed"
                )
            requested_status = payload.get("status")
            if not isinstance(requested_status, str) or not requested_status.strip():
                raise ValueError("Transaction status is required when updating an existing entry")
            existing_transaction.status = requested_status[:40]
            domain_id = str(existing_transaction.id)
        else:
            transaction = FinancialTransaction(
                store_id=store_id,
                client_id=client.id,
                amount=_decimal(payload, "amount"),
                kind=payload["kind"],
                idempotency_key=f"sync:transaction:{scoped_local_id}",
                currency=payload["currency"],
                legacy_tx_id=scoped_local_id,
                person_name_snapshot=payload.get("person_name_snapshot") or payload.get("person_name") or client.name,
                person_phone_snapshot=payload.get("person_phone_snapshot") or payload.get("person_phone") or client.phone,
                occurred_at=_datetime(payload.get("date") or payload.get("occurred_at")),
                due_date=payload.get("due_date"),
                status=payload.get("status"),
                is_supplier=bool(payload.get("is_supplier", False)),
                created_by=actor_user_id,
                note=payload.get("note"),
            )
            db.add(transaction)
            await db.flush()
            phone = (payload.get("person_phone_snapshot") or payload.get("person_phone") or client.phone or "").strip()
            if transaction.kind == "debt" and phone and payload.get("sms_enabled", True) is not False:
                store = await db.scalar(select(Store).where(Store.id == store_id))
                db.add(SmsOutbox(
                    id=uuid4(),
                    store_id=store_id,
                    transaction_id=transaction.id,
                    phone=phone,
                    message=(
                        f"QarzFy: {store.name if store else 'Do‘kon'}da sizga "
                        f"{transaction.amount} {transaction.currency} qarz yozildi. "
                        "Savollar bo‘lsa, do‘kon bilan bog‘laning."
                    ),
                    status="queued",
                ))
            domain_id = str(transaction.id)
        await _save_identity(db, store_id, source_device_id, entity_type, local_id, domain_id)

    else:
        model = model_by_type.get(entity_type)
        if model is None:
            raise ValueError("Unsupported sync entity type")

        identity_field = "legacy_id" if entity_type in {"client", "employee"} else "local_id"
        identity_value = scoped_local_id
        mapped_domain_id = await _resolve_domain_id(db, store_id, source_device_id, entity_type, local_id)
        row_query = select(model).where(model.store_id == store_id)
        if mapped_domain_id:
            row_query = row_query.where(model.id == UUID(mapped_domain_id))
        elif allow_legacy_identity:
            row_query = row_query.where(or_(
                getattr(model, identity_field) == identity_value,
                getattr(model, identity_field) == local_id,
            ))
        else:
            row_query = row_query.where(getattr(model, identity_field) == identity_value)
        row = await db.scalar(row_query.with_for_update())

        if action == "delete":
            if row is None:
                raise ValueError(f"{entity_type} does not exist")
            if entity_type == "client":
                transaction_count = await db.scalar(select(__import__("sqlalchemy").func.count(FinancialTransaction.id)).where(
                    FinancialTransaction.store_id == store_id,
                    FinancialTransaction.client_id == row.id,
                ))
                opening_balance_count = await db.scalar(select(__import__("sqlalchemy").func.count(ClientOpeningBalance.id)).where(
                    ClientOpeningBalance.store_id == store_id,
                    ClientOpeningBalance.client_id == row.id,
                ))
                if transaction_count or opening_balance_count:
                    raise ValueError("Client has financial history and cannot be archived")
                row.is_active = False
            elif entity_type == "product":
                row.is_active = False
            elif entity_type == "employee":
                row.is_active = False
            else:
                raise ValueError("This entity cannot be deleted")
            domain_id = str(row.id)
        elif entity_type == "client":
            if row is None and (payload.get("phone") or "").strip():
                row = await db.scalar(select(Client).where(
                    Client.store_id == store_id,
                    Client.phone == payload.get("phone"),
                    Client.is_supplier == bool(payload.get("is_supplier", False)),
                    Client.is_active.is_(True),
                ).with_for_update())
            if row is None:
                row = Client(store_id=store_id, legacy_id=scoped_local_id, name=payload["name"])
                db.add(row)
            row.name = payload["name"].strip()
            row.phone = payload.get("phone")
            row.address = payload.get("address")
            row.folder = payload.get("folder")
            row.due_date = payload.get("due_date")
            row.note = payload.get("note")
            row.is_supplier = bool(payload.get("is_supplier", False))
            row.is_active = True
            await db.flush()
            for currency, amount in payload.get("opening_balances", {}).items():
                balance = await db.scalar(select(ClientOpeningBalance).where(
                    ClientOpeningBalance.store_id == store_id,
                    ClientOpeningBalance.client_id == row.id,
                    ClientOpeningBalance.currency == currency,
                ).with_for_update())
                if balance is None:
                    balance = ClientOpeningBalance(
                        store_id=store_id, client_id=row.id, currency=currency,
                        amount=_decimal({"amount": amount}, "amount"),
                        legacy_amount_text=str(amount), created_by=actor_user_id,
                    )
                    db.add(balance)
                else:
                    incoming_amount = _decimal({"amount": amount}, "amount")
                    if balance.amount != incoming_amount:
                        raise ValueError(
                            f"Opening balance for {currency} already exists and is immutable"
                        )
            domain_id = str(row.id)
        elif entity_type == "product":
            if row is None:
                row = Product(store_id=store_id, local_id=scoped_local_id, name=payload["name"])
                db.add(row)
            row.name = payload["name"].strip()
            row.barcode = payload.get("barcode")
            row.unit = payload.get("unit") or "dona"
            row.quantity = _decimal(payload, "quantity")
            row.sale_price = _decimal(payload, "sale_price")
            row.cost_price = _decimal(payload, "cost_price")
            row.currency = payload["currency"]
            row.supplier = payload.get("supplier")
            row.is_active = True
            await db.flush()
            domain_id = str(row.id)
        elif entity_type == "cash_entry":
            if row is not None:
                if not allow_legacy_identity:
                    raise ValueError("Cash entries are append-only and cannot be replaced")
                if (
                    row.amount != _decimal(payload, "amount")
                    or row.currency != payload["currency"]
                    or row.direction != payload["direction"]
                    or row.category != payload["category"].strip()
                ):
                    raise ValueError("A legacy cash entry is immutable and does not match this operation")
                domain_id = str(row.id)
            else:
                register_id = payload.get("register_id")
                if register_id:
                    register = await db.scalar(select(CashRegister).where(
                        CashRegister.id == UUID(str(register_id)),
                        CashRegister.store_id == store_id,
                        CashRegister.is_active.is_(True),
                    ))
                else:
                    register = await db.scalar(select(CashRegister).where(
                        CashRegister.store_id == store_id,
                        CashRegister.is_default.is_(True),
                        CashRegister.is_active.is_(True),
                    ))
                if register is None and not register_id:
                    # Compatibility for stores created before multi-register onboarding
                    # and for test/seeded stores: create the store's default register once.
                    register = CashRegister(
                        store_id=store_id,
                        name="Asosiy kassa",
                        is_default=True,
                        is_active=True,
                        created_by=actor_user_id,
                    )
                    db.add(register)
                    await db.flush()
                if register is None:
                    raise ValueError("Selected cash register is unavailable or inactive")
                row = CashEntry(
                    store_id=store_id, register_id=register.id, local_id=scoped_local_id,
                    amount=_decimal(payload, "amount"), currency=payload["currency"],
                    direction=payload["direction"], category=payload["category"].strip(),
                    payment_type=payload.get("payment_type"), note=payload.get("note"),
                    occurred_at=_datetime(payload.get("date") or payload.get("occurred_at")),
                    creator_label=payload.get("creator_label"), created_by=actor_user_id,
                )
                db.add(row)
                await db.flush()
                domain_id = str(row.id)
        else:  # employee
            if payload.get("legacy_id") not in (None, "", local_id):
                raise ValueError("employee legacy_id must match the sync local_id")
            if row is None:
                row = Employee(
                    store_id=store_id, legacy_id=scoped_local_id,
                    name=payload["name"], role=payload["role"],
                )
                db.add(row)
            row.name = payload["name"].strip()
            row.phone = payload.get("phone")
            row.role = payload["role"]
            row.salary_type = payload.get("salary_type")
            row.is_active = True
            await db.flush()
            domain_id = str(row.id)
        await _save_identity(db, store_id, source_device_id, entity_type, local_id, domain_id)

    db.add(AuditLog(
        store_id=store_id,
        actor_user_id=actor_user_id,
        action=f"sync.{entity_type}.{action}",
        entity_type=entity_type,
        entity_id=domain_id,
        details='{"source":"offline_sync"}',
    ))
    await db.flush()
