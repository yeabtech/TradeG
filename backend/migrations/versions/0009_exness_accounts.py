"""Allow verified Exness MT5 demo and real accounts."""
from alembic import op
import sqlalchemy as sa


revision = "0009_exness_accounts"
down_revision = "0008_demo_execution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Require a fresh Exness heartbeat before this connection can authorize orders.
    op.execute(sa.text("UPDATE mt5_heartbeats SET valid_demo_connection = 0"))
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (account_mode IN ('DEMO', 'REAL') AND is_demo = (account_mode = 'DEMO') AND terminal_connected AND lower(account_server) LIKE 'exness%')",
        )


def downgrade() -> None:
    op.execute(sa.text("UPDATE mt5_heartbeats SET valid_demo_connection = 0"))
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (is_demo AND account_mode = 'DEMO' AND terminal_connected AND account_server = 'MetaQuotes-Demo')",
        )
