"""Expose live MT5 positions and queue trader take-profit requests."""
from alembic import op
import sqlalchemy as sa


revision = "0014_live_positions_take_profit"
down_revision = "0013_require_100_pip_stop"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("open_positions", sa.JSON(), nullable=True))
    op.create_table(
        "position_close_commands",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position_ticket", sa.BigInteger(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=256), nullable=True),
        sa.CheckConstraint("state IN ('QUEUED', 'EXECUTING', 'EXECUTED', 'REJECTED', 'FAILED', 'UNKNOWN')", name="ck_position_close_command_state"),
        sa.CheckConstraint("position_ticket > 0", name="ck_position_close_command_ticket"),
    )
    op.create_index("ix_position_close_commands_user_id", "position_close_commands", ["user_id"])
    op.create_index("ix_position_close_commands_state", "position_close_commands", ["state"])


def downgrade() -> None:
    op.drop_index("ix_position_close_commands_state", table_name="position_close_commands")
    op.drop_index("ix_position_close_commands_user_id", table_name="position_close_commands")
    op.drop_table("position_close_commands")
    op.drop_column("mt5_heartbeats", "open_positions")
