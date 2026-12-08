"""Add database-only XAUUSD paper positions and virtual risk events."""
from alembic import op
import sqlalchemy as sa


revision = "0007_paper_trading"
down_revision = "0006_daily_pnl_components"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_trades",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idempotency_key", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("lot_size", sa.Numeric(5, 2), nullable=False),
        sa.Column("entry_price", sa.Numeric(16, 5), nullable=False),
        sa.Column("entry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_trading_day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("unrealized_pnl", sa.Numeric(16, 2), nullable=True),
        sa.Column("exit_price", sa.Numeric(16, 5), nullable=True),
        sa.Column("exit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_trading_day", sa.Date(), nullable=True),
        sa.Column("realized_pnl", sa.Numeric(16, 2), nullable=True),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_paper_trade_user_idempotency"),
        sa.CheckConstraint("symbol = 'XAUUSD'", name="ck_paper_trade_symbol_xauusd"),
        sa.CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_paper_trade_direction"),
        sa.CheckConstraint("status IN ('OPEN', 'CLOSED')", name="ck_paper_trade_status"),
        sa.CheckConstraint("lot_size > 0", name="ck_paper_trade_lot_size_positive"),
    )
    op.create_index("ix_paper_trades_user_id", "paper_trades", ["user_id"])
    op.create_index("ix_paper_trades_status", "paper_trades", ["status"])
    op.create_table(
        "paper_trade_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("paper_trade_id", sa.Integer(), sa.ForeignKey("paper_trades.id", ondelete="SET NULL"), nullable=True),
        sa.Column("idempotency_key", sa.String(36), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(256), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_paper_trade_events_user_id", "paper_trade_events", ["user_id"])
    op.create_index("ix_paper_trade_events_paper_trade_id", "paper_trade_events", ["paper_trade_id"])
    op.create_index("ix_paper_trade_events_idempotency_key", "paper_trade_events", ["idempotency_key"])
    op.create_table(
        "paper_risk_breach_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("trading_day", sa.Date(), nullable=False),
        sa.Column("observed_daily_pnl", sa.Numeric(16, 2), nullable=False),
        sa.Column("maximum_daily_loss", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("trading_day", "event_type", name="uq_paper_risk_breach_day_type"),
    )


def downgrade() -> None:
    op.drop_table("paper_risk_breach_events")
    op.drop_index("ix_paper_trade_events_idempotency_key", table_name="paper_trade_events")
    op.drop_index("ix_paper_trade_events_paper_trade_id", table_name="paper_trade_events")
    op.drop_index("ix_paper_trade_events_user_id", table_name="paper_trade_events")
    op.drop_table("paper_trade_events")
    op.drop_index("ix_paper_trades_status", table_name="paper_trades")
    op.drop_index("ix_paper_trades_user_id", table_name="paper_trades")
    op.drop_table("paper_trades")
