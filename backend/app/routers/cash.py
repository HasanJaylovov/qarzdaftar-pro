from decimal import Decimal
from uuid import UUID, uuid4
import json
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import AuditLog, CashEntry
from app.tenancy import TenantContext, require_permission, require_roles, require_tenant

router = APIRouter(prefix="/cash", tags=["cash"])

class CashEntryCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    direction: str = Field(pattern="^(in|out)$")
    category: str = Field(min_length=2, max_length=80)
    note: str | None = None

class CashEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    amount: Decimal
    direction: str
    category: str
    note: str | None

class CashSummary(BaseModel):
    total_in: Decimal
    total_out: Decimal
    balance: Decimal

@router.get("/summary", response_model=CashSummary)
async def cash_summary(ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))), db: AsyncSession = Depends(get_db)):
    incoming = await db.scalar(select(func.coalesce(func.sum(CashEntry.amount), 0)).where(CashEntry.store_id == ctx.store_id, CashEntry.direction == "in"))
    outgoing = await db.scalar(select(func.coalesce(func.sum(CashEntry.amount), 0)).where(CashEntry.store_id == ctx.store_id, CashEntry.direction == "out"))
    total_in, total_out = Decimal(incoming), Decimal(outgoing)
    return CashSummary(total_in=total_in, total_out=total_out, balance=total_in-total_out)

@router.get("/entries", response_model=list[CashEntryRead])
async def list_cash_entries(ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))), db: AsyncSession = Depends(get_db)): 
    result = await db.scalars(select(CashEntry).where(CashEntry.store_id == ctx.store_id).order_by(CashEntry.created_at.desc()).limit(500))
    return result.all()

@router.post("/entries", response_model=CashEntryRead, status_code=status.HTTP_201_CREATED)
async def create_cash_entry(payload: CashEntryCreate, ctx: TenantContext = Depends(require_permission("cash_operations", default_roles=("manager", "cashier"))), db: AsyncSession = Depends(get_db)):
    entry_id = uuid4()
    entry = CashEntry(id=entry_id, store_id=ctx.store_id, amount=payload.amount, direction=payload.direction, category=payload.category.strip(), note=payload.note, created_by=ctx.user_id)
    db.add(entry)
    db.add(AuditLog(store_id=ctx.store_id, actor_user_id=ctx.user_id, action=f"cash.{payload.direction}", entity_type="cash_entry", entity_id=str(entry_id), details=json.dumps({"category": payload.category})))
    await db.commit()
    await db.refresh(entry)
    return entry
