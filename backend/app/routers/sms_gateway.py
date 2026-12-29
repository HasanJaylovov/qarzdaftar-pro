import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import SmsGatewayDevice, SmsOutbox
from app.tenancy import TenantContext, require_roles

router = APIRouter(prefix="/sms/gateway", tags=["SMS gateway"])


class GatewayRegisterRequest(BaseModel):
    device_id: UUID
    device_name: str | None = Field(default=None, max_length=120)


class GatewayRegisterResponse(BaseModel):
    gateway_token: str
    device_id: UUID
    active: bool


class SmsJobRead(BaseModel):
    id: UUID
    phone: str
    message: str
    attempts: int


class SmsResultRequest(BaseModel):
    status: str = Field(pattern="^(sent|failed)$")
    error: str | None = Field(default=None, max_length=1000)


class SmsOutboxRead(BaseModel):
    id: UUID
    phone: str
    message: str
    status: str
    attempts: int
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None
    locked_at: datetime | None


class GatewayStatusRead(BaseModel):
    active: bool
    device_id: UUID
    device_name: str | None
    last_seen_at: datetime


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _gateway_from_token(
    x_sms_gateway_token: str = Header(alias="X-SMS-Gateway-Token"),
    db: AsyncSession = Depends(get_db),
) -> SmsGatewayDevice:
    if len(x_sms_gateway_token) < 40:
        raise HTTPException(status_code=401, detail="Invalid SMS gateway token")
    device = await db.scalar(
        select(SmsGatewayDevice).where(
            SmsGatewayDevice.token_hash == _token_hash(x_sms_gateway_token),
            SmsGatewayDevice.is_active.is_(True),
        )
    )
    if device is None:
        raise HTTPException(status_code=401, detail="SMS gateway is not registered or was revoked")
    device.last_seen_at = datetime.now(timezone.utc)
    return device


@router.post("/register", response_model=GatewayRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register_gateway(
    payload: GatewayRegisterRequest,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.scalar(
        select(SmsGatewayDevice).where(SmsGatewayDevice.store_id == ctx.store_id).with_for_update()
    )
    # An authenticated owner explicitly linking a new phone rotates the single
    # store gateway credential; the previous phone becomes unusable immediately.
    token = secrets.token_urlsafe(48)
    if existing is None:
        existing = SmsGatewayDevice(
            id=uuid4(),
            store_id=ctx.store_id,
            device_id=payload.device_id,
            device_name=payload.device_name,
            token_hash=_token_hash(token),
            is_active=True,
        )
        db.add(existing)
    else:
        existing.device_id = payload.device_id
        existing.device_name = payload.device_name
        existing.token_hash = _token_hash(token)
        existing.is_active = True
        existing.last_seen_at = datetime.now(timezone.utc)
    await db.commit()
    return GatewayRegisterResponse(gateway_token=token, device_id=existing.device_id, active=True)


@router.get("/status", response_model=GatewayStatusRead)
async def gateway_status(
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(select(SmsGatewayDevice).where(SmsGatewayDevice.store_id == ctx.store_id))
    if device is None:
        raise HTTPException(status_code=404, detail="SMS phone is not connected")
    return GatewayStatusRead(
        active=device.is_active,
        device_id=device.device_id,
        device_name=device.device_name,
        last_seen_at=device.last_seen_at,
    )


@router.post("/revoke", status_code=204)
async def revoke_gateway(
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    device = await db.scalar(select(SmsGatewayDevice).where(SmsGatewayDevice.store_id == ctx.store_id))
    if device is not None:
        device.is_active = False
        await db.commit()
    return None


@router.get("/jobs", response_model=list[SmsJobRead])
async def claim_jobs(
    limit: int = Query(default=10, ge=1, le=30),
    device: SmsGatewayDevice = Depends(_gateway_from_token),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(minutes=5)
    rows = await db.scalars(
        select(SmsOutbox)
        .where(
            SmsOutbox.store_id == device.store_id,
            or_(
                SmsOutbox.status == "queued",
                (SmsOutbox.status == "processing") & (SmsOutbox.locked_at < stale_before),
                # Retry transient/permission failures automatically, but cap attempts.
                (SmsOutbox.status == "failed") & (SmsOutbox.attempts < 5),
            ),
        )
        .order_by(SmsOutbox.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    jobs = rows.all()
    for job in jobs:
        job.status = "processing"
        job.locked_at = now
        job.attempts += 1
        job.last_error = None
    await db.commit()
    return [SmsJobRead(id=job.id, phone=job.phone, message=job.message, attempts=job.attempts) for job in jobs]


@router.post("/jobs/{job_id}/result", status_code=204)
async def finish_job(
    job_id: UUID,
    payload: SmsResultRequest,
    device: SmsGatewayDevice = Depends(_gateway_from_token),
    db: AsyncSession = Depends(get_db),
):
    job = await db.scalar(
        select(SmsOutbox).where(
            SmsOutbox.id == job_id,
            SmsOutbox.store_id == device.store_id,
        ).with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="SMS job not found")
    if job.status == "sent":
        return None
    if job.status != "processing":
        raise HTTPException(status_code=409, detail="SMS job is not being processed")
    job.status = payload.status
    job.last_error = payload.error if payload.status == "failed" else None
    job.sent_at = datetime.now(timezone.utc) if payload.status == "sent" else None
    job.locked_at = None
    await db.commit()
    return None


@router.get("/outbox", response_model=list[SmsOutboxRead])
async def list_sms_outbox(
    limit: int = Query(default=100, ge=1, le=300),
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    rows = await db.scalars(
        select(SmsOutbox)
        .where(SmsOutbox.store_id == ctx.store_id)
        .order_by(SmsOutbox.created_at.desc())
        .limit(limit)
    )
    return [
        SmsOutboxRead(
            id=row.id,
            phone=row.phone,
            message=row.message,
            status=row.status,
            attempts=row.attempts,
            last_error=row.last_error,
            created_at=row.created_at,
            sent_at=row.sent_at,
            locked_at=row.locked_at,
        )
        for row in rows.all()
    ]


@router.post("/jobs/{job_id}/retry", status_code=204)
async def retry_job(
    job_id: UUID,
    ctx: TenantContext = Depends(require_roles("owner")),
    db: AsyncSession = Depends(get_db),
):
    job = await db.scalar(
        select(SmsOutbox).where(
            SmsOutbox.id == job_id,
            SmsOutbox.store_id == ctx.store_id,
        ).with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="SMS job not found")
    stale_before = datetime.now(timezone.utc) - timedelta(minutes=5)
    if job.status != "failed" and not (
        job.status == "processing" and job.locked_at is not None and job.locked_at < stale_before
    ):
        raise HTTPException(status_code=409, detail="Only failed or stale SMS jobs can be retried")
    job.status = "queued"
    job.last_error = None
    job.locked_at = None
    await db.commit()
    return None
