"""Store daily realized and open floating P/L separately."""
from alembic import op
import sqlalchemy as sa


revision = "0006_daily_pnl_components"
down_revision = "0005_risk_engine"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("daily_realized_pnl", sa.Numeric(16, 2), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("open_floating_pnl", sa.Numeric(16, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("mt5_heartbeats", "open_floating_pnl")
    op.drop_column("mt5_heartbeats", "daily_realized_pnl")
