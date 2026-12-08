from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ExecutionRecord, MT5Heartbeat, ManagerSettings, PositionCloseCommand, RiskBreachEvent
from app.trading_schedule import is_trading_window_open, manager_override_is_active

HEARTBEAT_TIMEOUT = timedelta(seconds=30)
QUOTE_TIMEOUT = timedelta(seconds=15)
FUTURE_CLOCK_TOLERANCE = timedelta(seconds=5)
FUTURE_ACTION_PLAN = ["cancel_pending_orders"]


def calculate_daily_pnl(realized_pnl: Decimal | None, floating_pnl: Decimal | None) -> Decimal | None:
    """Combine MT5 realized day P/L with current floating account P/L, fail closed on gaps."""
    if realized_pnl is None or floating_pnl is None:
        return None
    return (realized_pnl + floating_pnl).quantize(Decimal("0.01"))


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _heartbeat_fresh(heartbeat: MT5Heartbeat | None, now: datetime) -> bool:
    return bool(
        heartbeat
        and heartbeat.valid_demo_connection
        and now - _aware(heartbeat.received_at) <= HEARTBEAT_TIMEOUT
    )


def _risk_day_current(heartbeat: MT5Heartbeat, now: datetime) -> bool:
    return bool(
        heartbeat.broker_trading_day is not None
        and heartbeat.risk_day_basis in {"BROKER_SERVER", "UTC_FALLBACK"}
        and abs((heartbeat.broker_trading_day - now.date()).days) <= 1
    )


def apply_daily_loss_breach(db: Session, now: datetime | None = None) -> bool:
    """Force permission off and record a single breach event for a broker day."""
    now = now or datetime.now(timezone.utc)
    heartbeat = db.get(MT5Heartbeat, 1)
    settings = db.scalar(select(ManagerSettings).where(ManagerSettings.id == 1).with_for_update())
    if settings is None or settings.maximum_daily_loss is None:
        return False
    if not _heartbeat_fresh(heartbeat, now):
        return False
    if (
        heartbeat.daily_pnl is None
        or not _risk_day_current(heartbeat, now)
    ):
        return False
    if heartbeat.daily_pnl > -settings.maximum_daily_loss:
        return False

    settings.trading_enabled = False
    existing = db.scalar(select(RiskBreachEvent).where(
        RiskBreachEvent.event_type == "DAILY_LOSS_LIMIT",
        RiskBreachEvent.trading_day == heartbeat.broker_trading_day,
    ))
    if existing is None:
        existing = RiskBreachEvent(
            event_type="DAILY_LOSS_LIMIT",
            trading_day=heartbeat.broker_trading_day,
            observed_daily_pnl=heartbeat.daily_pnl,
            maximum_daily_loss=settings.maximum_daily_loss,
            created_at=now,
            current_action="TRADING_PERMISSION_DISABLED_AND_CLOSE_ALL_QUEUED",
            future_action_plan=list(FUTURE_ACTION_PLAN),
        )
        db.add(existing)
    else:
        existing.current_action = "TRADING_PERMISSION_DISABLED_AND_CLOSE_ALL_QUEUED"
        existing.future_action_plan = list(FUTURE_ACTION_PLAN)

    # Keep closing any positions still present in the latest MT5 snapshot.
    # account_positions covers the whole account; open_positions is the legacy
    # XAUUSD-only fallback for EAs that have not sent the expanded heartbeat.
    positions = heartbeat.account_positions or heartbeat.open_positions or []
    position_by_ticket: dict[int, dict] = {}
    for position in positions:
        ticket_text = str(position.get("ticket", ""))
        symbol = str(position.get("symbol", ""))
        if not ticket_text.isdigit() or int(ticket_text) <= 0 or not symbol:
            continue
        position_by_ticket[int(ticket_text)] = position

    ticket_ids = list(position_by_ticket)
    latest_close_by_ticket: dict[int, PositionCloseCommand] = {}
    # Chunk the IN lookup below SQLite's parameter limit.
    for offset in range(0, len(ticket_ids), 500):
        chunk = ticket_ids[offset:offset + 500]
        prior_commands = db.scalars(select(PositionCloseCommand).where(
            PositionCloseCommand.position_ticket.in_(chunk),
            PositionCloseCommand.action == "CLOSE",
        ).order_by(PositionCloseCommand.created_at.desc())).all()
        for prior in prior_commands:
            latest_close_by_ticket.setdefault(prior.position_ticket, prior)

    for ticket_id, position in position_by_ticket.items():
        symbol = str(position.get("symbol", ""))
        prior = latest_close_by_ticket.get(ticket_id)
        if prior is not None and prior.state in {"QUEUED", "EXECUTING"}:
            continue
        if prior is None:
            db.add(PositionCloseCommand(
                user_id=None,
                position_ticket=ticket_id,
                symbol=symbol,
                action="CLOSE",
                state="QUEUED",
                created_at=now,
                updated_at=now,
            ))
        else:
            # The latest heartbeat still reports this ticket open, so retry a
            # prior UNKNOWN, FAILED, REJECTED, or completed close command.
            prior.symbol = symbol
            prior.state = "QUEUED"
            prior.created_at = now
            prior.updated_at = now
            prior.completed_at = None
            prior.rejection_reason = None
    return True


def intent_rejection_reason(
    db: Session,
    now: datetime,
    requested_lot_size: Decimal | None = None,
    *,
    reserve_execution_slots: bool = False,
    exclude_execution_id: int | None = None,
) -> tuple[str | None, Decimal | None]:
    """Return a fail-closed intent rejection reason and the authoritative lot size."""
    apply_daily_loss_breach(db, now)
    settings = db.get(ManagerSettings, 1)
    heartbeat = db.get(MT5Heartbeat, 1)
    if settings is None or any((
        settings.fixed_lot_size is None,
        settings.maximum_daily_loss is None,
        settings.maximum_open_positions is None,
    )):
        return "Manager settings are incomplete.", None
    manager_lot_size = settings.fixed_lot_size
    if not _heartbeat_fresh(heartbeat, now):
        return "MT5 demo connection is disconnected or stale.", manager_lot_size
    assert heartbeat is not None
    if not heartbeat.xauusd_available or heartbeat.quote_at is None or heartbeat.xauusd_bid is None or heartbeat.xauusd_ask is None:
        return "Fresh XAUUSD quote data is unavailable.", manager_lot_size
    quote_at = _aware(heartbeat.quote_at)
    if quote_at > now + FUTURE_CLOCK_TOLERANCE or now - quote_at > QUOTE_TIMEOUT:
        return "The XAUUSD quote is stale.", manager_lot_size
    if (
        heartbeat.daily_pnl is None
        or heartbeat.open_positions_count is None
        or not _risk_day_current(heartbeat, now)
    ):
        return "Fresh account risk data is unavailable.", manager_lot_size
    if heartbeat.daily_pnl <= -settings.maximum_daily_loss:
        return "Maximum daily loss reached; trading permission has been turned off.", manager_lot_size
    open_positions = heartbeat.open_positions_count
    if reserve_execution_slots:
        not_excluded = (
            ExecutionRecord.id != exclude_execution_id
            if exclude_execution_id is not None
            else True
        )
        queued_or_executing = db.scalar(select(func.count(ExecutionRecord.id)).where(
            ExecutionRecord.state.in_(("QUEUED", "EXECUTING")),
            not_excluded,
        )) or 0
        filled_since_heartbeat = db.scalar(select(func.count(ExecutionRecord.id)).where(
            ExecutionRecord.state.in_(("EXECUTED", "PARTIALLY_EXECUTED")),
            ExecutionRecord.execution_at > _aware(heartbeat.received_at),
            not_excluded,
        )) or 0
        open_positions += queued_or_executing + filled_since_heartbeat
    if open_positions >= settings.maximum_open_positions:
        return "Maximum open positions reached.", manager_lot_size
    if not is_trading_window_open(now) and not manager_override_is_active(settings, now):
        return "Trading permission is OFF outside the daily 07:30–21:00 Africa/Addis_Ababa schedule; the Manager can enable it manually.", manager_lot_size
    if requested_lot_size is not None and requested_lot_size != manager_lot_size:
        return "Submitted lot size does not match the Manager's saved lot size.", manager_lot_size
    return None, manager_lot_size
