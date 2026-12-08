from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_csrf, require_trader
from app.models import ExecutionControl, ExecutionEvent, ExecutionRecord, IntentAudit, MT5Heartbeat, ManagerSettings, PositionCloseCommand, TradeIntent, User
from app.risk_engine import HEARTBEAT_TIMEOUT, QUOTE_TIMEOUT, FUTURE_CLOCK_TOLERANCE, intent_rejection_reason
from app.trading_schedule import is_trading_window_open, manager_override_is_active
from app.schemas import ExecutionResponse, PositionCloseCommandResponse, PositionTakeProfitRequest, TraderMarketStatusResponse, TradeIntentRequest

router = APIRouter(prefix="/trader", tags=["trader"])


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _audit(
    *,
    trader: User,
    key: str,
    payload: TradeIntentRequest,
    outcome: str,
    reason: str | None,
    manager_lot_size: Decimal | None,
    intent_id: int | None = None,
    now: datetime,
) -> IntentAudit:
    return IntentAudit(
        user_id=trader.id,
        idempotency_key=key,
        symbol=payload.symbol,
        direction=payload.direction,
        outcome=outcome,
        reason=reason,
        submitted_lot_size=payload.lot_size,
        manager_lot_size=manager_lot_size,
        trade_intent_id=intent_id,
        created_at=now,
    )


def _market_status(db: Session, now: datetime) -> TraderMarketStatusResponse:
    heartbeat = db.get(MT5Heartbeat, 1)
    settings = db.get(ManagerSettings, 1)
    configured = settings is not None and all((
        settings.fixed_lot_size is not None,
        settings.maximum_daily_loss is not None,
        settings.maximum_open_positions is not None,
    ))
    connected = bool(
        heartbeat
        and heartbeat.valid_demo_connection
        and now - _aware(heartbeat.received_at) <= HEARTBEAT_TIMEOUT
    )
    quote_at = _aware(heartbeat.quote_at) if heartbeat and heartbeat.quote_at else None
    quote_exists = bool(
        heartbeat
        and heartbeat.xauusd_available
        and heartbeat.xauusd_bid is not None
        and heartbeat.xauusd_ask is not None
        and quote_at is not None
    )
    quote_fresh = bool(
        quote_exists
        and quote_at <= now + FUTURE_CLOCK_TOLERANCE
        and now - quote_at <= QUOTE_TIMEOUT
    )
    quote_status = "LIVE" if connected and quote_fresh else "STALE" if connected and quote_exists else "UNAVAILABLE"
    if not connected:
        quote_unavailable_reason = "Waiting for a valid, fresh Exness MT5 account heartbeat."
    elif heartbeat and (not heartbeat.xauusd_available or not heartbeat.xauusd_symbol):
        quote_unavailable_reason = "The EA has not found the Exness gold symbol. Make it visible in Market Watch; if it has a suffix, set GoldSymbolOverride to that exact symbol in the EA settings."
    elif quote_status == "STALE":
        quote_unavailable_reason = f"The {heartbeat.xauusd_symbol if heartbeat else 'XAUUSD'} quote is stale; waiting for a fresh MT5 tick."
    elif quote_status == "UNAVAILABLE":
        quote_unavailable_reason = f"No valid MT5 tick is available for {heartbeat.xauusd_symbol if heartbeat else 'XAUUSD'}."
    else:
        quote_unavailable_reason = None
    reason, _ = intent_rejection_reason(db, now, reserve_execution_slots=True)
    control = db.get(ExecutionControl, 1)
    emergency_stop = control is None or control.emergency_stop
    if reason is None and emergency_stop:
        reason = "Emergency execution stop is active."
    risk_data_available = bool(
        connected
        and heartbeat
        and heartbeat.daily_pnl is not None
        and heartbeat.open_positions_count is not None
        and heartbeat.broker_trading_day is not None
        and heartbeat.risk_day_basis in {"BROKER_SERVER", "UTC_FALLBACK"}
        and abs((heartbeat.broker_trading_day - now.date()).days) <= 1
    )
    bid = heartbeat.xauusd_bid if quote_status == "LIVE" and heartbeat else None
    ask = heartbeat.xauusd_ask if quote_status == "LIVE" and heartbeat else None
    return TraderMarketStatusResponse(
        connection_status="CONNECTED" if connected else "DISCONNECTED",
        quote_status=quote_status,
        account_mode=heartbeat.account_mode if connected and heartbeat else None,
        symbol="XAUUSD",
        broker_symbol=heartbeat.xauusd_symbol if connected and heartbeat else None,
        quote_unavailable_reason=quote_unavailable_reason,
        bid=bid,
        ask=ask,
        reference_price=(bid + ask) / Decimal("2") if bid is not None and ask is not None else None,
        quote_at=quote_at if quote_status == "LIVE" else None,
        direction=heartbeat.quote_direction if quote_status == "LIVE" and heartbeat else None,
        trading_enabled=bool(settings and (manager_override_is_active(settings, now) or is_trading_window_open(now))),
        settings_configured=configured,
        can_submit_intent=reason is None,
        unavailable_reason=reason,
        risk_data_available=risk_data_available,
        emergency_stop=emergency_stop,
        account_currency=heartbeat.account_currency if connected and heartbeat else None,
        open_positions=(heartbeat.open_positions or []) if connected and heartbeat else [],
    )


@router.get("/market-status", response_model=TraderMarketStatusResponse)
def trader_market_status(
    _trader: User = Depends(require_trader),
    db: Session = Depends(get_db),
) -> TraderMarketStatusResponse:
    response = _market_status(db, datetime.now(timezone.utc))
    db.commit()  # Persist a daily-loss shutoff detected during polling.
    return response


def _request_position_action(
    position_ticket: str,
    action: str,
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
    target_profit_usd: Decimal | None = None,
) -> PositionCloseCommandResponse:
    if not position_ticket.isdigit() or len(position_ticket) > 20 or int(position_ticket) <= 0:
        raise HTTPException(status_code=422, detail="Invalid MT5 position ticket")
    now = datetime.now(timezone.utc)
    heartbeat = db.get(MT5Heartbeat, 1)
    if (
        heartbeat is None
        or not heartbeat.valid_demo_connection
        or now - _aware(heartbeat.received_at) > HEARTBEAT_TIMEOUT
    ):
        raise HTTPException(status_code=409, detail="A fresh connected Exness MT5 account is required to manage a position")
    position = next((item for item in (heartbeat.open_positions or []) if str(item.get("ticket")) == position_ticket), None)
    if position is None:
        raise HTTPException(status_code=409, detail="This MT5 position is no longer open; refresh the trader page")
    if action == "SET_TP" and heartbeat.account_currency != "USD":
        raise HTTPException(status_code=409, detail="Dollar take-profit targets require an MT5 account denominated in USD")
    active = db.scalar(select(PositionCloseCommand).where(
        PositionCloseCommand.position_ticket == int(position_ticket),
        PositionCloseCommand.state.in_(["QUEUED", "EXECUTING", "UNKNOWN"]),
    ).limit(1))
    if active is not None:
        if active.action != action or active.target_profit_usd != target_profit_usd:
            raise HTTPException(status_code=409, detail="Another action for this position is still pending")
        return PositionCloseCommandResponse(
            command_id=active.id, position_ticket=str(active.position_ticket), action=active.action,
            target_profit_usd=active.target_profit_usd, state=active.state,
            rejection_reason=active.rejection_reason, created_at=active.created_at, updated_at=active.updated_at,
        )
    command = PositionCloseCommand(
        user_id=trader.id, position_ticket=int(position_ticket), symbol=str(position.get("symbol", "")),
        action=action, target_profit_usd=target_profit_usd, state="QUEUED", created_at=now, updated_at=now,
    )
    db.add(command)
    db.commit()
    db.refresh(command)
    return PositionCloseCommandResponse(
        command_id=command.id, position_ticket=str(command.position_ticket), action=command.action,
        target_profit_usd=command.target_profit_usd, state=command.state,
        rejection_reason=command.rejection_reason, created_at=command.created_at, updated_at=command.updated_at,
    )


@router.post("/positions/{position_ticket}/take-profit", response_model=PositionCloseCommandResponse, status_code=status.HTTP_202_ACCEPTED)
def request_take_profit(
    position_ticket: str,
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PositionCloseCommandResponse:
    return _request_position_action(position_ticket, "CLOSE", trader, _csrf, db)


@router.post("/positions/{position_ticket}/break-even", response_model=PositionCloseCommandResponse, status_code=status.HTTP_202_ACCEPTED)
def request_break_even(
    position_ticket: str,
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PositionCloseCommandResponse:
    return _request_position_action(position_ticket, "BREAK_EVEN", trader, _csrf, db)


@router.post("/positions/{position_ticket}/set-take-profit", response_model=PositionCloseCommandResponse, status_code=status.HTTP_202_ACCEPTED)
def request_dollar_take_profit(
    position_ticket: str,
    payload: PositionTakeProfitRequest,
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PositionCloseCommandResponse:
    return _request_position_action(
        position_ticket, "SET_TP", trader, _csrf, db, target_profit_usd=payload.target_profit_usd,
    )


@router.get("/position-commands/{command_id}", response_model=PositionCloseCommandResponse)
@router.get("/take-profit/{command_id}", response_model=PositionCloseCommandResponse)
def position_command_status(
    command_id: int,
    trader: User = Depends(require_trader),
    db: Session = Depends(get_db),
) -> PositionCloseCommandResponse:
    command = db.get(PositionCloseCommand, command_id)
    if command is None or command.user_id != trader.id:
        raise HTTPException(status_code=404, detail="Position request not found")
    return PositionCloseCommandResponse(
        command_id=command.id, position_ticket=str(command.position_ticket), action=command.action,
        target_profit_usd=command.target_profit_usd, state=command.state,
        rejection_reason=command.rejection_reason, created_at=command.created_at, updated_at=command.updated_at,
    )


@router.post("/intents", response_model=ExecutionResponse, status_code=status.HTTP_202_ACCEPTED)
def record_trade_intent(
    payload: TradeIntentRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=36, max_length=36),
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ExecutionResponse:
    try:
        key = str(UUID(idempotency_key))
    except ValueError:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key UUID is required") from None

    now = datetime.now(timezone.utc)
    settings = db.get(ManagerSettings, 1)
    manager_lot_size = settings.fixed_lot_size if settings else None
    if payload.symbol != "XAUUSD" or payload.direction not in {"BUY", "SELL"}:
        reason = "Only XAUUSD with BUY or SELL direction is permitted."
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="REJECTED", reason=reason, manager_lot_size=manager_lot_size, now=now))
        db.commit()
        raise HTTPException(status_code=422, detail=reason)

    duplicate = db.scalar(select(TradeIntent).where(
        TradeIntent.user_id == trader.id,
        TradeIntent.idempotency_key == key,
    ))
    if duplicate is not None:
        execution = db.scalar(select(ExecutionRecord).where(ExecutionRecord.intent_id == duplicate.id))
        if execution is None:
            raise HTTPException(status_code=409, detail="This key belongs to a prior non-execution intent; submit a new request key")
        prior_audit = db.scalar(select(IntentAudit).where(
            IntentAudit.user_id == trader.id,
            IntentAudit.idempotency_key == key,
            IntentAudit.outcome == "ACCEPTED",
        ).order_by(IntentAudit.id.desc()))
        if duplicate.symbol != payload.symbol or duplicate.direction != payload.direction or (
            prior_audit is not None and prior_audit.submitted_lot_size != payload.lot_size
        ):
            db.add(_audit(trader=trader, key=key, payload=payload, outcome="REJECTED", reason="Idempotency key reused with different request data.", manager_lot_size=manager_lot_size, now=now))
            db.commit()
            raise HTTPException(status_code=409, detail="This request key was already used for a different intent")
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="DUPLICATE", reason="Previously accepted intent returned; no new record created.", manager_lot_size=manager_lot_size, intent_id=duplicate.id, now=now))
        db.commit()
        return ExecutionResponse(
            execution_id=execution.id,
            intent_id=execution.intent_id,
            symbol=execution.symbol,
            direction=execution.direction,
            lot_size=execution.lot_size,
            state=execution.state,
            created_at=execution.created_at,
            updated_at=execution.updated_at,
            execution_at=execution.execution_at,
            mt5_order_ticket=execution.mt5_order_ticket,
            mt5_deal_ticket=execution.mt5_deal_ticket,
            executed_volume=execution.executed_volume,
            execution_price=execution.execution_price,
            broker_retcode=execution.broker_retcode,
            rejection_reason=execution.rejection_reason,
        )

    # Serialize position-slot reservations when using a row-locking database.
    db.scalar(select(ManagerSettings).where(ManagerSettings.id == 1).with_for_update())
    db.scalar(select(ExecutionControl).where(ExecutionControl.id == 1).with_for_update())
    reason, manager_lot_size = intent_rejection_reason(
        db,
        now,
        payload.lot_size,
        reserve_execution_slots=True,
    )
    if reason is not None:
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="REJECTED", reason=reason, manager_lot_size=manager_lot_size, now=now))
        db.commit()
        raise HTTPException(status_code=409, detail=reason)

    control = db.get(ExecutionControl, 1)
    if control is None or control.emergency_stop:
        reason = "Emergency execution stop is active."
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="REJECTED", reason=reason, manager_lot_size=manager_lot_size, now=now))
        db.commit()
        raise HTTPException(status_code=409, detail=reason)
    unresolved = db.scalar(select(ExecutionRecord.id).where(ExecutionRecord.state == "UNKNOWN").limit(1))
    if unresolved is not None:
        reason = "An execution has an unknown broker outcome; reconcile it before submitting another order."
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="REJECTED", reason=reason, manager_lot_size=manager_lot_size, now=now))
        db.commit()
        raise HTTPException(status_code=409, detail=reason)

    heartbeat = db.get(MT5Heartbeat, 1)
    assert manager_lot_size is not None
    assert heartbeat is not None and heartbeat.xauusd_bid is not None and heartbeat.xauusd_ask is not None and heartbeat.quote_at is not None
    intent = TradeIntent(
        user_id=trader.id,
        idempotency_key=key,
        symbol=payload.symbol,
        direction=payload.direction,
        lot_size=manager_lot_size,
        quote_bid=heartbeat.xauusd_bid,
        quote_ask=heartbeat.xauusd_ask,
        quote_at=heartbeat.quote_at,
        created_at=now,
    )
    db.add(intent)
    try:
        db.flush()
        execution = ExecutionRecord(
            intent_id=intent.id,
            user_id=trader.id,
            idempotency_key=key,
            symbol=intent.symbol,
            direction=intent.direction,
            lot_size=intent.lot_size,
            state="QUEUED",
            created_at=now,
            updated_at=now,
        )
        db.add(execution)
        db.flush()
        db.add(ExecutionEvent(
            execution_id=execution.id,
            previous_state=None,
            state="QUEUED",
            reason="Approved by the centralized backend risk engine and queued for the local demo bridge.",
            created_at=now,
        ))
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="ACCEPTED", reason=None, manager_lot_size=manager_lot_size, intent_id=intent.id, now=now))
        db.commit()
    except IntegrityError:
        db.rollback()
        duplicate = db.scalar(select(TradeIntent).where(
            TradeIntent.user_id == trader.id,
            TradeIntent.idempotency_key == key,
        ))
        if duplicate is None or duplicate.symbol != payload.symbol or duplicate.direction != payload.direction:
            raise HTTPException(status_code=409, detail="This intent was already submitted") from None
        execution = db.scalar(select(ExecutionRecord).where(ExecutionRecord.intent_id == duplicate.id))
        if execution is None:
            raise HTTPException(status_code=409, detail="This request was already submitted") from None
        db.add(_audit(trader=trader, key=key, payload=payload, outcome="DUPLICATE", reason="Concurrent duplicate request; existing intent returned.", manager_lot_size=manager_lot_size, intent_id=duplicate.id, now=now))
        db.commit()
    db.refresh(execution)
    return ExecutionResponse(
        execution_id=execution.id,
        intent_id=execution.intent_id,
        symbol=execution.symbol,
        direction=execution.direction,
        lot_size=execution.lot_size,
        state=execution.state,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
        execution_at=execution.execution_at,
        mt5_order_ticket=execution.mt5_order_ticket,
        mt5_deal_ticket=execution.mt5_deal_ticket,
        executed_volume=execution.executed_volume,
        execution_price=execution.execution_price,
        broker_retcode=execution.broker_retcode,
        rejection_reason=execution.rejection_reason,
    )
