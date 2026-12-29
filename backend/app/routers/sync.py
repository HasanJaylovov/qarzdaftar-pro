import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db import get_db
from app.models import AuditLog, DevicePairingChallenge, Membership, Role, Store, SyncChange, SyncDevice, SyncEntityIdentity, SyncOperation, SyncRecord, User
from app.schemas import AuthResponse
from app.security import create_access_token, create_refresh_token, hash_password
from app.sync_projection import project_sync_operation
from app.sync_validation import validate_sync_payload
from app.tenancy import TenantContext, has_permission, require_roles, require_tenant

router = APIRouter(prefix="/sync", tags=["offline sync"])
_ALLOWED_ENTITIES = {"client", "transaction", "product", "cash_entry", "employee"}
_MAX_BATCH = 100


class PairingCodeRead(BaseModel):
    code: str
    expires_at: datetime


class DevicePairRequest(BaseModel):
    code: str = Field(min_length=8, max_length=16, pattern="^[A-Z2-9]+$")
    device_id: UUID
    app_version: str = Field(min_length=1, max_length=40)
    device_name: str | None = Field(default=None, max_length=120)


class DeviceRegister(BaseModel):
    device_id: UUID
    app_version: str = Field(min_length=1, max_length=40)
    device_name: str | None = Field(default=None, max_length=120)


class DeviceRead(BaseModel):
    device_id: UUID
    app_version: str
    device_name: str | None
    registered: bool


class DeviceAdminRead(BaseModel):
    device_id: UUID
    user_id: UUID
    app_version: str
    device_name: str | None
    is_revoked: bool
    last_seen_at: datetime


class SyncOperationInput(BaseModel):
    operation_id: UUID
    entity_type: str = Field(pattern="^(client|transaction|product|cash_entry|employee)$")
    local_id: str = Field(min_length=1, max_length=80)
    action: Literal["upsert", "delete"]
    expected_version: int = Field(ge=0)
    payload: dict = Field(default_factory=dict)


class PushRequest(BaseModel):
    device_id: UUID
    operations: list[SyncOperationInput] = Field(min_length=1, max_length=_MAX_BATCH)


class OperationResult(BaseModel):
    operation_id: UUID
    status: Literal["accepted", "already_applied", "conflict", "rejected"]
    entity_type: str
    local_id: str
    version: int | None = None
    error: str | None = None


class PushResponse(BaseModel):
    results: list[OperationResult]


class ChangeRead(BaseModel):
    sequence: int
    source_device_id: UUID | None = None
    entity_type: str
    local_id: str
    version: int
    payload: dict
    is_deleted: bool


class PullResponse(BaseModel):
    changes: list[ChangeRead]
    next_cursor: str
    has_more: bool


def _encode_cursor(sequence: int) -> str:
    raw = str(sequence).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = int(base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii"))
        if value < 0:
            raise ValueError
        return value
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid sync cursor")


def _request_hash(operation: SyncOperationInput) -> str:
    body = operation.model_dump(mode="json")
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

def _validate_operation_payload(operation: SyncOperationInput) -> str | None:
    """Validate one queued document without rejecting its entire push batch."""
    encoded = json.dumps(operation.payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 65536:
        return "Sync payload must not exceed 64 KiB"
    try:
        validate_sync_payload(operation.entity_type, operation.action, operation.payload)
    except ValueError as exc:
        return str(exc)
    return None


def _visible_to_role(role: str, change: SyncChange, permissions: str = "{}") -> bool:
    # Owners must retain full tenant visibility; membership overrides only restrict staff roles.
    if role == "owner":
        return True
    permission_by_change = {
        "client": "view_customers",
        "product": "view_products",
        "employee": "view_employees",
        "cash_entry": "cash_operations",
    }
    if change.entity_type == "transaction":
        permission = "view_payments" if change.payload.get("kind") == "payment" else "view_debts"
    else:
        permission = permission_by_change.get(change.entity_type)
    try:
        overrides = json.loads(permissions or "{}")
    except (TypeError, ValueError):
        overrides = {}
    if isinstance(overrides, dict) and permission in overrides:
        return overrides[permission] is True
    if role in {"owner", "manager"}:
        return True
    if role == "cashier":
        # Customer profiles are required to attach pulled transactions to local clients.
        # Explicit view_customers/view_debts/view_payments overrides above still apply.
        return change.entity_type in {"client", "cash_entry"} or (
            change.entity_type == "transaction"
            and change.payload.get("kind") in {"debt", "payment"}
        )
    return False


@router.post("/devices/pairing-code", response_model=PairingCodeRead)
async def create_pairing_code(
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    # Serialize code issuance and allow limited retries during device onboarding (20 per hour).
    await db.scalar(select(Store).where(Store.id == ctx.store_id).with_for_update())
    recent_count = await db.scalar(
        select(func.count()).select_from(DevicePairingChallenge).where(
            DevicePairingChallenge.store_id == ctx.store_id,
            DevicePairingChallenge.created_at >= now - timedelta(hours=1),
        )
    )
    if (recent_count or 0) >= 20:
        raise HTTPException(status_code=429, detail="Pairing-code limit reached. Try again later.")
    # Invalidate older unused challenges so only the latest owner-issued code works.
    await db.execute(
        select(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.store_id == ctx.store_id,
            DevicePairingChallenge.used_at.is_(None),
        )
        .with_for_update()
    )
    previous = await db.scalars(
        select(DevicePairingChallenge).where(
            DevicePairingChallenge.store_id == ctx.store_id,
            DevicePairingChallenge.used_at.is_(None),
        )
    )
    for challenge in previous.all():
        challenge.used_at = now
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(10))
    expires_at = now + timedelta(minutes=5)
    challenge = DevicePairingChallenge(
        store_id=ctx.store_id,
        owner_user_id=ctx.user_id,
        code_hash=hashlib.sha256(code.encode("ascii")).hexdigest(),
        expires_at=expires_at,
    )
    db.add(challenge)
    await db.flush()
    db.add(AuditLog(
        store_id=ctx.store_id, actor_user_id=ctx.user_id,
        action="device.pairing_code.create", entity_type="device_pairing",
        entity_id=str(challenge.id), details=json.dumps({"expires_at": expires_at.isoformat()}),
    ))
    await db.commit()
    return PairingCodeRead(code=code, expires_at=expires_at)


@router.post("/devices/redeem", response_model=AuthResponse)
async def redeem_cashier_device(
    payload: DevicePairRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Redeem an owner-issued, short-lived code without asking the cashier for a phone
    number or password. The code itself authorizes creation of a restricted cashier
    identity and binds this device to the owner's store.
    """
    now = datetime.now(timezone.utc)
    digest = hashlib.sha256(payload.code.encode("ascii")).hexdigest()
    challenge = await db.scalar(
        select(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.code_hash == digest,
            DevicePairingChallenge.used_at.is_(None),
            DevicePairingChallenge.expires_at > now,
        )
        .with_for_update()
    )
    if challenge is None:
        raise HTTPException(status_code=400, detail="Pairing code is invalid, expired, or already used")

    store = await db.scalar(select(Store).where(Store.id == challenge.store_id).with_for_update())
    if store is None or not store.is_active:
        raise HTTPException(status_code=403, detail="The owner's store is not active")
    owner_membership = await db.scalar(
        select(Membership).where(
            Membership.store_id == challenge.store_id,
            Membership.user_id == challenge.owner_user_id,
            Membership.is_blocked.is_(False),
            Membership.role == Role.owner,
        )
    )
    owner = await db.scalar(
        select(User).where(User.id == challenge.owner_user_id, User.is_active.is_(True))
    )
    if owner_membership is None or owner is None:
        raise HTTPException(status_code=403, detail="The owner authorization for this pairing code is no longer valid")

    device = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.store_id == challenge.store_id,
            SyncDevice.device_id == payload.device_id,
        ).with_for_update()
    )
    cashier_user = None
    membership = None
    if device is not None:
        cashier_user = await db.scalar(
            select(User).where(User.id == device.user_id, User.is_active.is_(True))
        )
        membership = await db.scalar(
            select(Membership).where(
                Membership.store_id == challenge.store_id,
                Membership.user_id == device.user_id,
                Membership.role == Role.cashier,
                Membership.is_blocked.is_(False),
            )
        )
        if not device.is_revoked and (cashier_user is None or membership is None):
            raise HTTPException(status_code=409, detail="This device is already linked to an invalid cashier account")

    if cashier_user is None or membership is None:
        # User.phone is a required legacy identity column. Generate a private,
        # non-contact identifier; it is never requested from or shown to the cashier.
        internal_phone = "K" + secrets.token_hex(12)[:23]
        cashier_user = User(
            phone=internal_phone,
            full_name=("Kassir · " + (payload.device_name or "Qurilma"))[:160],
            password_hash=hash_password(secrets.token_urlsafe(32)),
        )
        db.add(cashier_user)
        await db.flush()
        membership = Membership(
            store_id=challenge.store_id,
            user_id=cashier_user.id,
            role=Role.cashier,
        )
        db.add(membership)
        await db.flush()

    if device is None:
        device = SyncDevice(
            store_id=challenge.store_id,
            device_id=payload.device_id,
            user_id=cashier_user.id,
            app_version=payload.app_version,
            device_name=payload.device_name,
        )
        db.add(device)
    else:
        if not device.is_revoked and device.user_id != cashier_user.id:
            raise HTTPException(status_code=409, detail="This device is already linked to another cashier")
        device.user_id = cashier_user.id
        device.app_version = payload.app_version
        device.device_name = payload.device_name
        device.is_revoked = False
        device.last_seen_at = now

    challenge.used_at = now
    db.add(AuditLog(
        store_id=challenge.store_id,
        actor_user_id=challenge.owner_user_id,
        action="device.pair",
        entity_type="sync_device",
        entity_id=str(payload.device_id),
        details=json.dumps({"cashier_user_id": str(cashier_user.id), "device_name": payload.device_name}),
    ))
    await db.commit()
    return AuthResponse(
        access_token=create_access_token(cashier_user.id, challenge.store_id, Role.cashier.value),
        refresh_token=create_refresh_token(cashier_user.id, challenge.store_id, Role.cashier.value),
        expires_in=settings.access_token_minutes * 60,
        refresh_expires_in=settings.refresh_token_days * 86400,
        user_id=cashier_user.id,
        store_id=challenge.store_id,
        role=Role.cashier.value,
    )

@router.post("/devices/pair", response_model=DeviceRead)
async def pair_cashier_device(
    payload: DevicePairRequest,
    ctx: TenantContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
):
    if ctx.role != "cashier":
        raise HTTPException(status_code=403, detail="Only a cashier account can redeem a pairing code")
    now = datetime.now(timezone.utc)
    digest = hashlib.sha256(payload.code.encode("ascii")).hexdigest()
    challenge = await db.scalar(
        select(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.code_hash == digest,
            DevicePairingChallenge.used_at.is_(None),
            DevicePairingChallenge.expires_at > now,
        )
        .with_for_update()
    )
    if challenge is None:
        raise HTTPException(status_code=400, detail="Pairing code is invalid, expired, or already used")
    if ctx.store_id != challenge.store_id:
        raise HTTPException(status_code=403, detail="Pairing code belongs to a different store")
    membership = await db.scalar(
        select(Membership).where(
            Membership.store_id == challenge.store_id,
            Membership.user_id == ctx.user_id,
            Membership.is_blocked.is_(False),
            Membership.role == Role.cashier,
        )
    )
    if membership is None:
        raise HTTPException(status_code=403, detail="This cashier account is not authorized for that store")
    owner_membership = await db.scalar(
        select(Membership).where(
            Membership.store_id == challenge.store_id,
            Membership.user_id == challenge.owner_user_id,
            Membership.is_blocked.is_(False),
            Membership.role == Role.owner,
        )
    )
    if owner_membership is None:
        raise HTTPException(status_code=403, detail="The owner authorization for this pairing code is no longer valid")
    existing = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.store_id == challenge.store_id,
            SyncDevice.device_id == payload.device_id,
        )
    )
    if existing is not None and not existing.is_revoked and existing.user_id != ctx.user_id:
        raise HTTPException(status_code=409, detail="This device is already linked to another user")
    if existing is not None:
        existing.user_id = ctx.user_id
        existing.app_version = payload.app_version
        existing.device_name = payload.device_name
        existing.is_revoked = False
        existing.last_seen_at = now
    else:
        existing = SyncDevice(
            store_id=challenge.store_id, device_id=payload.device_id,
            user_id=ctx.user_id, app_version=payload.app_version,
            device_name=payload.device_name,
        )
        db.add(existing)
    challenge.used_at = now
    db.add(AuditLog(
        store_id=challenge.store_id, actor_user_id=ctx.user_id,
        action="device.pair", entity_type="sync_device",
        entity_id=str(payload.device_id),
        details=json.dumps({"owner_user_id": str(challenge.owner_user_id), "device_name": payload.device_name}),
    ))
    await db.commit()
    return DeviceRead(
        device_id=existing.device_id, app_version=existing.app_version,
        device_name=existing.device_name, registered=True,
    )

@router.post("/devices", response_model=DeviceRead)
async def register_device(
    payload: DeviceRegister,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.store_id == ctx.store_id,
            SyncDevice.device_id == payload.device_id,
        )
    )
    if device is not None:
        if device.is_revoked:
            raise HTTPException(status_code=409, detail="This device has been revoked")
        if device.user_id != ctx.user_id:
            raise HTTPException(status_code=409, detail="Device is registered to another user")
        device.app_version = payload.app_version
        device.device_name = payload.device_name
        device.last_seen_at = datetime.now(timezone.utc)
    else:
        device = SyncDevice(
            store_id=ctx.store_id,
            device_id=payload.device_id,
            user_id=ctx.user_id,
            app_version=payload.app_version,
            device_name=payload.device_name,
        )
        db.add(device)
    await db.commit()
    return DeviceRead(
        device_id=device.device_id,
        app_version=device.app_version,
        device_name=device.device_name,
        registered=True,
    )


@router.get("/devices", response_model=list[DeviceAdminRead])
async def list_devices(
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(SyncDevice)
        .where(SyncDevice.store_id == ctx.store_id)
        .order_by(SyncDevice.created_at.desc())
    )
    return [
        DeviceAdminRead(
            device_id=row.device_id,
            user_id=row.user_id,
            app_version=row.app_version,
            device_name=row.device_name,
            is_revoked=row.is_revoked,
            last_seen_at=row.last_seen_at,
        )
        for row in rows.all()
    ]


@router.post("/devices/{device_id}/revoke", status_code=204)
async def revoke_device(
    device_id: UUID,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.store_id == ctx.store_id,
            SyncDevice.device_id == device_id,
        )
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    device.is_revoked = True
    db.add(AuditLog(
        store_id=ctx.store_id, actor_user_id=ctx.user_id,
        action="device.revoke", entity_type="sync_device",
        entity_id=str(device.device_id),
        details=json.dumps({"device_user_id": str(device.user_id), "device_name": device.device_name}),
    ))
    await db.commit()
    return None


@router.post("/push", response_model=PushResponse)
async def push_changes(
    payload: PushRequest,
    ctx: TenantContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(
        select(SyncDevice).where(
            SyncDevice.store_id == ctx.store_id,
            SyncDevice.device_id == payload.device_id,
            SyncDevice.user_id == ctx.user_id,
            SyncDevice.is_revoked.is_(False),
        )
    )
    if device is None:
        raise HTTPException(status_code=403, detail="Register this device before syncing")

    results: list[OperationResult] = []
    for operation in payload.operations:
        permission_by_operation = {
            # Cashiers may create/update customer profiles as part of recording a debt.
            # The client operation is queued before its append-only transaction so the
            # transaction can resolve the canonical store-scoped client identity.
            ("client", "upsert"): ("add_customer", ("manager", "cashier")),
            ("client", "delete"): ("delete_customer", ()),
            ("transaction", "upsert"): (
                "accept_payment" if operation.payload.get("kind") == "payment" else "create_debt",
                ("manager", "cashier"),
            ),
            ("transaction", "delete"): ("create_debt", ()),
            ("product", "upsert"): ("manage_products", ("manager",)),
            ("product", "delete"): ("manage_products", ("manager",)),
            ("cash_entry", "upsert"): ("cash_operations", ("manager", "cashier")),
            ("cash_entry", "delete"): ("cash_operations", ()),
            ("employee", "upsert"): ("manage_employees", ()),
            ("employee", "delete"): ("manage_employees", ()),
        }
        permission, defaults = permission_by_operation[(operation.entity_type, operation.action)]
        if not has_permission(ctx, permission, default_roles=defaults):
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error=f"Missing permission: {permission}",
            ))
            continue
        if ctx.role == "cashier" and (
            operation.entity_type not in {"client", "transaction", "cash_entry"}
            or (operation.entity_type == "client" and operation.action != "upsert")
        ):
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Cashier role may only create/update customers and append financial records",
            ))
            continue
        if operation.entity_type == "cash_entry" and (operation.action != "upsert" or operation.expected_version != 0):
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Cash entries are append-only and cannot be updated or deleted",
            ))
            continue
        if operation.entity_type == "transaction" and operation.action == "delete":
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Financial transactions must be reversed with a compensating entry, not deleted",
            ))
            continue
        if operation.entity_type not in _ALLOWED_ENTITIES:
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Unsupported entity type",
            ))
            continue
        if operation.action == "delete" and operation.payload:
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Delete operations must have an empty payload",
            ))
            continue

        # Validate each document independently. A single old/invalid outbox row must
        # not make FastAPI reject the entire batch with HTTP 422 and block valid entries.
        validation_error = _validate_operation_payload(operation)
        if validation_error:
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error=validation_error,
            ))
            continue

        # Serialize writes per store so the monotonic pull cursor cannot skip a late commit.
        await db.scalar(select(Store).where(Store.id == ctx.store_id).with_for_update())
        digest = _request_hash(operation)
        prior = await db.scalar(
            select(SyncOperation).where(
                SyncOperation.store_id == ctx.store_id,
                SyncOperation.device_id == payload.device_id,
                SyncOperation.operation_id == operation.operation_id,
            )
        )
        if prior is not None:
            if prior.request_hash != digest:
                results.append(OperationResult(
                    operation_id=operation.operation_id, status="conflict",
                    entity_type=operation.entity_type, local_id=operation.local_id,
                    error="operation_id was already used with a different payload",
                ))
            else:
                results.append(OperationResult(**prior.result, status="already_applied"))
            continue

        record = await db.scalar(
            select(SyncRecord).where(
                SyncRecord.store_id == ctx.store_id,
                SyncRecord.device_id == payload.device_id,
                SyncRecord.entity_type == operation.entity_type,
                SyncRecord.local_id == operation.local_id,
            ).with_for_update()
        )
        legacy_identity_adopted = False
        if record is None and ctx.role == "owner":
            # Legacy global IDs came from the old owner-only sync path. Never let a
            # cashier claim one merely because its SQLite row number happens to match.
            record = await db.scalar(select(SyncRecord).where(
                SyncRecord.store_id == ctx.store_id,
                SyncRecord.device_id.is_(None),
                SyncRecord.entity_type == operation.entity_type,
                SyncRecord.local_id == operation.local_id,
            ).with_for_update())
            if record is not None:
                record.device_id = payload.device_id
                legacy_identity_adopted = True
        # A device that pulled an existing record has the original sync_key but
        # may not yet have a SyncRecord row under its own device_id. Resolve the
        # canonical identity and compare against the newest version across all
        # device aliases, otherwise the second phone is incorrectly treated as v0.
        domain_id = await db.scalar(select(SyncEntityIdentity.domain_entity_id).where(
            SyncEntityIdentity.store_id == ctx.store_id,
            SyncEntityIdentity.device_id == payload.device_id,
            SyncEntityIdentity.entity_type == operation.entity_type,
            SyncEntityIdentity.local_id == operation.local_id,
        ))
        if domain_id is None:
            # Pulled UUID sync keys are globally unique; legacy numeric IDs are
            # intentionally never guessed across devices.
            try:
                UUID(str(operation.local_id))
            except (TypeError, ValueError):
                pass
            else:
                identity_ids = await db.scalars(select(SyncEntityIdentity.domain_entity_id).where(
                    SyncEntityIdentity.store_id == ctx.store_id,
                    SyncEntityIdentity.entity_type == operation.entity_type,
                    SyncEntityIdentity.local_id == operation.local_id,
                ).distinct())
                unique_domain_ids = set(identity_ids.all())
                if len(unique_domain_ids) == 1:
                    domain_id = next(iter(unique_domain_ids))
        shared_versions = []
        if domain_id is not None:
            version_rows = await db.scalars(
                select(SyncRecord.version)
                .join(SyncEntityIdentity, and_(
                    SyncRecord.store_id == SyncEntityIdentity.store_id,
                    SyncRecord.device_id == SyncEntityIdentity.device_id,
                    SyncRecord.entity_type == SyncEntityIdentity.entity_type,
                    SyncRecord.local_id == SyncEntityIdentity.local_id,
                ))
                .where(
                    SyncEntityIdentity.store_id == ctx.store_id,
                    SyncEntityIdentity.entity_type == operation.entity_type,
                    SyncEntityIdentity.domain_entity_id == domain_id,
                )
            )
            shared_versions = list(version_rows.all())
        current_version = max(
            [record.version if record is not None else 0, *shared_versions],
            default=0,
        )
        if current_version != operation.expected_version:
            results.append(OperationResult(
                operation_id=operation.operation_id, status="conflict",
                entity_type=operation.entity_type, local_id=operation.local_id,
                version=current_version,
                error="Version mismatch; pull the latest record before retrying",
            ))
            continue

        try:
            await project_sync_operation(
                db,
                store_id=ctx.store_id,
                actor_user_id=ctx.user_id,
                operation_id=operation.operation_id,
                device_id=payload.device_id,
                allow_legacy_identity=legacy_identity_adopted,
                entity_type=operation.entity_type,
                local_id=operation.local_id,
                action=operation.action,
                payload=operation.payload,
            )
        except (ValueError, KeyError) as exc:
            await db.rollback()
            results.append(OperationResult(
                operation_id=operation.operation_id, status="rejected",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error=str(exc),
            ))
            continue
        except IntegrityError:
            await db.rollback()
            results.append(OperationResult(
                operation_id=operation.operation_id, status="conflict",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="A matching domain record already exists; pull the latest data before retrying",
            ))
            continue

        new_version = current_version + 1
        if record is None:
            record = SyncRecord(
                store_id=ctx.store_id,
                device_id=payload.device_id,
                entity_type=operation.entity_type,
                local_id=operation.local_id,
                payload=operation.payload if operation.action == "upsert" else {},
                version=new_version,
                is_deleted=operation.action == "delete",
            )
            db.add(record)
        else:
            record.payload = operation.payload if operation.action == "upsert" else {}
            record.version = new_version
            record.is_deleted = operation.action == "delete"
            record.updated_at = datetime.now(timezone.utc)

        change = SyncChange(
            store_id=ctx.store_id,
            device_id=payload.device_id,
            entity_type=operation.entity_type,
            local_id=operation.local_id,
            version=new_version,
            payload=record.payload,
            is_deleted=record.is_deleted,
        )
        result_body = {
            "operation_id": str(operation.operation_id),
            "entity_type": operation.entity_type,
            "local_id": operation.local_id,
            "version": new_version,
            "error": None,
        }
        db.add(change)
        db.add(SyncOperation(
            store_id=ctx.store_id,
            device_id=payload.device_id,
            operation_id=operation.operation_id,
            request_hash=digest,
            result=result_body,
        ))
        try:
            await db.commit()
            results.append(OperationResult(
                operation_id=operation.operation_id, status="accepted",
                entity_type=operation.entity_type, local_id=operation.local_id,
                version=new_version,
            ))
        except IntegrityError:
            await db.rollback()
            results.append(OperationResult(
                operation_id=operation.operation_id, status="conflict",
                entity_type=operation.entity_type, local_id=operation.local_id,
                error="Concurrent update detected; pull and retry with a new operation_id",
            ))

    device.last_seen_at = datetime.now(timezone.utc)
    await db.commit()
    return PushResponse(results=results)


@router.get("/pull", response_model=PullResponse)
async def pull_changes(
    device_id: UUID,
    cursor: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    entity_type: list[str] = Query(default=[]),
    ctx: TenantContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(select(SyncDevice).where(
        SyncDevice.store_id == ctx.store_id,
        SyncDevice.device_id == device_id,
        SyncDevice.user_id == ctx.user_id,
        SyncDevice.is_revoked.is_(False),
    ))
    if device is None:
        raise HTTPException(status_code=403, detail="Register this device before syncing")
    device.last_seen_at = datetime.now(timezone.utc)
    await db.commit()

    sequence = _decode_cursor(cursor)
    query = select(SyncChange).where(SyncChange.store_id == ctx.store_id, SyncChange.id > sequence)
    # FastAPI supplies a parsed list at request time. Direct service-level
    # calls (including integration tests) may retain the Query default object.
    entity_filters = entity_type if isinstance(entity_type, list) else []
    if entity_filters:
        allowed_types = {"client", "product", "transaction", "cash_entry", "employee"}
        if any(item not in allowed_types for item in entity_filters):
            raise HTTPException(status_code=422, detail="Unsupported sync entity filter")
        query = query.where(SyncChange.entity_type.in_(set(entity_filters)))
    rows = await db.scalars(
        query.order_by(SyncChange.id.asc()).limit(limit + 1)
    )
    scanned = list(rows.all())
    has_more = len(scanned) > limit
    scanned_page = scanned[:limit]
    page = [item for item in scanned_page if _visible_to_role(ctx.role, item, ctx.permissions)]
    next_sequence = scanned_page[-1].id if scanned_page else sequence
    return PullResponse(
        changes=[
            ChangeRead(
                sequence=item.id,
                source_device_id=item.device_id,
                entity_type=item.entity_type,
                local_id=item.local_id,
                version=item.version,
                payload=item.payload,
                is_deleted=item.is_deleted,
            )
            for item in page
        ],
        next_cursor=_encode_cursor(next_sequence),
        has_more=has_more,
    )
