"""Extend V25 domain tables to preserve V24 fields before import."""
from alembic import op
import sqlalchemy as sa

revision = "0004_v24_field_coverage"
down_revision = "0003_offline_sync"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Store metadata from V24; no V24 credentials are migrated.
    op.add_column("stores", sa.Column("address", sa.Text(), nullable=True))
    op.add_column("stores", sa.Column("category", sa.String(80), nullable=True))

    # Client profile and opening balances remain separate by currency.
    op.add_column("clients", sa.Column("address", sa.Text(), nullable=True))
    op.add_column("clients", sa.Column("folder", sa.String(120), nullable=True))
    op.add_column("clients", sa.Column("due_date", sa.String(40), nullable=True))
    op.add_column("clients", sa.Column("is_supplier", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_unique_constraint("uq_client_store_legacy_id", "clients", ["store_id", "legacy_id"])
    op.create_table(
        "client_opening_balances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_id", sa.Uuid(), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("legacy_amount_text", sa.String(80), nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", "client_id", "currency", name="uq_opening_balance_store_client_currency"),
    )
    op.create_index("ix_client_opening_balances_store_id", "client_opening_balances", ["store_id"])
    op.create_index("ix_client_opening_balances_client_id", "client_opening_balances", ["client_id"])
    op.create_index("ix_opening_balances_store", "client_opening_balances", ["store_id"])

    # Keep imported financial rows immutable and retain their original identifiers.
    op.add_column("transactions", sa.Column("currency", sa.String(3), nullable=False, server_default="UZS"))
    op.add_column("transactions", sa.Column("legacy_tx_id", sa.String(100), nullable=True))
    op.add_column("transactions", sa.Column("person_name_snapshot", sa.String(160), nullable=True))
    op.add_column("transactions", sa.Column("person_phone_snapshot", sa.String(24), nullable=True))
    op.add_column("transactions", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("transactions", sa.Column("due_date", sa.String(40), nullable=True))
    op.add_column("transactions", sa.Column("status", sa.String(40), nullable=True))
    op.add_column("transactions", sa.Column("is_supplier", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_unique_constraint("uq_transaction_store_legacy_tx_id", "transactions", ["store_id", "legacy_tx_id"])

    op.add_column("products", sa.Column("barcode", sa.String(100), nullable=True))
    op.add_column("products", sa.Column("cost_price", sa.Numeric(18, 2), nullable=False, server_default="0"))
    op.add_column("products", sa.Column("currency", sa.String(3), nullable=False, server_default="UZS"))
    op.add_column("products", sa.Column("supplier", sa.String(160), nullable=True))

    op.add_column("cash_entries", sa.Column("currency", sa.String(3), nullable=False, server_default="UZS"))
    op.add_column("cash_entries", sa.Column("payment_type", sa.String(80), nullable=True))
    op.add_column("cash_entries", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cash_entries", sa.Column("creator_label", sa.String(160), nullable=True))

    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("store_id", sa.Uuid(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("legacy_id", sa.String(80), nullable=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("phone", sa.String(24), nullable=True),
        sa.Column("role", sa.String(80), nullable=False),
        sa.Column("salary_type", sa.String(80), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("store_id", "legacy_id", name="uq_employee_store_legacy_id"),
    )
    op.create_index("ix_employees_store_id", "employees", ["store_id"])
    op.create_index("ix_employees_store_name", "employees", ["store_id", "name"])


def downgrade() -> None:
    op.drop_table("employees")
    op.drop_table("client_opening_balances")
    op.drop_constraint("uq_client_store_legacy_id", "clients", type_="unique")
    op.drop_constraint("uq_transaction_store_legacy_tx_id", "transactions", type_="unique")
    for table, column in [
        ("cash_entries", "creator_label"),
        ("cash_entries", "occurred_at"),
        ("cash_entries", "payment_type"),
        ("cash_entries", "currency"),
        ("products", "supplier"),
        ("products", "currency"),
        ("products", "cost_price"),
        ("products", "barcode"),
        ("transactions", "is_supplier"),
        ("transactions", "status"),
        ("transactions", "due_date"),
        ("transactions", "occurred_at"),
        ("transactions", "person_phone_snapshot"),
        ("transactions", "person_name_snapshot"),
        ("transactions", "legacy_tx_id"),
        ("transactions", "currency"),
        ("clients", "is_supplier"),
        ("clients", "due_date"),
        ("clients", "folder"),
        ("clients", "address"),
        ("stores", "category"),
        ("stores", "address"),
    ]:
        op.drop_column(table, column)
