"""Expire Manager permission overrides at the next scheduled window."""
from alembic import op
import sqlalchemy as sa


revision = "0015_manager_override_expiry"
down_revision = "0014_live_positions_take_profit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("manager_settings", sa.Column("trading_override_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("manager_settings", "trading_override_until")
