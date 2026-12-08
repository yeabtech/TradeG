"""Store MT5 XAUUSD quotes and non-executed Trader intents."""
from alembic import op
import sqlalchemy as sa


revision = "0004_live_quotes_trade_intents"
down_revision = "0003_mt5_heartbeat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mt5_heartbeats", sa.Column("xauusd_bid", sa.Numeric(16, 5), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("xauusd_ask", sa.Numeric(16, 5), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("quote_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("mt5_heartbeats", sa.Column("quote_direction", sa.String(length=10), nullable=True))
    op.create_table(
        "trade_intents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=36), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=4), nullable=False),
        sa.Column("lot_size", sa.Numeric(5, 2), nullable=False),
        sa.Column("quote_bid", sa.Numeric(16, 5), nullable=False),
        sa.Column("quote_ask", sa.Numeric(16, 5), nullable=False),
        sa.Column("quote_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("symbol = 'XAUUSD'", name="ck_trade_intent_symbol_xauusd"),
        sa.CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_trade_intent_direction"),
        sa.CheckConstraint("lot_size > 0", name="ck_trade_intent_lot_size_positive"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_trade_intent_user_idempotency"),
    )
    op.create_index("ix_trade_intents_user_id", "trade_intents", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_trade_intents_user_id", table_name="trade_intents")
    op.drop_table("trade_intents")
    op.drop_column("mt5_heartbeats", "quote_direction")
    op.drop_column("mt5_heartbeats", "quote_at")
    op.drop_column("mt5_heartbeats", "xauusd_ask")
    op.drop_column("mt5_heartbeats", "xauusd_bid")
