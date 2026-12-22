"""Add active state to clients for safe sync tombstones."""
from alembic import op
import sqlalchemy as sa

revision = "0006_client_soft_delete"
down_revision = "0005_sync_domain_local_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "clients",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("clients", "is_active")
