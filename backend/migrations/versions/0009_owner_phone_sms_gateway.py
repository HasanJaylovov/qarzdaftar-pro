"""Add owner-phone SMS gateway and durable outbox.

Revision ID: 0009_owner_phone_sms_gateway
Revises: 0008_multi_cash_registers
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_owner_phone_sms_gateway"
down_revision = "0008_multi_cash_registers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sms_gateway_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("device_name", sa.String(120), nullable=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", name="uq_sms_gateway_store"),
    )
    op.create_index("ix_sms_gateway_devices_store_id", "sms_gateway_devices", ["store_id"])
    op.create_table(
        "sms_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("phone", sa.String(24), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", "transaction_id", name="uq_sms_outbox_store_transaction"),
    )
    op.create_index("ix_sms_outbox_store_status_created", "sms_outbox", ["store_id", "status", "created_at"])
    op.create_index("ix_sms_outbox_store_id", "sms_outbox", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_sms_outbox_store_id", table_name="sms_outbox")
    op.drop_index("ix_sms_outbox_store_status_created", table_name="sms_outbox")
    op.drop_table("sms_outbox")
    op.drop_index("ix_sms_gateway_devices_store_id", table_name="sms_gateway_devices")
    op.drop_table("sms_gateway_devices")
