from decimal import Decimal
from datetime import datetime
from uuid import UUID, uuid4
import json

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    AuditLog, CashEntry, CashRegister, Client, FinancialTransaction,
    PosSale, PosSaleItem, PosSalePayment, Product, SmsOutbox, Store,
    SyncChange, SyncRecord,
)
from app.tenancy import TenantContext, require_permission
from app.sync_feed import publish_sync_change

router = APIRouter(prefix="/pos", tags=["POS"])


class SaleItemIn(BaseModel):
    product_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)


class SalePaymentIn(BaseModel):
    method: str = Field(pattern="^(cash|card|debt)$")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)


class SaleCreate(BaseModel):
    items: list[SaleItemIn] = Field(min_length=1, max_length=100)
    payments: list[SalePaymentIn] = Field(min_length=1, max_length=3)
    client_id: UUID | None = None
    register_id: UUID
    note: str | None = Field(default=None, max_length=500)


class SaleItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_id: UUID
    product_name: str
    sku: str | None
    unit: str
    quantity: Decimal
    unit_price: Decimal
    unit_cost: Decimal
    line_total: Decimal


class SalePaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    method: str
    amount: Decimal


class SaleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    receipt_no: str
    total: Decimal
    currency: str
    status: str
    client_id: UUID | None
    register_id: UUID
    created_at: datetime
    items: list[SaleItemRead]
    payments: list[SalePaymentRead]


@router.post("/sales", response_model=SaleRead, status_code=status.HTTP_201_CREATED)
async def create_sale(
    payload: SaleCreate,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_permission("pos_sell", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    if not idempotency_key or len(idempotency_key) > 100:
        raise HTTPException(status_code=400, detail="A valid Idempotency-Key header is required")

    existing = await db.scalar(select(PosSale).where(
        PosSale.store_id == ctx.store_id,
        PosSale.idempotency_key == idempotency_key,
    ))
    if existing:
        return existing

    register = await db.scalar(select(CashRegister).where(
        CashRegister.id == payload.register_id,
        CashRegister.store_id == ctx.store_id,
        CashRegister.is_active.is_(True),
    ))
    if register is None:
        raise HTTPException(status_code=404, detail="Faol kassa topilmadi")

    client = None
    if payload.client_id:
        client = await db.scalar(select(Client).where(
            Client.id == payload.client_id,
            Client.store_id == ctx.store_id,
            Client.is_active.is_(True),
        ))
        if client is None:
            raise HTTPException(status_code=404, detail="Mijoz topilmadi")

    debt_total = sum((p.amount for p in payload.payments if p.method == "debt"), Decimal("0"))
    if debt_total > 0 and client is None:
        raise HTTPException(status_code=422, detail="Nasiya uchun mijoz tanlanishi shart")

    if len({p.method for p in payload.payments}) != len(payload.payments):
        raise HTTPException(status_code=422, detail="Har bir to‘lov turi faqat bir marta kiritiladi")

    store = await db.scalar(select(Store).where(Store.id == ctx.store_id))
    currency = store.currency if store else "UZS"

    if len({item.product_id for item in payload.items}) != len(payload.items):
        raise HTTPException(status_code=422, detail="Bir mahsulot savatda bir qatorda bo‘lishi kerak")

    # Serialize POS feed writes with offline sync pushes so pull cursors stay ordered.
    await db.scalar(select(Store).where(Store.id == ctx.store_id).with_for_update())

    product_ids = sorted({item.product_id for item in payload.items}, key=str)
    products = await db.scalars(
        select(Product).where(
            Product.id.in_(product_ids),
            Product.store_id == ctx.store_id,
            Product.is_active.is_(True),
        ).order_by(Product.id).with_for_update()
    )
    product_map = {p.id: p for p in products.all()}
    if len(product_map) != len(product_ids):
        raise HTTPException(status_code=404, detail="Savdodagi mahsulotlardan biri topilmadi")

    total = Decimal("0")
    prepared = []
    for item in payload.items:
        product = product_map[item.product_id]
        if product.quantity < item.quantity:
            raise HTTPException(status_code=409, detail=f"{product.name}: omborda yetarli qoldiq yo‘q")
        line_total = (product.sale_price * item.quantity).quantize(Decimal("0.01"))
        total += line_total
        prepared.append((product, item.quantity, line_total))

    paid_total = sum((p.amount for p in payload.payments), Decimal("0"))
    if paid_total != total:
        raise HTTPException(status_code=422, detail="To‘lovlar yig‘indisi savdo jami bilan teng bo‘lishi kerak")

    sale_id = uuid4()
    receipt_no = f"QF-{sale_id.hex[:10].upper()}"
    sale = PosSale(
        id=sale_id, store_id=ctx.store_id, register_id=register.id,
        client_id=client.id if client else None, receipt_no=receipt_no,
        idempotency_key=idempotency_key, total=total, currency=currency,
        status="completed", note=payload.note, created_by=ctx.user_id,
    )
    db.add(sale)

    for product, quantity, line_total in prepared:
        unit_price = product.sale_price
        unit_cost = product.cost_price
        product.quantity -= quantity
        # Publish the new stock level to every registered Android device.
        product_sync_id = product.local_id or f"web-{product.id}"
        if product.local_id is None:
            product.local_id = product_sync_id
        current_sync = await db.scalar(select(SyncRecord).where(
            SyncRecord.store_id == ctx.store_id,
            SyncRecord.entity_type == "product",
            SyncRecord.local_id == product_sync_id,
        ).with_for_update())
        sync_payload = {
            "name": product.name,
            "barcode": product.barcode,
            "sku": product.sku,
            "quantity": str(product.quantity),
            "unit": product.unit,
            "cost_price": str(product.cost_price),
            "sale_price": str(product.sale_price),
            "currency": product.currency,
            "supplier": product.supplier,
        }
        sync_version = current_sync.version + 1 if current_sync else 1
        if current_sync is None:
            db.add(SyncRecord(
                store_id=ctx.store_id, entity_type="product",
                local_id=product_sync_id, payload=sync_payload,
                version=sync_version, is_deleted=False,
            ))
        else:
            current_sync.payload = sync_payload
            current_sync.version = sync_version
            current_sync.is_deleted = False
        db.add(SyncChange(
            store_id=ctx.store_id, entity_type="product",
            local_id=product_sync_id, version=sync_version,
            payload=sync_payload, is_deleted=False,
        ))
        db.add(PosSaleItem(
            id=uuid4(), sale_id=sale_id, store_id=ctx.store_id,
            product_id=product.id, product_name=product.name, sku=product.sku,
            unit=product.unit, quantity=quantity, unit_price=unit_price,
            unit_cost=unit_cost, line_total=line_total,
        ))

    for payment in payload.payments:
        db.add(PosSalePayment(
            id=uuid4(), sale_id=sale_id, store_id=ctx.store_id,
            method=payment.method, amount=payment.amount,
        ))
        if payment.method in ("cash", "card"):
            cash_entry_id = uuid4()
            cash_local_id = str(cash_entry_id)
            cash_entry = CashEntry(
                id=cash_entry_id, store_id=ctx.store_id, register_id=register.id,
                local_id=cash_local_id, amount=payment.amount, currency=currency,
                direction="in", category="POS savdo", payment_type=payment.method,
                note=f"Chek {receipt_no}", created_by=ctx.user_id,
            )
            db.add(cash_entry)
            cash_payload = {
                "register_id": str(register.id), "amount": str(payment.amount),
                "currency": currency, "direction": "in", "category": "POS savdo",
                "payment_type": payment.method, "note": f"Chek {receipt_no}",
                "date": datetime.now().astimezone().isoformat(), "creator_label": "POS",
            }
            db.add(SyncRecord(
                store_id=ctx.store_id, entity_type="cash_entry", local_id=cash_local_id,
                payload=cash_payload, version=1, is_deleted=False,
            ))
            db.add(SyncChange(
                store_id=ctx.store_id, entity_type="cash_entry", local_id=cash_local_id,
                payload=cash_payload, version=1, is_deleted=False,
            ))
        elif payment.method == "debt" and client:
            # Ensure the customer identity is present in the feed before the
            # append-only financial transaction so Android can resolve the link.
            if not client.legacy_id:
                client.legacy_id = f"web-{uuid4()}"
            await publish_sync_change(
                db, store_id=ctx.store_id, entity_type="client", local_id=client.legacy_id,
                payload={"name": client.name, "phone": client.phone, "note": client.note,
                         "address": client.address, "folder": client.folder or "Barchasi",
                         "due_date": client.due_date, "is_supplier": bool(client.is_supplier),
                         "opening_balances": {}},
            )
            tx_id = uuid4()
            transaction_local_id = str(tx_id)
            db.add(FinancialTransaction(
                id=tx_id, store_id=ctx.store_id, client_id=client.id,
                amount=payment.amount, currency=currency, kind="debt",
                idempotency_key=f"pos:{sale_id}:debt", legacy_tx_id=transaction_local_id,
                created_by=ctx.user_id, note=f"POS nasiya · {receipt_no}",
            ))
            transaction_payload = {
                "client_local_id": client.legacy_id,
                "amount": str(payment.amount), "currency": currency, "kind": "debt",
                "date": datetime.now().astimezone().isoformat(),
                "note": f"POS nasiya · {receipt_no}", "status": "Faol",
                "person_name": client.name, "person_phone": client.phone or "",
                "is_supplier": bool(client.is_supplier), "sms_enabled": False,
            }
            db.add(SyncRecord(
                store_id=ctx.store_id, entity_type="transaction", local_id=transaction_local_id,
                payload=transaction_payload, version=1, is_deleted=False,
            ))
            db.add(SyncChange(
                store_id=ctx.store_id, entity_type="transaction", local_id=transaction_local_id,
                payload=transaction_payload, version=1, is_deleted=False,
            ))
            if client.phone and client.phone.strip():
                db.add(SmsOutbox(
                    id=uuid4(), store_id=ctx.store_id, transaction_id=tx_id,
                    phone=client.phone.strip(),
                    message=(f"QarzFy: {store.name if store else 'Do‘kon'}da "
                             f"{receipt_no} chek bo‘yicha {payment.amount} {currency} "
                             "nasiya qarz yozildi. Savollar bo‘lsa, do‘kon bilan bog‘laning."),
                    status="queued",
                ))

    db.add(AuditLog(
        store_id=ctx.store_id, actor_user_id=ctx.user_id,
        action="pos.sale", entity_type="pos_sale", entity_id=str(sale_id),
        details=json.dumps({"receipt_no": receipt_no, "total": str(total),
                            "currency": currency, "register_id": str(register.id)}),
    ))
    try:
        await db.commit()
        await db.refresh(sale)
        await db.refresh(sale, attribute_names=["items", "payments"])
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(PosSale).where(
            PosSale.store_id == ctx.store_id,
            PosSale.idempotency_key == idempotency_key,
        ))
        if existing:
            return existing
        raise HTTPException(status_code=409, detail="Savdoni saqlashda ziddiyat yuz berdi")
    return sale


@router.get("/sales", response_model=list[SaleRead])
async def list_sales(
    ctx: TenantContext = Depends(require_permission("view_pos_sales", default_roles=("manager", "cashier"))),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(PosSale).where(PosSale.store_id == ctx.store_id)
        .order_by(PosSale.created_at.desc()).limit(200)
    )
    return rows.all()
