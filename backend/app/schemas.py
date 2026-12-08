from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, StrictInt, field_serializer, model_validator


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class PublicRole(str, Enum):
    MANAGER = "manager"
    TRADER = "trader"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    role: PublicRole
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> datetime:
        return _utc(value)


class InvitationCreateRequest(BaseModel):
    expires_in_hours: int = Field(default=72, ge=1, le=168)


class InvitationResponse(BaseModel):
    invitation_token: str
    expires_at: datetime

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> datetime:
        return _utc(value)


class InvitationStatus(BaseModel):
    id: int
    expires_at: datetime
    consumed: bool

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> datetime:
        return _utc(value)


class TraderRegistrationRequest(BaseModel):
    invitation_token: str = Field(min_length=32, max_length=128)
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    model_config = ConfigDict(extra="forbid")


class ManagerSettingsUpdate(BaseModel):
    fixed_lot_size: Decimal = Field(ge=Decimal("0.01"), le=Decimal("100"), max_digits=5, decimal_places=2)
    maximum_daily_loss: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=12, decimal_places=2)
    maximum_open_positions: int = Field(ge=1, le=100)
    trading_enabled: bool
    model_config = ConfigDict(extra="forbid")


class ManagerSettingsResponse(BaseModel):
    fixed_lot_size: Decimal | None
    maximum_daily_loss: Decimal | None
    maximum_open_positions: int | None
    trading_enabled: bool
    trading_override_until: datetime | None = None
    is_configured: bool
    updated_at: datetime | None

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class MT5OpenPosition(BaseModel):
    ticket: str = Field(pattern=r"^[0-9]{1,20}$")
    symbol: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    direction: Literal["BUY", "SELL"]
    volume: Decimal = Field(gt=0, le=Decimal("10000"), max_digits=8, decimal_places=2)
    entry_price: Decimal = Field(gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    stop_loss_price: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    take_profit_price: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    net_pnl: Decimal = Field(ge=Decimal("-1000000000000"), le=Decimal("1000000000000"), max_digits=16, decimal_places=2)
    model_config = ConfigDict(extra="forbid")


class MT5AccountPosition(BaseModel):
    ticket: str = Field(pattern=r"^[0-9]{1,20}$")
    symbol: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._#-]+$")
    model_config = ConfigDict(extra="forbid")


class MT5HeartbeatRequest(BaseModel):
    account_server: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9 ._-]+$")
    account_currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    account_mode: Literal["DEMO", "CONTEST", "REAL", "UNKNOWN"]
    stop_loss_pips: Literal[100]
    balance: Decimal = Field(ge=0, le=Decimal("1000000000000"), max_digits=16, decimal_places=2)
    equity: Decimal = Field(ge=0, le=Decimal("1000000000000"), max_digits=16, decimal_places=2)
    is_demo: StrictBool
    terminal_connected: StrictBool
    xauusd_available: StrictBool
    xauusd_symbol: str | None = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    xauusd_bid: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    xauusd_ask: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    quote_time_ms: int | None = Field(default=None, ge=1, le=9999999999999)
    terminal_time_ms: int | None = Field(default=None, ge=1, le=9999999999999)
    daily_realized_pnl: Decimal | None = Field(default=None, ge=Decimal("-1000000000000"), le=Decimal("1000000000000"), max_digits=16, decimal_places=2)
    open_floating_pnl: Decimal | None = Field(default=None, ge=Decimal("-1000000000000"), le=Decimal("1000000000000"), max_digits=16, decimal_places=2)
    open_positions_count: StrictInt | None = Field(default=None, ge=0, le=100000)
    open_positions: list["MT5OpenPosition"] = Field(default_factory=list, max_length=1000)
    account_positions: list[MT5AccountPosition] = Field(default_factory=list, max_length=1000)
    broker_trading_day: date | None = None
    risk_day_basis: Literal["BROKER_SERVER", "UTC_FALLBACK"] | None = None
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_quote(self):
        quote_parts = (self.xauusd_bid, self.xauusd_ask, self.quote_time_ms, self.terminal_time_ms)
        if any(value is not None for value in quote_parts) and not all(value is not None for value in quote_parts):
            raise ValueError("BID, ASK, and quote timestamp must be supplied together")
        if self.xauusd_bid is not None and self.xauusd_ask < self.xauusd_bid:
            raise ValueError("ASK must be greater than or equal to BID")
        if any(value is not None for value in quote_parts) and not self.xauusd_available:
            raise ValueError("A quote cannot be supplied when XAUUSD is unavailable")
        risk_day_parts = (self.broker_trading_day, self.risk_day_basis)
        if any(value is not None for value in risk_day_parts) and not all(value is not None for value in risk_day_parts):
            raise ValueError("Trading day and time basis must be supplied together")
        return self


class MT5StatusResponse(BaseModel):
    connected: bool
    account_server: str | None
    account_currency: str | None
    account_mode: Literal["DEMO", "CONTEST", "REAL", "UNKNOWN"] | None = None
    stop_loss_pips: int | None = None
    demo_account_confirmed: bool | None
    exness_account_confirmed: bool | None = None
    terminal_connected: bool | None
    balance: Decimal | None
    equity: Decimal | None
    xauusd_available: bool | None
    xauusd_symbol: str | None = None
    daily_pnl: Decimal | None = None
    open_positions_count: int | None = None
    broker_trading_day: date | None = None
    risk_day_basis: Literal["BROKER_SERVER", "UTC_FALLBACK"] | None = None
    risk_data_available: bool = False
    trading_enabled: bool = False
    daily_loss_breached: bool = False
    last_heartbeat_at: datetime | None
    execution_bridge_status: Literal["ONLINE", "OFFLINE"] = "OFFLINE"
    last_execution_poll_at: datetime | None = None
    local_development_test: bool = True

    @field_serializer("last_heartbeat_at")
    def serialize_last_heartbeat(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None

    @field_serializer("last_execution_poll_at")
    def serialize_execution_poll(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class TraderMarketStatusResponse(BaseModel):
    connection_status: Literal["CONNECTED", "DISCONNECTED"]
    quote_status: Literal["LIVE", "STALE", "UNAVAILABLE"]
    account_mode: Literal["DEMO", "CONTEST", "REAL", "UNKNOWN"] | None = None
    symbol: Literal["XAUUSD"]
    broker_symbol: str | None = None
    quote_unavailable_reason: str | None = None
    bid: Decimal | None
    ask: Decimal | None
    reference_price: Decimal | None
    quote_at: datetime | None
    direction: Literal["UP", "DOWN", "UNCHANGED"] | None
    trading_enabled: bool
    settings_configured: bool
    risk_data_available: bool = False
    can_submit_intent: bool
    unavailable_reason: str | None
    emergency_stop: bool = True
    account_currency: str | None = None
    open_positions: list["MT5OpenPosition"] = Field(default_factory=list)

    @field_serializer("quote_at")
    def serialize_quote_at(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class TradeIntentRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=16)
    direction: str = Field(min_length=1, max_length=8)
    lot_size: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=Decimal("100"), max_digits=5, decimal_places=2)
    model_config = ConfigDict(extra="forbid")


class PositionCloseCommandResponse(BaseModel):
    command_id: int
    position_ticket: str
    action: Literal["CLOSE", "BREAK_EVEN", "SET_TP"]
    target_profit_usd: Decimal | None = None
    state: Literal["QUEUED", "EXECUTING", "EXECUTED", "REJECTED", "FAILED", "UNKNOWN"]
    rejection_reason: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_times(self, value: datetime) -> datetime:
        return _utc(value)


class PositionTakeProfitRequest(BaseModel):
    target_profit_usd: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=12, decimal_places=2)
    model_config = ConfigDict(extra="forbid")


class TradeIntentResponse(BaseModel):
    id: int
    symbol: Literal["XAUUSD"]
    direction: Literal["BUY", "SELL"]
    lot_size: Decimal
    quote_bid: Decimal
    quote_ask: Decimal
    quote_at: datetime
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("quote_at", "created_at")
    def serialize_times(self, value: datetime) -> datetime:
        return _utc(value)


class ExecutionResponse(BaseModel):
    execution_id: int
    intent_id: int
    symbol: Literal["XAUUSD"]
    direction: Literal["BUY", "SELL"]
    lot_size: Decimal
    state: Literal["QUEUED", "EXECUTING", "EXECUTED", "PARTIALLY_EXECUTED", "REJECTED", "FAILED", "UNKNOWN"]
    created_at: datetime
    updated_at: datetime
    execution_at: datetime | None
    mt5_order_ticket: int | None
    mt5_deal_ticket: int | None
    executed_volume: Decimal | None
    execution_price: Decimal | None
    stop_loss_price: Decimal | None = None
    broker_retcode: int | None
    rejection_reason: str | None

    @field_serializer("created_at", "updated_at", "execution_at")
    def serialize_execution_times(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class ExecutionControlUpdate(BaseModel):
    emergency_stop: StrictBool
    model_config = ConfigDict(extra="forbid")


class ExecutionControlResponse(BaseModel):
    emergency_stop: bool
    updated_at: datetime | None

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class ExecutionJobResponse(BaseModel):
    execution_id: int
    symbol: Literal["XAUUSD"]
    direction: Literal["BUY", "SELL"]
    lot_size: Decimal
    state: Literal["EXECUTING", "UNKNOWN"]
    comment_tag: str


class ExecutionAuthorizationResponse(BaseModel):
    approved: bool
    reason: str | None


class ExecutionResultRequest(BaseModel):
    state: Literal["EXECUTED", "PARTIALLY_EXECUTED", "REJECTED", "FAILED", "UNKNOWN"]
    order_ticket: int | None = Field(default=None, ge=0)
    deal_ticket: int | None = Field(default=None, ge=0)
    executed_volume: Decimal | None = Field(default=None, ge=0, le=Decimal("100"), max_digits=5, decimal_places=2)
    execution_price: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    stop_loss_price: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"), max_digits=16, decimal_places=5)
    broker_retcode: int | None = Field(default=None, ge=0, le=2147483647)
    rejection_reason: str | None = Field(default=None, max_length=256)
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_result(self):
        if self.state in {"EXECUTED", "PARTIALLY_EXECUTED"}:
            if self.deal_ticket is None or self.executed_volume is None or self.executed_volume <= 0 or self.execution_price is None:
                raise ValueError("A confirmed execution requires deal ticket, positive volume, and price")
            if self.stop_loss_price is None:
                raise ValueError("A confirmed execution requires the submitted stop-loss price")
        if self.state in {"REJECTED", "FAILED"} and not self.rejection_reason:
            raise ValueError("A rejected or failed execution requires a reason")
        return self


class PaperTradeCreateRequest(BaseModel):
    symbol: Literal["XAUUSD"]
    direction: Literal["BUY", "SELL"]
    model_config = ConfigDict(extra="forbid")


class PaperTradeResponse(BaseModel):
    paper_label: Literal["PAPER"] = "PAPER"
    virtual_trade_id: int
    symbol: Literal["XAUUSD"]
    direction: Literal["BUY", "SELL"]
    lot_size: Decimal
    entry_price: Decimal
    entry_at: datetime
    status: Literal["OPEN", "CLOSED"]
    current_price: Decimal | None
    unrealized_pnl: Decimal | None
    exit_price: Decimal | None
    exit_at: datetime | None
    realized_pnl: Decimal | None

    @field_serializer("entry_at", "exit_at")
    def serialize_times(self, value: datetime | None) -> datetime | None:
        return _utc(value) if value is not None else None


class PaperBookResponse(BaseModel):
    paper_label: Literal["PAPER"] = "PAPER"
    account_currency: Literal["USD"] = "USD"
    contract_size_oz_per_lot: Decimal
    daily_virtual_pnl: Decimal | None
    can_open: bool
    blocked_reason: str | None
    open_positions: list[PaperTradeResponse]
    history: list[PaperTradeResponse]


