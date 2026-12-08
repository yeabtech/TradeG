"""Add dollar-denominated take-profit position commands."""
from alembic import op
import sqlalchemy as sa


revision = "0017_dollar_take_profit"
down_revision = "0016_position_break_even"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.drop_constraint("ck_position_close_command_action", type_="check")
        batch_op.add_column(sa.Column("target_profit_usd", sa.Numeric(12, 2), nullable=True))
        batch_op.create_check_constraint("ck_position_close_command_action", "action IN ('CLOSE', 'BREAK_EVEN', 'SET_TP')")
        batch_op.create_check_constraint(
            "ck_position_close_command_target_profit",
            "(action = 'SET_TP' AND target_profit_usd IS NOT NULL AND target_profit_usd > 0) OR (action != 'SET_TP' AND target_profit_usd IS NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.drop_constraint("ck_position_close_command_target_profit", type_="check")
        batch_op.drop_constraint("ck_position_close_command_action", type_="check")
        batch_op.drop_column("target_profit_usd")
        batch_op.create_check_constraint("ck_position_close_command_action", "action IN ('CLOSE', 'BREAK_EVEN')")
