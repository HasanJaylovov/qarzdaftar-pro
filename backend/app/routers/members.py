import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import Membership, Role, User
from app.schemas import MemberBlockUpdate, MemberCreate, MemberRead
from app.security import hash_password
from app.tenancy import TenantContext, require_permission, require_roles

router = APIRouter(prefix="/members", tags=["members"])


@router.get("", response_model=list[MemberRead])
async def list_members(ctx: TenantContext = Depends(require_permission("view_employees")), db: AsyncSession = Depends(get_db)):
    result = await db.scalars(select(Membership).where(Membership.store_id == ctx.store_id).order_by(Membership.created_at))
    return result.all()


@router.post("", response_model=MemberRead, status_code=status.HTTP_201_CREATED)
async def create_member(payload: MemberCreate, ctx: TenantContext = Depends(require_permission("manage_employees")), db: AsyncSession = Depends(get_db)):
    phone = payload.phone.strip()
    existing = await db.scalar(select(User).where(User.phone == phone))
    if existing:
        raise HTTPException(status_code=409, detail="Phone number is already registered")
    user = User(phone=phone, full_name=payload.full_name.strip(), password_hash=hash_password(payload.password))
    try:
        db.add(user)
        await db.flush()
        membership = Membership(
            store_id=ctx.store_id,
            user_id=user.id,
            role=Role(payload.role),
            permissions=json.dumps(payload.permissions, separators=(",", ":"), sort_keys=True),
        )
        db.add(membership)
        await db.commit()
        await db.refresh(membership)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Employee could not be created")
    return membership


@router.patch("/{membership_id}/block", response_model=MemberRead)
async def set_member_block(
    membership_id: UUID,
    payload: MemberBlockUpdate,
    ctx: TenantContext = Depends(require_permission("manage_employees")),
    db: AsyncSession = Depends(get_db),
):
    membership = await db.scalar(
        select(Membership).where(Membership.id == membership_id, Membership.store_id == ctx.store_id)
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Employee membership not found")
    if membership.role == Role.owner:
        raise HTTPException(status_code=400, detail="The owner account cannot be blocked here")
    membership.is_blocked = payload.is_blocked
    await db.commit()
    await db.refresh(membership)
    return membership
