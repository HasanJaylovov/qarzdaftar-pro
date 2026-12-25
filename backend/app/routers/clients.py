from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import AuditLog, Client, ClientOpeningBalance, FinancialTransaction, Store
from app.sync_feed import publish_sync_change
from app.tenancy import TenantContext, has_permission, require_permission

router = APIRouter(prefix="/clients", tags=["clients"])


class ClientCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    phone: str | None = Field(default=None, max_length=24)
    note: str | None = None


class ClientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    phone: str | None
    note: str | None
    total_debt: Decimal = Decimal("0")
    total_payments: Decimal = Decimal("0")
    outstanding_balance: Decimal = Decimal("0")
    currency_totals: list[dict] = Field(default_factory=list)


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    amount: Decimal
    currency: str
    kind: str
    note: str | None
    created_at: datetime


async def _client_rows(db: AsyncSession, store_id: UUID, *, active: bool):
    result = await db.scalars(
        select(Client)
        .where(Client.store_id == store_id, Client.is_active.is_(active))
        .order_by(Client.name)
        .limit(500)
    )
    return result.all()


async def _balances(db: AsyncSession, store_id: UUID, client_ids: list[UUID]):
    if not client_ids:
        return {}
    store = await db.scalar(select(Store).where(Store.id == store_id))
    base_currency = store.currency if store else "UZS"
    totals: dict[UUID, dict[str, dict[str, Decimal]]] = {}

    opening_rows = await db.execute(
        select(
            ClientOpeningBalance.client_id,
            ClientOpeningBalance.currency,
            func.coalesce(func.sum(ClientOpeningBalance.amount), 0),
        )
        .where(
            ClientOpeningBalance.store_id == store_id,
            ClientOpeningBalance.client_id.in_(client_ids),
        )
        .group_by(ClientOpeningBalance.client_id, ClientOpeningBalance.currency)
    )
    for client_id, currency, amount in opening_rows.all():
        bucket = totals.setdefault(client_id, {}).setdefault(currency, {"debt": Decimal("0"), "payments": Decimal("0")})
        bucket["debt"] += Decimal(amount)

    transaction_rows = await db.execute(
        select(
            FinancialTransaction.client_id,
            FinancialTransaction.currency,
            func.coalesce(func.sum(case((FinancialTransaction.kind == "debt", FinancialTransaction.amount), else_=0)), 0),
            func.coalesce(func.sum(case((FinancialTransaction.kind == "payment", FinancialTransaction.amount), else_=0)), 0),
        )
        .where(
            FinancialTransaction.store_id == store_id,
            FinancialTransaction.client_id.in_(client_ids),
        )
        .group_by(FinancialTransaction.client_id, FinancialTransaction.currency)
    )
    for client_id, currency, debt, payments in transaction_rows.all():
        bucket = totals.setdefault(client_id, {}).setdefault(currency, {"debt": Decimal("0"), "payments": Decimal("0")})
        bucket["debt"] += Decimal(debt)
        bucket["payments"] += Decimal(payments)

    balances = {}
    for client_id, currencies in totals.items():
        currency_totals = []
        for currency, values in sorted(currencies.items()):
            debt, payments = values["debt"], values["payments"]
            currency_totals.append({
                "currency": currency,
                "total_debt": debt,
                "total_payments": payments,
                "outstanding_balance": debt - payments,
            })
        base = currencies.get(base_currency, {"debt": Decimal("0"), "payments": Decimal("0")})
        balances[client_id] = {
            "total_debt": base["debt"],
            "total_payments": base["payments"],
            "outstanding_balance": base["debt"] - base["payments"],
            "currency_totals": currency_totals,
        }
    return balances

def _serialize(client: Client, balance: dict | None, ctx: TenantContext):
    data = ClientRead.model_validate(client).model_dump()
    if has_permission(ctx, "view_debts", default_roles=("manager",)):
        data.update(balance or {})
    else:
        data.update(total_debt=Decimal("0"), total_payments=Decimal("0"), outstanding_balance=Decimal("0"))
    return data


@router.get("", response_model=list[ClientRead])
async def list_clients(
    ctx: TenantContext = Depends(require_permission("view_customers", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    clients = await _client_rows(db, ctx.store_id, active=True)
    balances = await _balances(db, ctx.store_id, [client.id for client in clients])
    return [_serialize(client, balances.get(client.id), ctx) for client in clients]


@router.post("", response_model=ClientRead, status_code=status.HTTP_201_CREATED)
async def create_client(
    payload: ClientCreate,
    ctx: TenantContext = Depends(require_permission("add_customer", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    client = Client(store_id=ctx.store_id, legacy_id=f"web-{uuid4()}", name=payload.name.strip(), phone=payload.phone.strip() if payload.phone else None, note=payload.note)
    db.add(client)
    await db.flush()
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
        payload={"name": client.name, "phone": client.phone, "note": client.note,
                 "address": client.address, "folder": client.folder or "Barchasi",
                 "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                 "opening_balances": {}},
    )
    await db.commit()
    await db.refresh(client)
    return _serialize(client, None, ctx)


@router.get("/archived", response_model=list[ClientRead])
async def list_archived_clients(
    ctx: TenantContext = Depends(require_permission("delete_customer", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    clients = await _client_rows(db, ctx.store_id, active=False)
    balances = await _balances(db, ctx.store_id, [client.id for client in clients])
    return [_serialize(client, balances.get(client.id), ctx) for client in clients]


@router.post("/{client_id}/restore", response_model=ClientRead)
async def restore_client(
    client_id: UUID,
    ctx: TenantContext = Depends(require_permission("delete_customer", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    client = await db.scalar(select(Client).where(Client.id == client_id, Client.store_id == ctx.store_id, Client.is_active.is_(False)))
    if client is None:
        raise HTTPException(status_code=404, detail="Archived client not found")
    client.is_active = True
    if client.folder == "Arxiv":
        client.folder = "Barchasi"
    if not client.legacy_id:
        client.legacy_id = f"web-{uuid4()}"
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
        payload={"name": client.name, "phone": client.phone, "note": client.note,
                 "address": client.address, "folder": client.folder or "Barchasi",
                 "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                 "opening_balances": {}},
    )
    db.add(AuditLog(store_id=ctx.store_id, actor_user_id=ctx.user_id, action="client.restored", entity_type="client", entity_id=str(client.id), details='{"source":"web"}'))
    await db.commit()
    await db.refresh(client)
    balance = (await _balances(db, ctx.store_id, [client.id])).get(client.id)
    return _serialize(client, balance, ctx)


@router.get("/{client_id}/transactions", response_model=list[TransactionRead])
async def client_transactions(
    client_id: UUID,
    ctx: TenantContext = Depends(require_permission("view_debts", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    client = await db.scalar(select(Client).where(Client.id == client_id, Client.store_id == ctx.store_id))
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    result = await db.scalars(
        select(FinancialTransaction)
        .where(FinancialTransaction.store_id == ctx.store_id, FinancialTransaction.client_id == client_id)
        .order_by(FinancialTransaction.created_at.desc())
        .limit(500)
    )
    return result.all()


@router.get("/{client_id}", response_model=ClientRead)
async def get_client(
    client_id: UUID,
    ctx: TenantContext = Depends(require_permission("view_customers", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    client = await db.scalar(select(Client).where(Client.id == client_id, Client.store_id == ctx.store_id, Client.is_active.is_(True)))
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    balance = (await _balances(db, ctx.store_id, [client.id])).get(client.id)
    return _serialize(client, balance, ctx)


@router.delete("/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_client(
    client_id: UUID,
    ctx: TenantContext = Depends(require_permission("delete_customer", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    client = await db.scalar(select(Client).where(Client.id == client_id, Client.store_id == ctx.store_id, Client.is_active.is_(True)))
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    client.is_active = False
    if not client.legacy_id:
        client.legacy_id = f"web-{uuid4()}"
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
        payload={"name": client.name, "phone": client.phone, "note": client.note,
                 "address": client.address, "folder": client.folder or "Arxiv",
                 "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                 "opening_balances": {}}, is_deleted=True,
    )
    db.add(AuditLog(store_id=ctx.store_id, actor_user_id=ctx.user_id, action="client.archived", entity_type="client", entity_id=str(client.id), details='{"source":"web"}'))
    await db.commit()
    return None
