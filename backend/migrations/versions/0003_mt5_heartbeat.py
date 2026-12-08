"""Persist the latest local MT5 demo monitoring heartbeat."""
from alembic import op
import sqlalchemy as sa

revision = "0003_mt5_heartbeat"
down_revision = "0002_manager_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mt5_heartbeats",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_server", sa.String(length=128), nullable=False),
        sa.Column("account_currency", sa.String(length=3), nullable=False),
        sa.Column("balance", sa.Numeric(16, 2), nullable=False),
        sa.Column("equity", sa.Numeric(16, 2), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("terminal_connected", sa.Boolean(), nullable=False),
        sa.Column("xauusd_available", sa.Boolean(), nullable=False),
        sa.Column("valid_demo_connection", sa.Boolean(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_mt5_heartbeats_singleton"),
        sa.CheckConstraint("balance >= 0 AND equity >= 0", name="ck_mt5_heartbeats_nonnegative_values"),
        sa.CheckConstraint("NOT valid_demo_connection OR (is_demo AND terminal_connected AND account_server = 'MetaQuotes-Demo')", name="ck_mt5_heartbeats_valid_demo"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("mt5_heartbeats")
