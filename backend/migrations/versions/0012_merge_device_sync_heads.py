"""Merge the V24 field and device-scoped sync migration branches.

Revision ID: 0012_merge_device_sync_heads
Revises: 0011_device_pairing, 0004_device_scoped_sync

The device-scoped schema is created by 0004_device_scoped_sync. This merge
revision only joins that branch with the later application migrations.
"""
revision = "0012_merge_device_sync_heads"
down_revision = ("0011_device_pairing", "0004_device_scoped_sync")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
