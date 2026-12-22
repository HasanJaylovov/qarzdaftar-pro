from decimal import Decimal
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import Client, ClientOpeningBalance, FinancialTransaction, Store
from app.tenancy import TenantContext, require_permission

router = APIRouter(prefix="/reports", tags=["reports"])


class CurrencyTotals(BaseModel):
    currency: str
    total_debt: Decimal
    total_payments: Decimal
    outstanding_balance: Decimal


class StoreSummary(BaseModel):
    clients_count: int
    # Scalar totals are for the store's configured base currency only.
    total_debt: Decimal
    total_payments: Decimal
    outstanding_balance: Decimal
    currency_totals: list[CurrencyTotals]


@router.get("/summary", response_model=StoreSummary)
async def store_summary(
    ctx: TenantContext = Depends(require_permission("view_reports", default_roles=("manager",))),
    db: AsyncSession = Depends(get_db),
):
    store = await db.scalar(select(Store).where(Store.id == ctx.store_id))
    base_currency = store.currency if store else "UZS"
    clients_count = await db.scalar(
        select(func.count(Client.id)).where(Client.store_id == ctx.store_id, Client.is_active.is_(True))
    )
    totals = await db.execute(
        select(
            FinancialTransaction.currency,
            func.coalesce(func.sum(case((FinancialTransaction.kind == "debt", FinancialTransaction.amount), else_=0)), 0),
            func.coalesce(func.sum(case((FinancialTransaction.kind == "payment", FinancialTransaction.amount), else_=0)), 0),
        )
        .where(FinancialTransaction.store_id == ctx.store_id)
        .group_by(FinancialTransaction.currency)
    )
    by_currency = {}
    for currency, debt_value, payment_value in totals.all():
        debt, payments = Decimal(debt_value), Decimal(payment_value)
        by_currency[currency] = CurrencyTotals(
            currency=currency,
            total_debt=debt,
            total_payments=payments,
            outstanding_balance=debt - payments,
        )
    opening_totals = await db.execute(
        select(
            ClientOpeningBalance.currency,
            func.coalesce(func.sum(ClientOpeningBalance.amount), 0),
        )
        .where(ClientOpeningBalance.store_id == ctx.store_id)
        .group_by(ClientOpeningBalance.currency)
    )
    for currency, opening_amount in opening_totals.all():
        existing = by_currency.get(currency, CurrencyTotals(
            currency=currency,
            total_debt=Decimal("0"),
            total_payments=Decimal("0"),
            outstanding_balance=Decimal("0"),
        ))
        debt = existing.total_debt + Decimal(opening_amount)
        by_currency[currency] = CurrencyTotals(
            currency=currency,
            total_debt=debt,
            total_payments=existing.total_payments,
            outstanding_balance=debt - existing.total_payments,
        )
    base = by_currency.get(base_currency, CurrencyTotals(
        currency=base_currency, total_debt=Decimal("0"),
        total_payments=Decimal("0"), outstanding_balance=Decimal("0"),
    ))
    return StoreSummary(
        clients_count=int(clients_count or 0),
        total_debt=base.total_debt,
        total_payments=base.total_payments,
        outstanding_balance=base.outstanding_balance,
        currency_totals=sorted(by_currency.values(), key=lambda item: item.currency),
    )
