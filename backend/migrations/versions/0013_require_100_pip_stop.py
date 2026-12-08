"""Require the 100-pip stop-loss capable Exness EA before execution."""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "0013_require_100_pip_stop"
down_revision = "0012_execution_stop_loss"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("stop_loss_pips", sa.Integer(), nullable=True))
    op.execute(sa.text("UPDATE mt5_heartbeats SET valid_demo_connection = 0"))
    op.execute(sa.text("UPDATE execution_controls SET emergency_stop = 1"))

    bind = op.get_bind()
    now = datetime.now(timezone.utc)
    queued_ids = bind.execute(sa.text("SELECT id FROM execution_records WHERE state = 'QUEUED'")).scalars().all()
    for execution_id in queued_ids:
        bind.execute(
            sa.text("UPDATE execution_records SET state = 'REJECTED', rejection_reason = :reason, updated_at = :now WHERE id = :id"),
            {"reason": "Execution settings changed; submit a fresh order after updating the EA.", "now": now, "id": execution_id},
        )
        bind.execute(
            sa.text("INSERT INTO execution_events (execution_id, previous_state, state, reason, created_at) VALUES (:id, 'QUEUED', 'REJECTED', :reason, :now)"),
            {"id": execution_id, "reason": "Execution settings changed; submit a fresh order after updating the EA.", "now": now},
        )

    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (account_mode IN ('DEMO', 'REAL') AND is_demo = (account_mode = 'DEMO') AND terminal_connected AND lower(account_server) LIKE 'exness%' AND stop_loss_pips = 100)",
        )


def downgrade() -> None:
    op.execute(sa.text("UPDATE mt5_heartbeats SET valid_demo_connection = 0"))
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (account_mode IN ('DEMO', 'REAL') AND is_demo = (account_mode = 'DEMO') AND terminal_connected AND lower(account_server) LIKE 'exness%')",
        )
        batch_op.drop_column("stop_loss_pips")
