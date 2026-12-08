import ipaddress
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_manager
from app.broker import is_valid_exness_account
from app.models import MT5Heartbeat, ManagerSettings, User
from app.risk_engine import apply_daily_loss_breach, calculate_daily_pnl
from app.trading_schedule import is_trading_window_open, manager_override_is_active
from app.schemas import MT5HeartbeatRequest, MT5StatusResponse

router = APIRouter(tags=["local Exness MT5 monitor"])
HEARTBEAT_TIMEOUT = timedelta(seconds=30)
EXECUTION_BRIDGE_TIMEOUT = timedelta(seconds=10)


def _is_loopback(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    try:
        return ipaddress.ip_address(client.host).is_loopback
    except ValueError:
        return False


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@router.post("/mt5/heartbeat", status_code=status.HTTP_202_ACCEPTED)
def receive_heartbeat(
    payload: MT5HeartbeatRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if not _is_loopback(request):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Heartbeat is restricted to localhost")
    if request.headers.get("origin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Browser-origin heartbeats are not accepted")

    valid_account = is_valid_exness_account(payload.account_server, payload.account_mode, payload.is_demo)
    valid_connection = valid_account and payload.terminal_connected
    heartbeat = db.get(MT5Heartbeat, 1)
    if heartbeat is None:
        heartbeat = MT5Heartbeat(id=1)
        db.add(heartbeat)
    heartbeat.account_server = payload.account_server
    heartbeat.account_currency = payload.account_currency
    heartbeat.account_mode = payload.account_mode
    heartbeat.stop_loss_pips = payload.stop_loss_pips
    heartbeat.balance = payload.balance
    heartbeat.equity = payload.equity
    heartbeat.is_demo = payload.is_demo
    heartbeat.terminal_connected = payload.terminal_connected
    heartbeat.xauusd_available = payload.xauusd_available
    heartbeat.xauusd_symbol = payload.xauusd_symbol
    heartbeat.daily_realized_pnl = payload.daily_realized_pnl
    heartbeat.open_floating_pnl = payload.open_floating_pnl
    heartbeat.daily_pnl = calculate_daily_pnl(payload.daily_realized_pnl, payload.open_floating_pnl)
    heartbeat.open_positions_count = payload.open_positions_count
    heartbeat.open_positions = [position.model_dump(mode="json") for position in payload.open_positions]
    heartbeat.account_positions = [position.model_dump(mode="json") for position in payload.account_positions]
    heartbeat.broker_trading_day = payload.broker_trading_day
    heartbeat.risk_day_basis = payload.risk_day_basis
    received_at = datetime.now(timezone.utc)
    invalid_quote_time = False
    if payload.quote_time_ms is not None:
        # Compare MT5's tick time with MT5's own server time. Broker server clocks
        # can be hours ahead of local UTC, so comparing the raw tick epoch to the
        # computer's clock incorrectly rejects valid quotes.
        quote_age_ms = payload.terminal_time_ms - payload.quote_time_ms
        if quote_age_ms < -1000 or quote_age_ms > 604800000:
            heartbeat.xauusd_bid = None
            heartbeat.xauusd_ask = None
            heartbeat.quote_at = None
            heartbeat.quote_direction = None
            invalid_quote_time = True
        else:
            previous_bid = heartbeat.xauusd_bid
            heartbeat.xauusd_bid = payload.xauusd_bid
            heartbeat.xauusd_ask = payload.xauusd_ask
            heartbeat.quote_at = received_at - timedelta(milliseconds=max(0, quote_age_ms))
            heartbeat.quote_direction = (
                "UP" if previous_bid is not None and payload.xauusd_bid > previous_bid
                else "DOWN" if previous_bid is not None and payload.xauusd_bid < previous_bid
                else "UNCHANGED" if previous_bid is not None
                else None
            )
    else:
        heartbeat.xauusd_bid = None
        heartbeat.xauusd_ask = None
        heartbeat.quote_at = None
        heartbeat.quote_direction = None
    heartbeat.valid_demo_connection = valid_connection
    heartbeat.received_at = received_at
    db.commit()

    # Persist invalid reports so a previous valid heartbeat cannot stay displayed as current.
    if not valid_account:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A valid Exness MT5 demo or real account is required")
    if not payload.terminal_connected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The MT5 terminal is not connected")
    apply_daily_loss_breach(db, received_at)
    db.commit()
    if invalid_quote_time:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The XAUUSD quote timestamps are inconsistent")
    return {"accepted": True, "local_development_test": True}


def _status(heartbeat: MT5Heartbeat | None, settings: ManagerSettings | None, now: datetime) -> MT5StatusResponse:
    if heartbeat is None:
        return MT5StatusResponse(
            connected=False,
            account_server=None,
            account_currency=None,
            account_mode=None,
            stop_loss_pips=None,
            demo_account_confirmed=None,
            exness_account_confirmed=None,
            terminal_connected=None,
            balance=None,
            equity=None,
            xauusd_available=None,
            xauusd_symbol=None,
            daily_pnl=None,
            open_positions_count=None,
            broker_trading_day=None,
            risk_day_basis=None,
            risk_data_available=False,
            trading_enabled=bool(settings and (manager_override_is_active(settings, now) or is_trading_window_open(now))),
            daily_loss_breached=False,
            last_heartbeat_at=None,
            execution_bridge_status="OFFLINE",
            last_execution_poll_at=None,
        )

    fresh = now - _aware(heartbeat.received_at) <= HEARTBEAT_TIMEOUT
    if not fresh:
        return MT5StatusResponse(
            connected=False,
            account_server=None,
            account_currency=None,
            account_mode=None,
            stop_loss_pips=None,
            demo_account_confirmed=None,
            exness_account_confirmed=None,
            terminal_connected=None,
            balance=None,
            equity=None,
            xauusd_available=None,
            xauusd_symbol=None,
            daily_pnl=None,
            open_positions_count=None,
            broker_trading_day=None,
            risk_day_basis=None,
            risk_data_available=False,
            trading_enabled=bool(settings and (manager_override_is_active(settings, now) or is_trading_window_open(now))),
            daily_loss_breached=False,
            last_heartbeat_at=heartbeat.received_at,
            execution_bridge_status="OFFLINE",
            last_execution_poll_at=heartbeat.execution_bridge_at,
        )

    risk_available = (
        heartbeat.valid_demo_connection
        and heartbeat.daily_pnl is not None
        and heartbeat.open_positions_count is not None
        and heartbeat.broker_trading_day is not None
        and heartbeat.risk_day_basis in {"BROKER_SERVER", "UTC_FALLBACK"}
        and abs((heartbeat.broker_trading_day - now.date()).days) <= 1
    )
    loss_breached = bool(
        risk_available
        and settings
        and settings.maximum_daily_loss is not None
        and heartbeat.daily_pnl <= -settings.maximum_daily_loss
    )
    return MT5StatusResponse(
        connected=fresh and heartbeat.valid_demo_connection,
        account_server=heartbeat.account_server,
        account_currency=heartbeat.account_currency,
        account_mode=heartbeat.account_mode,
        stop_loss_pips=heartbeat.stop_loss_pips,
        demo_account_confirmed=heartbeat.is_demo and heartbeat.account_mode == "DEMO",
        exness_account_confirmed=is_valid_exness_account(heartbeat.account_server, heartbeat.account_mode, heartbeat.is_demo),
        terminal_connected=heartbeat.terminal_connected,
        balance=heartbeat.balance,
        equity=heartbeat.equity,
        xauusd_available=heartbeat.xauusd_available,
        xauusd_symbol=heartbeat.xauusd_symbol,
        daily_pnl=heartbeat.daily_pnl,
        open_positions_count=heartbeat.open_positions_count,
        broker_trading_day=heartbeat.broker_trading_day,
        risk_day_basis=heartbeat.risk_day_basis,
        risk_data_available=risk_available,
        trading_enabled=bool(settings and (manager_override_is_active(settings, now) or is_trading_window_open(now))),
        daily_loss_breached=loss_breached,
        last_heartbeat_at=heartbeat.received_at,
        execution_bridge_status=(
            "ONLINE"
            if heartbeat.execution_bridge_at is not None
            and now - _aware(heartbeat.execution_bridge_at) <= EXECUTION_BRIDGE_TIMEOUT
            else "OFFLINE"
        ),
        last_execution_poll_at=heartbeat.execution_bridge_at,
    )


@router.get("/manager/mt5-status", response_model=MT5StatusResponse)
def manager_mt5_status(
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> MT5StatusResponse:
    now = datetime.now(timezone.utc)
    settings = db.get(ManagerSettings, 1)
    apply_daily_loss_breach(db, now)
    db.commit()
    return _status(db.get(MT5Heartbeat, 1), settings, now)
