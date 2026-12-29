from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Store, SyncChange, SyncRecord


async def publish_sync_change(
    db: AsyncSession,
    *,
    store_id: UUID,
    entity_type: str,
    local_id: str,
    payload: dict,
    is_deleted: bool = False,
) -> int:
    """Append a tenant-scoped change-feed event in the caller's transaction."""
    # Serialize feed writers for this store so pull cursors cannot skip late commits.
    await db.scalar(select(Store).where(Store.id == store_id).with_for_update())
    record = await db.scalar(
        select(SyncRecord).where(
            SyncRecord.store_id == store_id,
            # This helper is the legacy/web feed path. Device-originated records
            # have their own identity namespace and must never be selected or
            # overwritten by a web mutation that happens to reuse the same local_id.
            SyncRecord.device_id.is_(None),
            SyncRecord.entity_type == entity_type,
            SyncRecord.local_id == local_id,
        ).with_for_update()
    )
    version = record.version + 1 if record else 1
    if record is None:
        db.add(SyncRecord(
            store_id=store_id, entity_type=entity_type, local_id=local_id,
            payload=payload, version=version, is_deleted=is_deleted,
        ))
    else:
        record.payload = payload
        record.version = version
        record.is_deleted = is_deleted
    db.add(SyncChange(
        store_id=store_id, entity_type=entity_type, local_id=local_id,
        version=version, payload=payload, is_deleted=is_deleted,
    ))
    await db.flush()
    return version
