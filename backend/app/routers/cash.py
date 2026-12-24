from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import AuditLog, CashEntry, CashRegister, Store
from app.sync_feed import publish_sync_change
from app.tenancy import TenantContext, require_permission

router = APIRouter(prefix="/cash", tags=["cash"])


class CashEntryCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    register_id: UUID | None = None
    currency: str | None = Field(default=None, pattern="^(UZS|USD)$")
    direction: str = Field(pattern="^(in|out)$")
    category: str = Field(min_length=2, max_length=80)
    note: str | None = None


class CashEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    register_id: UUID
    amount: Decimal
    currency: str
    direction: str
    category: str
    note: str | None


class CashCurrencyTotals(BaseModel):
    currency: str
    total_in: Decimal
    total_out: Decimal
    balance: Decimal


class CashSummary(BaseModel):
    total_in: Decimal
    total_out: Decimal
    balance: Decimal
    currency_totals: list[CashCurrencyTotals]


@router.get("/summary", response_model=CashSummary)
async def cash_summary(
    register_id: UUID | None = Query(default=None),
    ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    store = await db.scalar(select(Store).where(Store.id == ctx.store_id))
    base_currency = store.currency if store else "UZS"
    statement = select(
        CashEntry.currency,
        func.coalesce(func.sum(case((CashEntry.direction == "in", CashEntry.amount), else_=0)), 0),
        func.coalesce(func.sum(case((CashEntry.direction == "out", CashEntry.amount), else_=0)), 0),
    ).where(CashEntry.store_id == ctx.store_id)
    if register_id is not None:
        register = await db.scalar(select(CashRegister).where(
            CashRegister.id == register_id,
            CashRegister.store_id == ctx.store_id,
            CashRegister.is_active.is_(True),
        ))
        if register is None:
            raise HTTPException(status_code=404, detail="Kassa topilmadi yoki faol emas")
        statement = statement.where(CashEntry.register_id == register_id)
    result = await db.execute(statement.group_by(CashEntry.currency))
    totals = []
    for currency, incoming_value, outgoing_value in result.all():
        incoming, outgoing = Decimal(incoming_value), Decimal(outgoing_value)
        totals.append(CashCurrencyTotals(
            currency=currency, total_in=incoming, total_out=outgoing,
            balance=incoming - outgoing,
        ))
    base = next((item for item in totals if item.currency == base_currency), None)
    zero = Decimal("0")
    return CashSummary(
        total_in=base.total_in if base else zero,
        total_out=base.total_out if base else zero,
        balance=base.balance if base else zero,
        currency_totals=sorted(totals, key=lambda item: item.currency),
    )


@router.get("/entries", response_model=list[CashEntryRead])
async def list_cash_entries(
    register_id: UUID | None = Query(default=None),
    ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    statement = select(CashEntry).where(CashEntry.store_id == ctx.store_id)
    if register_id is not None:
        statement = statement.where(CashEntry.register_id == register_id)
    result = await db.scalars(statement.order_by(CashEntry.created_at.desc()).limit(500))
    return result.all()


@router.post("/entries", response_model=CashEntryRead, status_code=status.HTTP_201_CREATED)
async def create_cash_entry(
    payload: CashEntryCreate,
    ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    store = await db.scalar(select(Store).where(Store.id == ctx.store_id))
    currency = payload.currency or (store.currency if store else "UZS")
    if payload.register_id is not None:
        register = await db.scalar(select(CashRegister).where(
            CashRegister.id == payload.register_id,
            CashRegister.store_id == ctx.store_id,
            CashRegister.is_active.is_(True),
        ))
    else:
        register = await db.scalar(select(CashRegister).where(
            CashRegister.store_id == ctx.store_id,
            CashRegister.is_default.is_(True),
            CashRegister.is_active.is_(True),
        ))
    if register is None:
        raise HTTPException(status_code=400, detail="Faol kassa tanlanmagan")
    entry_id = uuid4()
    local_id = str(entry_id)
    entry = CashEntry(
        id=entry_id, store_id=ctx.store_id, local_id=local_id, register_id=register.id,
        amount=payload.amount, currency=currency, direction=payload.direction,
        category=payload.category.strip(), note=payload.note,
        occurred_at=datetime.now(timezone.utc), created_by=ctx.user_id,
    )
    db.add(entry)
    await publish_sync_change(
        db, store_id=ctx.store_id, entity_type="cash_entry", local_id=local_id,
        payload={
            "register_id": str(register.id), "amount": str(payload.amount),
            "currency": currency, "direction": payload.direction,
            "category": payload.category.strip(), "payment_type": "cash",
            "note": payload.note, "date": entry.occurred_at.isoformat(),
            "creator_label": "Web kassa",
        },
    )
    db.add(AuditLog(
        store_id=ctx.store_id, actor_user_id=ctx.user_id,
        action=f"cash.{payload.direction}", entity_type="cash_entry",
        entity_id=str(entry_id),
        details=json.dumps({"category": payload.category, "currency": currency, "register_id": str(register.id)}),
    ))
    await db.commit()
    await db.refresh(entry)
    return entry
