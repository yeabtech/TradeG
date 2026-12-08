"""Report all MT5 positions and support system-queued risk closes."""
from alembic import op
import sqlalchemy as sa


revision = "0018_daily_loss_close_all"
down_revision = "0017_dollar_take_profit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("account_positions", sa.JSON(), nullable=True))
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("position_close_commands") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=False)
    op.drop_column("mt5_heartbeats", "account_positions")
