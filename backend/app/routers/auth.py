from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db import get_db
from app.models import Membership, Role, Store, User
from app.schemas import AuthResponse, LoginRequest, OwnerRegister, StoreChoice
from app.security import DUMMY_HASH, create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])


def _auth_response(user: User, membership: Membership) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id, membership.store_id, membership.role.value),
        expires_in=settings.access_token_minutes * 60,
        user_id=user.id,
        store_id=membership.store_id,
        role=membership.role.value,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register_owner(payload: OwnerRegister, db: AsyncSession = Depends(get_db)):
    phone = payload.phone
    existing = await db.scalar(select(User.id).where(User.phone == phone))
    if existing:
        raise HTTPException(status_code=409, detail="Phone number is already registered")

    user = User(
        phone=phone,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    store = Store(name=payload.store_name.strip(), currency="UZS")
    try:
        db.add_all([user, store])
        await db.flush()
        membership = Membership(store_id=store.id, user_id=user.id, role=Role.owner)
        db.add(membership)
        await db.commit()
        await db.refresh(user)
        await db.refresh(membership)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Account could not be created")
    return _auth_response(user, membership)


@router.post("/login", response_model=AuthResponse | list[StoreChoice])
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.phone == payload.phone))
    stored_hash = user.password_hash if user else DUMMY_HASH
    password_ok = verify_password(payload.password, stored_hash)
    if user is None or not password_ok or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid phone number or password")

    result = await db.execute(
        select(Membership, Store)
        .join(Store, Store.id == Membership.store_id)
        .where(
            Membership.user_id == user.id,
            Membership.is_blocked.is_(False),
            Store.is_active.is_(True),
        )
        .order_by(Store.name)
    )
    memberships = result.all()
    if not memberships:
        raise HTTPException(status_code=403, detail="No active store membership")

    if payload.store_id is not None:
        match = next((m for m, s in memberships if m.store_id == payload.store_id), None)
        if match is None:
            raise HTTPException(status_code=403, detail="No access to the selected store")
        return _auth_response(user, match)

    if len(memberships) > 1:
        return [
            StoreChoice(store_id=m.store_id, store_name=s.name, role=m.role.value)
            for m, s in memberships
        ]
    return _auth_response(user, memberships[0][0])
