"""Add stable local IDs for product and cash sync projection."""
from alembic import op
import sqlalchemy as sa

revision = "0005_sync_domain_local_ids"
down_revision = "0004_v24_field_coverage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable to preserve existing server-created rows. Every projected sync
    # row must provide a non-empty local_id; uniqueness is tenant-scoped.
    op.add_column("products", sa.Column("local_id", sa.String(80), nullable=True))
    op.create_unique_constraint(
        "uq_product_store_local_id", "products", ["store_id", "local_id"]
    )

    op.add_column("cash_entries", sa.Column("local_id", sa.String(80), nullable=True))
    op.create_unique_constraint(
        "uq_cash_entry_store_local_id", "cash_entries", ["store_id", "local_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_cash_entry_store_local_id", "cash_entries", type_="unique")
    op.drop_column("cash_entries", "local_id")
    op.drop_constraint("uq_product_store_local_id", "products", type_="unique")
    op.drop_column("products", "local_id")
