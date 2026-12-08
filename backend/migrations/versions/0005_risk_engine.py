"""Add MT5 risk telemetry and audit records."""
from alembic import op
import sqlalchemy as sa


revision = "0005_risk_engine"
down_revision = "0004_live_quotes_trade_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("daily_pnl", sa.Numeric(16, 2), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("open_positions_count", sa.Integer(), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("broker_trading_day", sa.Date(), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("risk_day_basis", sa.String(length=20), nullable=True))
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.create_check_constraint(
            "ck_mt5_heartbeats_nonnegative_positions",
            "open_positions_count IS NULL OR open_positions_count >= 0",
        )
    op.create_table(
        "intent_audits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=36), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=True),
        sa.Column("submitted_lot_size", sa.Numeric(5, 2), nullable=True),
        sa.Column("manager_lot_size", sa.Numeric(5, 2), nullable=True),
        sa.Column("trade_intent_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trade_intent_id"], ["trade_intents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intent_audits_user_id", "intent_audits", ["user_id"], unique=False)
    op.create_index("ix_intent_audits_idempotency_key", "intent_audits", ["idempotency_key"], unique=False)
    op.create_table(
        "risk_breach_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("trading_day", sa.Date(), nullable=False),
        sa.Column("observed_daily_pnl", sa.Numeric(16, 2), nullable=False),
        sa.Column("maximum_daily_loss", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_action", sa.String(length=64), nullable=False),
        sa.Column("future_action_plan", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day", "event_type", name="uq_risk_breach_day_type"),
    )


def downgrade() -> None:
    op.drop_table("risk_breach_events")
    op.drop_index("ix_intent_audits_idempotency_key", table_name="intent_audits")
    op.drop_index("ix_intent_audits_user_id", table_name="intent_audits")
    op.drop_table("intent_audits")
    with op.batch_alter_table("mt5_heartbeats") as batch_op:
        batch_op.drop_constraint("ck_mt5_heartbeats_nonnegative_positions", type_="check")
    op.drop_column("mt5_heartbeats", "risk_day_basis")
    op.drop_column("mt5_heartbeats", "broker_trading_day")
    op.drop_column("mt5_heartbeats", "open_positions_count")
    op.drop_column("mt5_heartbeats", "daily_pnl")
