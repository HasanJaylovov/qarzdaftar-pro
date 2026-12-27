"""Namespace sync records and domain aliases by source device.

Revision ID: 0012_device_scoped_sync
Revises: 0011_device_pairing

Existing rows remain device_id=NULL and retain their legacy visibility. New
writes are scoped to a registered device, preventing equal SQLite row IDs on
different phones from sharing a version stream.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012_device_scoped_sync"
down_revision = "0011_device_pairing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sync_records",
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "sync_changes",
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_sync_records_device_id", "sync_records", ["device_id"])
    op.create_index("ix_sync_changes_device_id", "sync_changes", ["device_id"])

    # NULL preserves the pre-device namespace for historical rows. PostgreSQL
    # permits multiple NULLs in this unique constraint, while all new records
    # are keyed by their source device.
    op.drop_constraint(
        "uq_sync_record_store_entity_local", "sync_records", type_="unique"
    )
    op.create_unique_constraint(
        "uq_sync_record_store_device_entity_local",
        "sync_records",
        ["store_id", "device_id", "entity_type", "local_id"],
    )

    op.create_table(
        "sync_entity_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "store_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("local_id", sa.String(80), nullable=False),
        sa.Column("domain_entity_id", sa.String(80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "store_id", "device_id", "entity_type", "local_id",
            name="uq_sync_identity_device_local",
        ),
    )
    op.create_index(
        "ix_sync_entity_identities_store_id",
        "sync_entity_identities",
        ["store_id"],
    )
    op.create_index(
        "ix_sync_identity_domain",
        "sync_entity_identities",
        ["store_id", "entity_type", "domain_entity_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_sync_identity_domain", table_name="sync_entity_identities")
    op.drop_index(
        "ix_sync_entity_identities_store_id", table_name="sync_entity_identities"
    )
    op.drop_table("sync_entity_identities")

    op.drop_constraint(
        "uq_sync_record_store_device_entity_local", "sync_records", type_="unique"
    )
    op.create_unique_constraint(
        "uq_sync_record_store_entity_local",
        "sync_records",
        ["store_id", "entity_type", "local_id"],
    )
    op.drop_index("ix_sync_changes_device_id", table_name="sync_changes")
    op.drop_index("ix_sync_records_device_id", table_name="sync_records")
    op.drop_column("sync_changes", "device_id")
    op.drop_column("sync_records", "device_id")
