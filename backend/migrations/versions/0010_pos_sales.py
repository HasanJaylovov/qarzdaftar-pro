"""Add POS sales, line items and payment records.

Revision ID: 0010_pos_sales
Revises: 0009_owner_phone_sms_gateway
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_pos_sales"
down_revision = "0009_owner_phone_sms_gateway"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pos_sales",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("register_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cash_registers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("receipt_no", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("total", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="UZS"),
        sa.Column("status", sa.String(20), nullable=False, server_default="completed"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", "idempotency_key", name="uq_pos_sale_store_idempotency"),
        sa.UniqueConstraint("store_id", "receipt_no", name="uq_pos_sale_store_receipt"),
    )
    op.create_index("ix_pos_sales_store_created", "pos_sales", ["store_id", "created_at"])
    op.create_table(
        "pos_sale_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sale_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pos_sales.id", ondelete="CASCADE"), nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_name", sa.String(160), nullable=False),
        sa.Column("sku", sa.String(80), nullable=True),
        sa.Column("unit", sa.String(24), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 3), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=False),
        sa.Column("unit_cost", sa.Numeric(18, 2), nullable=False),
        sa.Column("line_total", sa.Numeric(18, 2), nullable=False),
    )
    op.create_index("ix_pos_sale_items_store", "pos_sale_items", ["store_id"])
    op.create_table(
        "pos_sale_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sale_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pos_sales.id", ondelete="CASCADE"), nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("method", sa.String(12), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
    )
    op.create_index("ix_pos_sale_payments_store", "pos_sale_payments", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_pos_sale_payments_store", table_name="pos_sale_payments")
    op.drop_table("pos_sale_payments")
    op.drop_index("ix_pos_sale_items_store", table_name="pos_sale_items")
    op.drop_table("pos_sale_items")
    op.drop_index("ix_pos_sales_store_created", table_name="pos_sales")
    op.drop_table("pos_sales")
