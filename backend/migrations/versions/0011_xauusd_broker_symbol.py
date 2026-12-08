"""Store the broker's actual XAUUSD symbol name."""
from alembic import op
import sqlalchemy as sa


revision = "0011_xauusd_broker_symbol"
down_revision = "0010_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("xauusd_symbol", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("mt5_heartbeats", "xauusd_symbol")
