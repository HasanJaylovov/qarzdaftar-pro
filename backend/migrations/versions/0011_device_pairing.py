"""Add owner-issued one-time device pairing challenges.

Revision ID: 0011_device_pairing
Revises: 0010_pos_sales
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011_device_pairing"
down_revision = "0010_pos_sales"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_pairing_challenges",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("code_hash", name="uq_device_pairing_code_hash"),
    )
    op.create_index("ix_device_pairing_challenges_store_id", "device_pairing_challenges", ["store_id"])
    op.create_index("ix_device_pairing_store_expiry", "device_pairing_challenges", ["store_id", "expires_at"])


def downgrade() -> None:
    op.drop_index("ix_device_pairing_store_expiry", table_name="device_pairing_challenges")
    op.drop_index("ix_device_pairing_challenges_store_id", table_name="device_pairing_challenges")
    op.drop_table("device_pairing_challenges")
