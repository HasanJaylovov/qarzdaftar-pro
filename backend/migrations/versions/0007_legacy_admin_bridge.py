"""Add nullable mapping and subscription cache fields for Developer Admin bridge."""
from alembic import op
import sqlalchemy as sa

revision = "0007_legacy_admin_bridge"
down_revision = "0006_client_soft_delete"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("stores", sa.Column("legacy_admin_store_id", sa.String(length=80), nullable=True))
    op.add_column("stores", sa.Column("legacy_subscription_active", sa.Boolean(), nullable=True))
    op.add_column("stores", sa.Column("legacy_subscription_expiry_millis", sa.BigInteger(), nullable=True))
    op.add_column("stores", sa.Column("legacy_subscription_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint(
        "uq_stores_legacy_admin_store_id",
        "stores",
        ["legacy_admin_store_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_stores_legacy_admin_store_id", "stores", type_="unique")
    op.drop_column("stores", "legacy_subscription_checked_at")
    op.drop_column("stores", "legacy_subscription_expiry_millis")
    op.drop_column("stores", "legacy_subscription_active")
    op.drop_column("stores", "legacy_admin_store_id")
