"""Support per-position break-even stop updates through the MT5 bridge."""
from alembic import op
import sqlalchemy as sa


revision = "0016_position_break_even"
down_revision = "0015_manager_override_expiry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.add_column(sa.Column("action", sa.String(length=16), nullable=False, server_default="CLOSE"))
        batch_op.create_check_constraint("ck_position_close_command_action", "action IN ('CLOSE', 'BREAK_EVEN')")


def downgrade() -> None:
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.drop_constraint("ck_position_close_command_action", type_="check")
        batch_op.drop_column("action")
