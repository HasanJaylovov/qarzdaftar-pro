from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import Client
from app.tenancy import TenantContext, require_permission, require_tenant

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

@router.get("", response_model=list[ClientRead])
async def list_clients(ctx: TenantContext = Depends(require_permission("view_customers", default_roles=("manager",))), db: AsyncSession = Depends(get_db)): 
    result = await db.scalars(select(Client).where(Client.store_id == ctx.store_id, Client.is_active.is_(True)).order_by(Client.name).limit(500))
    return result.all()

@router.post("", response_model=ClientRead, status_code=status.HTTP_201_CREATED)
async def create_client(payload: ClientCreate, ctx: TenantContext = Depends(require_permission("add_customer", default_roles=("manager",))), db: AsyncSession = Depends(get_db)):
    client = Client(store_id=ctx.store_id, name=payload.name.strip(), phone=payload.phone.strip() if payload.phone else None, note=payload.note)
    db.add(client)
    await db.commit()
    await db.refresh(client)
    return client

@router.get("/{client_id}", response_model=ClientRead)
async def get_client(client_id: UUID, ctx: TenantContext = Depends(require_permission("view_customers", default_roles=("manager",))), db: AsyncSession = Depends(get_db)): 
    client = await db.scalar(select(Client).where(Client.id == client_id, Client.store_id == ctx.store_id, Client.is_active.is_(True)))
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    return client
