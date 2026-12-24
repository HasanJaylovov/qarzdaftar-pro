from decimal import Decimal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import AuditLog, Product
from app.tenancy import TenantContext, require_permission, require_tenant

router = APIRouter(prefix="/products", tags=["inventory"])

class ProductCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    sku: str | None = Field(default=None, max_length=80)
    barcode: str | None = Field(default=None, max_length=100)
    unit: str = Field(default="dona", min_length=1, max_length=24)
    quantity: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=3)
    sale_price: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=2)

class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    sku: str | None
    barcode: str | None
    unit: str
    quantity: Decimal
    sale_price: Decimal
    is_active: bool

class StockAdjustment(BaseModel):
    delta: Decimal = Field(max_digits=18, decimal_places=3)
    reason: str = Field(min_length=2, max_length=160)

    @model_validator(mode="after")
    def delta_must_not_be_zero(self):
        if self.delta == 0:
            raise ValueError("delta must not be zero")
        return self

@router.get("", response_model=list[ProductRead])
async def list_products(ctx: TenantContext = Depends(require_permission("view_products", default_roles=("manager", "cashier"))), db: AsyncSession = Depends(get_db)): 
    result = await db.scalars(select(Product).where(Product.store_id == ctx.store_id, Product.is_active.is_(True)).order_by(Product.name).limit(500))
    return result.all()

@router.post("", response_model=ProductRead, status_code=201)
async def create_product(payload: ProductCreate, ctx: TenantContext = Depends(require_permission("manage_products", default_roles=("manager",))), db: AsyncSession = Depends(get_db)):
    product = Product(store_id=ctx.store_id, name=payload.name.strip(), sku=payload.sku, barcode=payload.barcode, unit=payload.unit, quantity=payload.quantity, sale_price=payload.sale_price)
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product

@router.post("/{product_id}/adjust", response_model=ProductRead)
async def adjust_stock(product_id: UUID, payload: StockAdjustment, ctx: TenantContext = Depends(require_permission("manage_products", default_roles=("manager",))), db: AsyncSession = Depends(get_db)):
    product = await db.scalar(select(Product).where(Product.id == product_id, Product.store_id == ctx.store_id, Product.is_active.is_(True)).with_for_update())
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    new_quantity = product.quantity + payload.delta
    if new_quantity < 0:
        raise HTTPException(status_code=409, detail="Stock quantity cannot become negative")
    product.quantity = new_quantity
    import json
    db.add(AuditLog(store_id=ctx.store_id, actor_user_id=ctx.user_id, action="inventory.adjust", entity_type="product", entity_id=str(product.id), details=json.dumps({"reason": payload.reason, "delta": str(payload.delta)})))
    await db.commit()
    await db.refresh(product)
    return product
