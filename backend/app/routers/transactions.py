import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import AuditLog, Client, FinancialTransaction, SmsOutbox, Store
from app.sync_feed import publish_sync_change
from app.tenancy import TenantContext, has_permission, require_permission, require_roles, require_tenant

router = APIRouter(prefix="/transactions", tags=["transactions"])

class TransactionCreate(BaseModel):
    client_id: UUID
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str | None = Field(default=None, pattern="^(UZS|USD)$")
    kind: str = Field(pattern="^(debt|payment)$")
    note: str | None = None

class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID
    amount: Decimal
    currency: str
    kind: str
    note: str | None

def _same_operation(existing: FinancialTransaction, payload: TransactionCreate) -> bool:
    return existing.client_id == payload.client_id and existing.amount == payload.amount and existing.currency == (payload.currency or existing.currency) and existing.kind == payload.kind

async def _create_entry(payload: TransactionCreate, idempotency_key: str, ctx: TenantContext, db: AsyncSession):
    if not idempotency_key or len(idempotency_key) > 100:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")
    existing = await db.scalar(select(FinancialTransaction).where(FinancialTransaction.store_id == ctx.store_id, FinancialTransaction.idempotency_key == idempotency_key))
    if existing:
        if not _same_operation(existing, payload):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for another operation")
        return existing
    client = await db.scalar(select(Client).where(Client.id == payload.client_id, Client.store_id == ctx.store_id, Client.is_active.is_(True)))
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    store = await db.scalar(select(Store).where(Store.id == ctx.store_id))
    currency = payload.currency or (store.currency if store else "UZS")
    if not client.legacy_id:
        client.legacy_id = f"web-{uuid4()}"
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
        payload={"name": client.name, "phone": client.phone, "note": client.note,
                 "address": client.address, "folder": client.folder or "Barchasi",
                 "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                 "opening_balances": {}},
    )
    entry_id = uuid4()
    occurred_at = datetime.now(timezone.utc)
    entry = FinancialTransaction(
        id=entry_id, store_id=ctx.store_id, client_id=client.id,
        amount=payload.amount, currency=currency, kind=payload.kind,
        idempotency_key=idempotency_key, legacy_tx_id=str(entry_id),
        person_name_snapshot=client.name, person_phone_snapshot=client.phone,
        occurred_at=occurred_at, is_supplier=bool(client.is_supplier),
        created_by=ctx.user_id, note=payload.note,
    )
    db.add(entry)
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="transaction", local_id=str(entry_id),
        payload={
            "client_local_id": client.legacy_id, "amount": str(payload.amount),
            "currency": currency, "kind": payload.kind, "date": occurred_at.isoformat(),
            "note": payload.note, "person_name": client.name,
            "person_phone": client.phone, "is_supplier": bool(client.is_supplier),
            "sms_enabled": False,
        },
    )
    if payload.kind == "debt" and client.phone and client.phone.strip():
        sms_message = (
            f"QarzFy: {store.name if store else 'Do‘kon'}da sizga "
            f"{payload.amount} {currency} qarz yozildi. "
            "Savollar bo‘lsa, do‘kon bilan bog‘laning."
        )
        db.add(SmsOutbox(
            id=uuid4(),
            store_id=ctx.store_id,
            transaction_id=entry_id,
            phone=client.phone.strip(),
            message=sms_message,
            status="queued",
        ))
    db.add(AuditLog(store_id=ctx.store_id, actor_user_id=ctx.user_id, action=f"transaction.{payload.kind}", entity_type="transaction", entity_id=str(entry_id), details='{"source":"api"}'))
    try:
        await db.commit()
        await db.refresh(entry)
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(FinancialTransaction).where(FinancialTransaction.store_id == ctx.store_id, FinancialTransaction.idempotency_key == idempotency_key))
        if existing is not None:
            if not _same_operation(existing, payload):
                raise HTTPException(status_code=409, detail="Idempotency key was already used for another operation")
            return existing
        raise HTTPException(status_code=409, detail="Transaction could not be recorded")
    return entry

@router.post("/debt", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_debt(payload: TransactionCreate, idempotency_key: str = Header(alias="Idempotency-Key"), ctx: TenantContext = Depends(require_permission("create_debt", default_roles=("manager",))), db: AsyncSession = Depends(get_db)):
    if payload.kind != "debt":
        raise HTTPException(status_code=422, detail="kind must be debt")
    return await _create_entry(payload, idempotency_key, ctx, db)

@router.post("/payment", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_payment(payload: TransactionCreate, idempotency_key: str = Header(alias="Idempotency-Key"), ctx: TenantContext = Depends(require_permission("accept_payment", default_roles=("manager", "cashier"))), db: AsyncSession = Depends(get_db)):
    if payload.kind != "payment":
        raise HTTPException(status_code=422, detail="kind must be payment")
    return await _create_entry(payload, idempotency_key, ctx, db)

@router.post("/{transaction_id}/reverse", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def reverse_transaction(
    transaction_id: UUID,
    ctx: TenantContext = Depends(require_roles("owner", "manager")),
    db: AsyncSession = Depends(get_db),
):
    """Append a compensating ledger entry; never delete or mutate the original."""
    original = await db.scalar(
        select(FinancialTransaction)
        .where(
            FinancialTransaction.id == transaction_id,
            FinancialTransaction.store_id == ctx.store_id,
        )
        .with_for_update()
    )
    if original is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if original.idempotency_key.startswith("reverse:"):
        raise HTTPException(status_code=409, detail="A reversal entry cannot itself be reversed")

    reversal_key = f"reverse:{original.id}"
    existing = await db.scalar(
        select(FinancialTransaction).where(
            FinancialTransaction.store_id == ctx.store_id,
            FinancialTransaction.idempotency_key == reversal_key,
        )
    )
    if existing is not None:
        return existing

    client = await db.scalar(select(Client).where(
        Client.id == original.client_id, Client.store_id == ctx.store_id,
    ).with_for_update())
    if client is None:
        raise HTTPException(status_code=409, detail="Transaction customer is unavailable")
    if not client.legacy_id:
        client.legacy_id = f"web-{uuid4()}"
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
        payload={"name": client.name, "phone": client.phone, "note": client.note,
                 "address": client.address, "folder": client.folder or "Barchasi",
                 "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                 "opening_balances": {}},
    )
    reversal_id = uuid4()
    reversal_time = datetime.now(timezone.utc)
    reversal_kind = "payment" if original.kind == "debt" else "debt"
    reversal = FinancialTransaction(
        id=reversal_id,
        store_id=ctx.store_id,
        client_id=original.client_id,
        amount=original.amount,
        currency=original.currency,
        kind=reversal_kind,
        idempotency_key=reversal_key,
        legacy_tx_id=str(reversal_id),
        person_name_snapshot=client.name,
        person_phone_snapshot=client.phone,
        occurred_at=reversal_time,
        is_supplier=bool(client.is_supplier),
        created_by=ctx.user_id,
        note=f"Bekor qilish: {original.id}",
    )
    db.add(reversal)
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="transaction", local_id=str(reversal_id),
        payload={
            "client_local_id": client.legacy_id, "amount": str(original.amount),
            "currency": original.currency, "kind": reversal_kind,
            "date": reversal_time.isoformat(), "note": reversal.note,
            "person_name": client.name, "person_phone": client.phone,
            "is_supplier": bool(client.is_supplier), "sms_enabled": False,
        },
    )
    db.add(AuditLog(
        store_id=ctx.store_id,
        actor_user_id=ctx.user_id,
        action="transaction.reverse",
        entity_type="transaction",
        entity_id=str(original.id),
        details=json.dumps({
            "original_transaction_id": str(original.id),
            "reversal_transaction_id": str(reversal.id),
            "amount": str(original.amount),
            "currency": original.currency,
        }, ensure_ascii=False),
    ))
    try:
        await db.commit()
        await db.refresh(reversal)
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(
            select(FinancialTransaction).where(
                FinancialTransaction.store_id == ctx.store_id,
                FinancialTransaction.idempotency_key == reversal_key,
            )
        )
        if existing is not None:
            return existing
        raise HTTPException(status_code=409, detail="Transaction reversal could not be recorded")
    return reversal


@router.get("", response_model=list[TransactionRead])
async def list_transactions(client_id: UUID | None = None, ctx: TenantContext = Depends(require_tenant), db: AsyncSession = Depends(get_db)):
    can_view_debts = has_permission(ctx, "view_debts", default_roles=("manager",))
    can_view_payments = has_permission(ctx, "view_payments", default_roles=("manager", "cashier"))
    if not can_view_debts and not can_view_payments:
        raise HTTPException(status_code=403, detail="Missing permission to view transactions")
    query = select(FinancialTransaction).where(FinancialTransaction.store_id == ctx.store_id)
    allowed_kinds = []
    if can_view_debts:
        allowed_kinds.append("debt")
    if can_view_payments:
        allowed_kinds.append("payment")
    query = query.where(FinancialTransaction.kind.in_(allowed_kinds))
    if client_id is not None:
        query = query.where(FinancialTransaction.client_id == client_id)
    result = await db.scalars(query.order_by(FinancialTransaction.created_at.desc()).limit(500))
    return result.all()
