"""Add multiple cash registers per store and attach cash entries.

Revision ID: 0008_multi_cash_registers
Revises: 0007_legacy_admin_bridge
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_multi_cash_registers"
down_revision = "0007_legacy_admin_bridge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cash_registers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("code", sa.String(40), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", "name", name="uq_cash_register_store_name"),
        sa.UniqueConstraint("store_id", "id", name="uq_cash_register_store_id"),
    )
    op.create_index("ix_cash_registers_store_id", "cash_registers", ["store_id"])
    op.create_index("ix_cash_registers_store_active", "cash_registers", ["store_id", "is_active"])
    op.add_column("cash_entries", sa.Column("register_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index("ix_cash_entries_register_id", "cash_entries", ["register_id"])
    op.create_foreign_key("fk_cash_entries_register_id", "cash_entries", "cash_registers", ["register_id"], ["id"], ondelete="RESTRICT")

    connection = op.get_bind()
    stores = connection.execute(sa.text("SELECT id, name FROM stores")).fetchall()
    for store_id, store_name in stores:
        register_id = connection.execute(
            sa.text("INSERT INTO cash_registers (id, store_id, name, is_default, is_active) VALUES (:id, :store_id, :name, TRUE, TRUE) RETURNING id"),
            {"id": __import__("uuid").uuid4(), "store_id": store_id, "name": "Asosiy kassa"},
        ).scalar_one()
        connection.execute(
            sa.text("UPDATE cash_entries SET register_id = :register_id WHERE store_id = :store_id"),
            {"register_id": register_id, "store_id": store_id},
        )
    op.alter_column("cash_entries", "register_id", nullable=False)


def downgrade() -> None:
    op.drop_constraint("fk_cash_entries_register_id", "cash_entries", type_="foreignkey")
    op.drop_index("ix_cash_entries_register_id", table_name="cash_entries")
    op.drop_column("cash_entries", "register_id")
    op.drop_index("ix_cash_registers_store_active", table_name="cash_registers")
    op.drop_index("ix_cash_registers_store_id", table_name="cash_registers")
    op.drop_table("cash_registers")
