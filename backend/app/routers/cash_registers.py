from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import CashRegister
from app.tenancy import TenantContext, require_roles

router = APIRouter(prefix="/cash-registers", tags=["cash registers"])


class CashRegisterCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str | None = Field(default=None, max_length=40)


class CashRegisterUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    is_active: bool | None = None


class CashRegisterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code: str | None
    is_default: bool
    is_active: bool


@router.get("", response_model=list[CashRegisterRead])
async def list_cash_registers(
    ctx: TenantContext = Depends(require_roles("owner", "manager", "cashier")),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(CashRegister)
        .where(CashRegister.store_id == ctx.store_id)
        .order_by(CashRegister.is_default.desc(), CashRegister.created_at, CashRegister.name)
    )
    return rows.all()


@router.post("", response_model=CashRegisterRead, status_code=status.HTTP_201_CREATED)
async def create_cash_register(
    payload: CashRegisterCreate,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    name = payload.name.strip()
    exists = await db.scalar(select(CashRegister.id).where(
        CashRegister.store_id == ctx.store_id,
        CashRegister.name == name,
    ))
    if exists:
        raise HTTPException(status_code=409, detail="Bu nomdagi kassa allaqachon mavjud")
    row = CashRegister(
        id=uuid4(), store_id=ctx.store_id, name=name,
        code=payload.code.strip() if payload.code else None,
        created_by=ctx.user_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


@router.patch("/{register_id}", response_model=CashRegisterRead)
async def update_cash_register(
    register_id: UUID,
    payload: CashRegisterUpdate,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    row = await db.scalar(select(CashRegister).where(
        CashRegister.id == register_id,
        CashRegister.store_id == ctx.store_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="Kassa topilmadi")
    if payload.name is not None:
        name = payload.name.strip()
        duplicate = await db.scalar(select(CashRegister.id).where(
            CashRegister.store_id == ctx.store_id,
            CashRegister.name == name,
            CashRegister.id != row.id,
        ))
        if duplicate:
            raise HTTPException(status_code=409, detail="Bu nomdagi kassa allaqachon mavjud")
        row.name = name
    if payload.is_active is not None:
        if row.is_default and not payload.is_active:
            raise HTTPException(status_code=400, detail="Asosiy kassani o‘chirib bo‘lmaydi")
        row.is_active = payload.is_active
    await db.commit()
    await db.refresh(row)
    return row
