"""Track local MT5 execution bridge poll health."""
from alembic import op
import sqlalchemy as sa


revision = "0009_execution_bridge_status"
down_revision = "0008_demo_execution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mt5_heartbeats",
        sa.Column("execution_bridge_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("mt5_heartbeats", "execution_bridge_at")
