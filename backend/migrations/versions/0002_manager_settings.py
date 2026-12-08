"""Add a single safe, initially disabled Manager settings record."""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0002_manager_settings"
down_revision = "0001_auth_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "manager_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fixed_lot_size", sa.Numeric(5, 2), nullable=True),
        sa.Column("maximum_daily_loss", sa.Numeric(12, 2), nullable=True),
        sa.Column("maximum_open_positions", sa.Integer(), nullable=True),
        sa.Column("trading_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_manager_settings_singleton"),
        sa.CheckConstraint("fixed_lot_size IS NULL OR (fixed_lot_size >= 0.01 AND fixed_lot_size <= 100)", name="ck_manager_settings_lot_range"),
        sa.CheckConstraint("maximum_daily_loss IS NULL OR (maximum_daily_loss > 0 AND maximum_daily_loss <= 1000000)", name="ck_manager_settings_daily_loss_range"),
        sa.CheckConstraint("maximum_open_positions IS NULL OR (maximum_open_positions >= 1 AND maximum_open_positions <= 100)", name="ck_manager_settings_positions_range"),
        sa.CheckConstraint("NOT trading_enabled OR (fixed_lot_size IS NOT NULL AND maximum_daily_loss IS NOT NULL AND maximum_open_positions IS NOT NULL)", name="ck_manager_settings_enabled_configured"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.bulk_insert(
        sa.table("manager_settings", sa.column("id", sa.Integer()), sa.column("trading_enabled", sa.Boolean()), sa.column("updated_at", sa.DateTime(timezone=True))),
        [{"id": 1, "trading_enabled": False, "updated_at": datetime.now(timezone.utc)}],
    )


def downgrade() -> None:
    op.drop_table("manager_settings")
