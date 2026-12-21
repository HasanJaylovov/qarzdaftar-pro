from decimal import Decimal
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import Client, FinancialTransaction
from app.tenancy import TenantContext, require_permission

router = APIRouter(prefix="/reports", tags=["reports"])

class StoreSummary(BaseModel):
    clients_count: int
    total_debt: Decimal
    total_payments: Decimal
    outstanding_balance: Decimal

@router.get("/summary", response_model=StoreSummary)
async def store_summary(ctx: TenantContext = Depends(require_permission("view_reports", default_roles=("manager",))), db: AsyncSession = Depends(get_db)):
    clients_count = await db.scalar(select(func.count(Client.id)).where(Client.store_id == ctx.store_id))
    totals = await db.execute(
        select(
            func.coalesce(func.sum(case((FinancialTransaction.kind == "debt", FinancialTransaction.amount), else_=0)), 0),
            func.coalesce(func.sum(case((FinancialTransaction.kind == "payment", FinancialTransaction.amount), else_=0)), 0),
        ).where(FinancialTransaction.store_id == ctx.store_id)
    )
    debt, payments = totals.one()
    debt, payments = Decimal(debt), Decimal(payments)
    return StoreSummary(clients_count=int(clients_count or 0), total_debt=debt, total_payments=payments, outstanding_balance=debt-payments)
