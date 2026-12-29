from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db import get_db
from app.models import CashRegister, Membership, Role, Store, User
from app.schemas import AuthResponse, LoginRequest, OwnerRegister, RefreshRequest, StoreChoice
from app.security import DUMMY_HASH, create_access_token, create_refresh_token, decode_refresh_token, hash_password, verify_password
from app.services.legacy_admin import (
    LegacyAdminClient,
    LegacyAdminNotConfigured,
    LegacyAdminRejected,
    LegacyAdminUnavailable,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
SUBSCRIPTION_CACHE_TTL = timedelta(minutes=5)


def _phone_digits(value: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    if len(digits) == 9:
        return "998" + digits
    if len(digits) == 12 and digits.startswith("998"):
        return digits
    return digits


async def _find_user_by_phone(db: AsyncSession, phone: str) -> User | None:
    """Match legacy phone formatting variants without creating a second account."""
    digits = _phone_digits(phone)
    stored_digits = func.regexp_replace(User.phone, r"\D", "", "g")
    phone_match = stored_digits == digits
    if digits.startswith("998") and len(digits) == 12:
        # V11/V25 accounts may have been saved as a local 9-digit number.
        phone_match = or_(phone_match, stored_digits == digits[3:])
    return await db.scalar(select(User).where(phone_match).limit(1))


def _auth_response(user: User, membership: Membership) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id, membership.store_id, membership.role.value),
        refresh_token=create_refresh_token(user.id, membership.store_id, membership.role.value),
        expires_in=settings.access_token_minutes * 60,
        refresh_expires_in=settings.refresh_token_days * 86400,
        user_id=user.id,
        store_id=membership.store_id,
        role=membership.role.value,
    )


def _legacy_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Subscription service is temporarily unavailable; please retry",
    )


async def _link_store_to_legacy(
    db: AsyncSession,
    store: Store,
    phone: str,
) -> None:
    """Idempotently create the canonical Developer Admin store and cache its plan."""
    try:
        client = LegacyAdminClient()
        legacy_store_id = await client.create_store(
            external_ref=store.id,
            store_name=store.name,
            phone=phone,
            category="Umumiy",
        )
        subscription = await client.get_subscription(legacy_store_id)
    except (LegacyAdminNotConfigured, LegacyAdminRejected, LegacyAdminUnavailable):
        # The V25 account/store was committed as inactive before the network call.
        # Retrying registration with the same phone resumes using the same store UUID.
        await db.rollback()
        raise _legacy_error()

    store.legacy_admin_store_id = legacy_store_id
    store.legacy_subscription_active = subscription.active
    store.legacy_subscription_expiry_millis = subscription.expiry_millis
    store.legacy_subscription_checked_at = datetime.now(timezone.utc)
    store.is_active = subscription.active
    await db.commit()
    await db.refresh(store)

    if not subscription.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The store subscription is not active",
        )


async def _refresh_subscription_if_needed(
    db: AsyncSession,
    store: Store,
) -> bool:
    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    checked_at = store.legacy_subscription_checked_at
    cache_is_fresh = (
        checked_at is not None
        and checked_at >= now - SUBSCRIPTION_CACHE_TTL
        and store.legacy_subscription_active is not None
    )
    if cache_is_fresh:
        expiry_ok = (
            store.legacy_subscription_expiry_millis is not None
            and store.legacy_subscription_expiry_millis > now_ms
        )
        store.is_active = bool(store.legacy_subscription_active and expiry_ok)
        return store.is_active

    if not store.legacy_admin_store_id:
        return False

    try:
        subscription = await LegacyAdminClient().get_subscription(
            store.legacy_admin_store_id
        )
    except (LegacyAdminNotConfigured, LegacyAdminRejected, LegacyAdminUnavailable):
        raise _legacy_error()

    store.legacy_subscription_active = subscription.active
    store.legacy_subscription_expiry_millis = subscription.expiry_millis
    store.legacy_subscription_checked_at = now
    store.is_active = subscription.active
    await db.commit()
    return subscription.active


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register_owner(payload: OwnerRegister, db: AsyncSession = Depends(get_db)):
    existing_user = await _find_user_by_phone(db, payload.phone)

    if existing_user:
        # A previous attempt may have created the V25 account but lost contact
        # with PythonAnywhere. A correct-password retry resumes that same store.
        if settings.legacy_admin_enabled and verify_password(
            payload.password, existing_user.password_hash
        ):
            pending = await db.scalar(
                select(Store)
                .join(Membership, Membership.store_id == Store.id)
                .where(
                    Membership.user_id == existing_user.id,
                    Membership.role == Role.owner,
                    Store.legacy_admin_store_id.is_(None),
                    Store.is_active.is_(False),
                )
                .order_by(Store.created_at.desc())
            )
            if pending is not None:
                await _link_store_to_legacy(db, pending, existing_user.phone)
                membership = await db.scalar(
                    select(Membership).where(
                        Membership.user_id == existing_user.id,
                        Membership.store_id == pending.id,
                    )
                )
                if membership is not None:
                    return _auth_response(existing_user, membership)
        raise HTTPException(status_code=409, detail="Phone number is already registered")

    user = User(
        phone=payload.phone,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    store = Store(
        name=payload.store_name.strip(),
        currency="UZS",
        # When the bridge is enabled, keep the store blocked until PythonAnywhere
        # confirms the canonical store and its subscription.
        is_active=not settings.legacy_admin_enabled,
    )
    try:
        db.add_all([user, store])
        await db.flush()
        membership = Membership(store_id=store.id, user_id=user.id, role=Role.owner)
        db.add(membership)
        db.add(CashRegister(store_id=store.id, name="Asosiy kassa", is_default=True, is_active=True, created_by=user.id))
        await db.commit()
        await db.refresh(user)
        await db.refresh(membership)
        await db.refresh(store)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Account could not be created")

    if settings.legacy_admin_enabled:
        await _link_store_to_legacy(db, store, user.phone)

    return _auth_response(user, membership)


@router.post("/login", response_model=AuthResponse | list[StoreChoice])
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await _find_user_by_phone(db, payload.phone)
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
        )
        .order_by(Store.name)
    )
    memberships = result.all()

    if settings.legacy_admin_enabled:
        active_memberships = []
        for membership, store in memberships:
            if await _refresh_subscription_if_needed(db, store):
                active_memberships.append((membership, store))
        memberships = active_memberships
    else:
        memberships = [
            (membership, store)
            for membership, store in memberships
            if store.is_active
        ]

    if not memberships:
        raise HTTPException(status_code=403, detail="No active store subscription")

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


@router.post("/refresh", response_model=AuthResponse)
async def refresh_session(payload: RefreshRequest, db: AsyncSession = Depends(get_db)):
    unauthorized = HTTPException(status_code=401, detail="Refresh session is invalid or expired")
    try:
        claims = decode_refresh_token(payload.refresh_token)
        user_id, store_id = UUID(claims["sub"]), UUID(claims["store_id"])
    except Exception:
        raise unauthorized

    result = await db.execute(
        select(User, Membership, Store)
        .join(Membership, Membership.user_id == User.id)
        .join(Store, Store.id == Membership.store_id)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            Membership.store_id == store_id,
            Membership.is_blocked.is_(False),
        )
    )
    row = result.first()
    if row is None:
        raise unauthorized
    user, membership, store = row

    if settings.legacy_admin_enabled:
        if not await _refresh_subscription_if_needed(db, store):
            raise HTTPException(status_code=403, detail="No active store subscription")
    elif not store.is_active:
        raise HTTPException(status_code=403, detail="No active store subscription")

    return _auth_response(user, membership)
