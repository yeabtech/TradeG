"""Persist the stop-loss price submitted with an execution."""
from alembic import op
import sqlalchemy as sa


revision = "0012_execution_stop_loss"
down_revision = "0011_xauusd_broker_symbol"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("execution_records", sa.Column("stop_loss_price", sa.Numeric(16, 5), nullable=True))


def downgrade() -> None:
    op.drop_column("execution_records", "stop_loss_price")
