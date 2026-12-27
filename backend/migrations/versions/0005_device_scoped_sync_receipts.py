"""Scope idempotency receipts by source device."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_device_scoped_sync_receipts"
down_revision = "0012_merge_device_sync_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Legacy receipts remain NULL-scoped. New devices receive independent UUID
    # operation namespaces, so copied outboxes cannot suppress another phone.
    op.add_column("sync_operations", sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.drop_constraint("uq_sync_operation_store_operation", "sync_operations", type_="unique")
    op.create_unique_constraint(
        "uq_sync_operation_store_device_operation",
        "sync_operations",
        ["store_id", "device_id", "operation_id"],
    )
    op.create_index("ix_sync_operations_device_id", "sync_operations", ["device_id"])


def downgrade() -> None:
    op.drop_index("ix_sync_operations_device_id", table_name="sync_operations")
    op.drop_constraint("uq_sync_operation_store_device_operation", "sync_operations", type_="unique")
    op.create_unique_constraint(
        "uq_sync_operation_store_operation",
        "sync_operations",
        ["store_id", "operation_id"],
    )
    op.drop_column("sync_operations", "device_id")
