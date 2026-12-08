import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Role(str, enum.Enum):
    MANAGER = "manager"
    TRADER = "trader"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("uq_users_single_manager", "role", unique=True, sqlite_where=text("role = 'manager'"), postgresql_where=text("role = 'manager'")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False, length=16, values_callable=lambda roles: [role.value for role in roles]), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    sessions: Mapped[list["LoginSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class LoginSession(Base):
    __tablename__ = "login_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped[User] = relationship(back_populates="sessions")


class TraderInvitation(Base):
    __tablename__ = "trader_invitations"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_trader_invitation_token_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ManagerSettings(Base):
    __tablename__ = "manager_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_manager_settings_singleton"),
        CheckConstraint("fixed_lot_size IS NULL OR (fixed_lot_size >= 0.01 AND fixed_lot_size <= 100)", name="ck_manager_settings_lot_range"),
        CheckConstraint("maximum_daily_loss IS NULL OR (maximum_daily_loss > 0 AND maximum_daily_loss <= 1000000)", name="ck_manager_settings_daily_loss_range"),
        CheckConstraint("maximum_open_positions IS NULL OR (maximum_open_positions >= 1 AND maximum_open_positions <= 100)", name="ck_manager_settings_positions_range"),
        CheckConstraint("NOT trading_enabled OR (fixed_lot_size IS NOT NULL AND maximum_daily_loss IS NOT NULL AND maximum_open_positions IS NOT NULL)", name="ck_manager_settings_enabled_configured"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fixed_lot_size: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    maximum_daily_loss: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    maximum_open_positions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trading_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    trading_override_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MT5Heartbeat(Base):
    __tablename__ = "mt5_heartbeats"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_mt5_heartbeats_singleton"),
        CheckConstraint("balance >= 0 AND equity >= 0", name="ck_mt5_heartbeats_nonnegative_values"),
        CheckConstraint("open_positions_count IS NULL OR open_positions_count >= 0", name="ck_mt5_heartbeats_nonnegative_positions"),
        CheckConstraint("NOT valid_demo_connection OR (account_mode IN ('DEMO', 'REAL') AND is_demo = (account_mode = 'DEMO') AND terminal_connected AND lower(account_server) LIKE 'exness%' AND stop_loss_pips = 100)", name="ck_mt5_heartbeats_valid_demo"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_server: Mapped[str] = mapped_column(String(128), nullable=False)
    account_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    account_mode: Mapped[str] = mapped_column(String(12), nullable=False)
    stop_loss_pips: Mapped[int | None] = mapped_column(Integer, nullable=True)
    balance: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    equity: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False)
    terminal_connected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    xauusd_available: Mapped[bool] = mapped_column(Boolean, nullable=False)
    xauusd_symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    xauusd_bid: Mapped[Decimal | None] = mapped_column(Numeric(16, 5), nullable=True)
    xauusd_ask: Mapped[Decimal | None] = mapped_column(Numeric(16, 5), nullable=True)
    quote_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quote_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    daily_realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    open_floating_pnl: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    daily_pnl: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    open_positions_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    open_positions: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    account_positions: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    broker_trading_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    risk_day_basis: Mapped[str | None] = mapped_column(String(20), nullable=True)
    valid_demo_connection: Mapped[bool] = mapped_column(Boolean, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    execution_bridge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TradeIntent(Base):
    __tablename__ = "trade_intents"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_trade_intent_user_idempotency"),
        CheckConstraint("symbol = 'XAUUSD'", name="ck_trade_intent_symbol_xauusd"),
        CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_trade_intent_direction"),
        CheckConstraint("lot_size > 0", name="ck_trade_intent_lot_size_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    lot_size: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    quote_bid: Mapped[Decimal] = mapped_column(Numeric(16, 5), nullable=False)
    quote_ask: Mapped[Decimal] = mapped_column(Numeric(16, 5), nullable=False)
    quote_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ExecutionControl(Base):
    __tablename__ = "execution_controls"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_execution_controls_singleton"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ExecutionRecord(Base):
    __tablename__ = "execution_records"
    __table_args__ = (
        UniqueConstraint("intent_id", name="uq_execution_record_intent"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_execution_user_idempotency"),
        CheckConstraint("symbol = 'XAUUSD'", name="ck_execution_record_symbol_xauusd"),
        CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_execution_record_direction"),
        CheckConstraint("state IN ('QUEUED', 'EXECUTING', 'EXECUTED', 'PARTIALLY_EXECUTED', 'REJECTED', 'FAILED', 'UNKNOWN')", name="ck_execution_record_state"),
        CheckConstraint("lot_size > 0", name="ck_execution_record_lot_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    intent_id: Mapped[int] = mapped_column(ForeignKey("trade_intents.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    lot_size: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="QUEUED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mt5_order_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_deal_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    executed_volume: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    execution_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 5), nullable=True)
    stop_loss_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 5), nullable=True)
    broker_retcode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)


class ExecutionEvent(Base):
    __tablename__ = "execution_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("execution_records.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PositionCloseCommand(Base):
    __tablename__ = "position_close_commands"
    __table_args__ = (
        CheckConstraint("state IN ('QUEUED', 'EXECUTING', 'EXECUTED', 'REJECTED', 'FAILED', 'UNKNOWN')", name="ck_position_close_command_state"),
        CheckConstraint("action IN ('CLOSE', 'BREAK_EVEN', 'SET_TP')", name="ck_position_close_command_action"),
        CheckConstraint("(action = 'SET_TP' AND target_profit_usd IS NOT NULL AND target_profit_usd > 0) OR (action != 'SET_TP' AND target_profit_usd IS NULL)", name="ck_position_close_command_target_profit"),
        CheckConstraint("position_ticket > 0", name="ck_position_close_command_ticket"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    position_ticket: Mapped[int] = mapped_column(BigInteger, nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False, default="CLOSE")
    target_profit_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="QUEUED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)


class PaperTrade(Base):
    __tablename__ = "paper_trades"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_paper_trade_user_idempotency"),
        CheckConstraint("symbol = 'XAUUSD'", name="ck_paper_trade_symbol_xauusd"),
        CheckConstraint("direction IN ('BUY', 'SELL')", name="ck_paper_trade_direction"),
        CheckConstraint("status IN ('OPEN', 'CLOSED')", name="ck_paper_trade_status"),
        CheckConstraint("lot_size > 0", name="ck_paper_trade_lot_size_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False, default="XAUUSD")
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    lot_size: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(16, 5), nullable=False)
    entry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_trading_day: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="OPEN", index=True)
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 5), nullable=True)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_trading_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), nullable=True)


class PaperTradeEvent(Base):
    __tablename__ = "paper_trade_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_trade_id: Mapped[int | None] = mapped_column(ForeignKey("paper_trades.id", ondelete="SET NULL"), nullable=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PaperRiskBreachEvent(Base):
    __tablename__ = "paper_risk_breach_events"
    __table_args__ = (UniqueConstraint("trading_day", "event_type", name="uq_paper_risk_breach_day_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_day: Mapped[date] = mapped_column(Date, nullable=False)
    observed_daily_pnl: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    maximum_daily_loss: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IntentAudit(Base):
    __tablename__ = "intent_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    submitted_lot_size: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    manager_lot_size: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    trade_intent_id: Mapped[int | None] = mapped_column(ForeignKey("trade_intents.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RiskBreachEvent(Base):
    __tablename__ = "risk_breach_events"
    __table_args__ = (UniqueConstraint("trading_day", "event_type", name="uq_risk_breach_day_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_day: Mapped[date] = mapped_column(Date, nullable=False)
    observed_daily_pnl: Mapped[Decimal] = mapped_column(Numeric(16, 2), nullable=False)
    maximum_daily_loss: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_action: Mapped[str] = mapped_column(String(64), nullable=False)
    future_action_plan: Mapped[list[str]] = mapped_column(JSON, nullable=False)
