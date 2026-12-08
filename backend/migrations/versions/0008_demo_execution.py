"""Add fail-closed MT5 demo execution queue and kill switch."""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "0008_demo_execution"
down_revision = "0007_paper_trading"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("_alembic_tmp_mt5_heartbeats"):
        op.drop_table("_alembic_tmp_mt5_heartbeats")
    heartbeat_columns = {column["name"] for column in inspector.get_columns("mt5_heartbeats")}
    if "account_mode" not in heartbeat_columns:
        op.add_column(
            "mt5_heartbeats",
            sa.Column("account_mode", sa.String(length=12), nullable=False, server_default="UNKNOWN"),
        )
    # Prior heartbeat data did not include ACCOUNT_TRADE_MODE and cannot be trusted for execution.
    op.execute(sa.text("UPDATE mt5_heartbeats SET valid_demo_connection = 0"))
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (is_demo AND account_mode = 'DEMO' AND terminal_connected AND account_server = 'MetaQuotes-Demo')",
        )
    op.create_table(
        "execution_controls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("emergency_stop", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_execution_controls_singleton"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "execution_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("intent_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=36), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=4), nullable=False),
        sa.Column("lot_size", sa.Numeric(5, 2), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mt5_order_ticket", sa.BigInteger(), nullable=True),
        sa.Column("mt5_deal_ticket", sa.BigInteger(), nullable=True),
        sa.Column("executed_volume", sa.Numeric(5, 2), nullable=True),
        sa.Column("execution_price", sa.Numeric(16, 5), nullable=True),
        sa.Column("broker_retcode", sa.Integer(), nullable=True),
        sa.Column("rejection_reason", sa.String(length=256), nullable=True),
        sa.CheckConstraint("symbol = 'XAUUSD'", name="ck_execution_record_symbol_xauusd"),
        sa.CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_execution_record_direction"),
        sa.CheckConstraint("state IN ('QUEUED', 'EXECUTING', 'EXECUTED', 'PARTIALLY_EXECUTED', 'REJECTED', 'FAILED', 'UNKNOWN')", name="ck_execution_record_state"),
        sa.CheckConstraint("lot_size > 0", name="ck_execution_record_lot_positive"),
        sa.ForeignKeyConstraint(["intent_id"], ["trade_intents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("intent_id", name="uq_execution_record_intent"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_execution_user_idempotency"),
    )
    op.create_index("ix_execution_records_user_id", "execution_records", ["user_id"])
    op.create_index("ix_execution_records_state", "execution_records", ["state"])
    op.create_table(
        "execution_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("execution_id", sa.Integer(), nullable=False),
        sa.Column("previous_state", sa.String(length=24), nullable=True),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["execution_id"], ["execution_records.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_execution_events_execution_id", "execution_events", ["execution_id"])
    op.bulk_insert(
        sa.table(
            "execution_controls",
            sa.column("id", sa.Integer()),
            sa.column("emergency_stop", sa.Boolean()),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        ),
        [{"id": 1, "emergency_stop": True, "updated_at": datetime.now(timezone.utc)}],
    )


def downgrade() -> None:
    op.drop_index("ix_execution_events_execution_id", table_name="execution_events")
    op.drop_table("execution_events")
    op.drop_index("ix_execution_records_state", table_name="execution_records")
    op.drop_index("ix_execution_records_user_id", table_name="execution_records")
    op.drop_table("execution_records")
    op.drop_table("execution_controls")
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_valid_demo", type_="check")
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_valid_demo",
            "NOT valid_demo_connection OR (is_demo AND terminal_connected AND account_server = 'MetaQuotes-Demo')",
        )
    op.drop_column("mt5_heartbeats", "account_mode")
