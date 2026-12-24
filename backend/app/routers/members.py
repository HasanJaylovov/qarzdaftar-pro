import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import AuditLog, Membership, Role, User
from app.schemas import (
    MemberBlockUpdate,
    MemberCreate,
    MemberPermissionsUpdate,
    MemberRead,
)
from app.security import hash_password
from app.tenancy import TenantContext, require_permission

router = APIRouter(prefix="/members", tags=["members"])


def _member_read(membership: Membership, user: User) -> MemberRead:
    return MemberRead(
        id=membership.id,
        user_id=user.id,
        full_name=user.full_name,
        phone="Kod orqali ulangan" if user.phone.startswith("K") else user.phone,
        role=membership.role.value,
        is_blocked=membership.is_blocked,
        permissions=membership.permissions,
    )


async def _get_member(db: AsyncSession, store_id: UUID, membership_id: UUID):
    result = await db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.id == membership_id, Membership.store_id == store_id)
    )
    return result.first()


@router.get("", response_model=list[MemberRead])
async def list_members(
    ctx: TenantContext = Depends(require_permission("view_employees")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.store_id == ctx.store_id)
        .order_by(Membership.created_at)
    )
    return [_member_read(membership, user) for membership, user in result.all()]


@router.post("", response_model=MemberRead, status_code=status.HTTP_201_CREATED)
async def create_member(
    payload: MemberCreate,
    ctx: TenantContext = Depends(require_permission("manage_employees")),
    db: AsyncSession = Depends(get_db),
):
    phone = payload.phone.strip()
    existing = await db.scalar(select(User).where(User.phone == phone))
    if existing:
        raise HTTPException(status_code=409, detail="Phone number is already registered")
    user = User(
        phone=phone,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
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
        await db.flush()
        db.add(AuditLog(
            store_id=ctx.store_id,
            actor_user_id=ctx.user_id,
            action="member.create",
            entity_type="membership",
            entity_id=str(membership.id),
            details=json.dumps({"role": payload.role, "phone": phone}),
        ))
        await db.commit()
        await db.refresh(membership)
        await db.refresh(user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Employee could not be created")
    return _member_read(membership, user)


@router.patch("/{membership_id}/block", response_model=MemberRead)
async def set_member_block(
    membership_id: UUID,
    payload: MemberBlockUpdate,
    ctx: TenantContext = Depends(require_permission("manage_employees")),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_member(db, ctx.store_id, membership_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Employee membership not found")
    membership, user = row
    if membership.role == Role.owner:
        raise HTTPException(status_code=400, detail="The owner account cannot be blocked here")
    membership.is_blocked = payload.is_blocked
    db.add(AuditLog(
        store_id=ctx.store_id,
        actor_user_id=ctx.user_id,
        action="member.block" if payload.is_blocked else "member.unblock",
        entity_type="membership",
        entity_id=str(membership.id),
        details="{}",
    ))
    await db.commit()
    await db.refresh(membership)
    return _member_read(membership, user)


@router.patch("/{membership_id}/permissions", response_model=MemberRead)
async def update_member_permissions(
    membership_id: UUID,
    payload: MemberPermissionsUpdate,
    ctx: TenantContext = Depends(require_permission("manage_employees")),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_member(db, ctx.store_id, membership_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Employee membership not found")
    membership, user = row
    if membership.role == Role.owner:
        raise HTTPException(status_code=400, detail="Owner permissions cannot be changed here")
    membership.permissions = json.dumps(
        payload.permissions, separators=(",", ":"), sort_keys=True
    )
    db.add(AuditLog(
        store_id=ctx.store_id,
        actor_user_id=ctx.user_id,
        action="member.permissions.update",
        entity_type="membership",
        entity_id=str(membership.id),
        details=json.dumps({"permissions": payload.permissions}, sort_keys=True),
    ))
    await db.commit()
    await db.refresh(membership)
    return _member_read(membership, user)
