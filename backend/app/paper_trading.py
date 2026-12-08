from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import MT5Heartbeat, ManagerSettings, PaperRiskBreachEvent, PaperTrade
from app.risk_engine import HEARTBEAT_TIMEOUT, FUTURE_CLOCK_TOLERANCE, QUOTE_TIMEOUT, intent_rejection_reason

PAPER_CONTRACT_OUNCES_PER_LOT = Decimal("100")
MONEY_QUANTUM = Decimal("0.01")


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def paper_quote_is_fresh(heartbeat: MT5Heartbeat | None, now: datetime) -> bool:
    if heartbeat is None or not heartbeat.valid_demo_connection:
        return False
    received_at = _aware(heartbeat.received_at)
    quote_at = _aware(heartbeat.quote_at) if heartbeat.quote_at else None
    return bool(
        now - received_at <= HEARTBEAT_TIMEOUT
        and heartbeat.xauusd_available
        and heartbeat.xauusd_bid is not None
        and heartbeat.xauusd_ask is not None
        and quote_at is not None
        and quote_at <= now + FUTURE_CLOCK_TOLERANCE
        and now - quote_at <= QUOTE_TIMEOUT
    )


def calculate_paper_pnl(direction: str, lot_size: Decimal, entry_price: Decimal, bid: Decimal, ask: Decimal) -> Decimal:
    if direction == "BUY":
        raw_pnl = (bid - entry_price) * lot_size * PAPER_CONTRACT_OUNCES_PER_LOT
    elif direction == "SELL":
        raw_pnl = (entry_price - ask) * lot_size * PAPER_CONTRACT_OUNCES_PER_LOT
    else:
        raise ValueError("Paper direction must be BUY or SELL")
    return raw_pnl.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def refresh_open_paper_pnl(db: Session, heartbeat: MT5Heartbeat | None, now: datetime) -> None:
    if not paper_quote_is_fresh(heartbeat, now):
        return
    assert heartbeat is not None and heartbeat.xauusd_bid is not None and heartbeat.xauusd_ask is not None
    open_trades = db.scalars(select(PaperTrade).where(PaperTrade.status == "OPEN")).all()
    for trade in open_trades:
        trade.unrealized_pnl = calculate_paper_pnl(
            trade.direction,
            trade.lot_size,
            trade.entry_price,
            heartbeat.xauusd_bid,
            heartbeat.xauusd_ask,
        )


def daily_virtual_pnl(db: Session, trading_day: date) -> Decimal | None:
    realized = db.scalar(select(func.coalesce(func.sum(PaperTrade.realized_pnl), 0)).where(
        PaperTrade.status == "CLOSED",
        PaperTrade.exit_trading_day == trading_day,
    ))
    open_trades = db.scalars(select(PaperTrade).where(PaperTrade.status == "OPEN")).all()
    if any(trade.unrealized_pnl is None for trade in open_trades):
        return None
    floating = sum((trade.unrealized_pnl or Decimal("0.00") for trade in open_trades), Decimal("0.00"))
    return (Decimal(realized or 0) + floating).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def enforce_paper_daily_loss(db: Session, heartbeat: MT5Heartbeat, settings: ManagerSettings, now: datetime) -> tuple[str | None, Decimal | None]:
    trading_day = heartbeat.broker_trading_day
    if trading_day is None or settings.maximum_daily_loss is None:
        return "Daily virtual risk data is unavailable.", None
    refresh_open_paper_pnl(db, heartbeat, now)
    pnl = daily_virtual_pnl(db, trading_day)
    if pnl is None:
        return "Virtual position P/L is unavailable until a fresh quote arrives.", None
    breach = db.scalar(select(PaperRiskBreachEvent).where(
        PaperRiskBreachEvent.trading_day == trading_day,
        PaperRiskBreachEvent.event_type == "PAPER_DAILY_LOSS_LIMIT",
    ))
    if pnl <= -settings.maximum_daily_loss:
        if breach is None:
            db.add(PaperRiskBreachEvent(
                event_type="PAPER_DAILY_LOSS_LIMIT",
                trading_day=trading_day,
                observed_daily_pnl=pnl,
                maximum_daily_loss=settings.maximum_daily_loss,
                created_at=now,
            ))
        return "Daily virtual loss limit reached; new paper entries are blocked for this trading day.", pnl
    if breach is not None:
        return "Daily virtual loss limit was reached; new paper entries remain blocked for this trading day.", pnl
    return None, pnl


def paper_entry_rejection_reason(db: Session, now: datetime) -> tuple[str | None, Decimal | None, MT5Heartbeat | None, ManagerSettings | None]:
    # Serialize account-level entry checks so concurrent requests cannot both
    # pass the shared real-plus-virtual maximum-position limit.
    settings = db.scalar(select(ManagerSettings).where(ManagerSettings.id == 1).with_for_update())
    existing_reason, _ = intent_rejection_reason(db, now)
    heartbeat = db.get(MT5Heartbeat, 1)
    if existing_reason:
        return existing_reason, None, heartbeat, settings
    if settings is None:
        return "Manager settings are incomplete.", None, heartbeat, settings
    if not paper_quote_is_fresh(heartbeat, now):
        return "A fresh Exness MT5 XAUUSD quote is required.", None, heartbeat, settings
    assert heartbeat is not None
    if heartbeat.account_currency != "USD":
        return "Paper XAUUSD P/L requires the configured USD account currency.", None, heartbeat, settings
    if heartbeat.daily_pnl is None or heartbeat.open_positions_count is None or heartbeat.broker_trading_day is None:
        return "Fresh account risk telemetry is unavailable.", None, heartbeat, settings
    day_gap = abs((heartbeat.broker_trading_day - now.date()).days)
    if heartbeat.risk_day_basis not in {"BROKER_SERVER", "UTC_FALLBACK"} or day_gap > 1:
        return "Fresh trading-day telemetry is unavailable.", None, heartbeat, settings
    loss_reason, pnl = enforce_paper_daily_loss(db, heartbeat, settings, now)
    if loss_reason:
        return loss_reason, pnl, heartbeat, settings
    open_paper_count = db.scalar(select(func.count(PaperTrade.id)).where(PaperTrade.status == "OPEN")) or 0
    open_count = open_paper_count + heartbeat.open_positions_count
    if open_count >= settings.maximum_open_positions:
        return "Maximum open virtual positions reached.", pnl, heartbeat, settings
    return None, pnl, heartbeat, settings
