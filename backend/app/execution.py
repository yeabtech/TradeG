import ipaddress
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_csrf, require_manager, require_trader
from app.broker import is_valid_exness_account
from app.models import ExecutionControl, ExecutionEvent, ExecutionRecord, MT5Heartbeat, ManagerSettings, PositionCloseCommand, User
from app.risk_engine import HEARTBEAT_TIMEOUT, intent_rejection_reason
from app.schemas import (
    ExecutionControlResponse,
    ExecutionControlUpdate,
    ExecutionAuthorizationResponse,
    ExecutionJobResponse,
    ExecutionResponse,
    ExecutionResultRequest,
)

router = APIRouter(tags=["Exness MT5 execution"])
CLAIM_TIMEOUT = timedelta(seconds=20)
FINAL_STATES = {"EXECUTED", "PARTIALLY_EXECUTED", "REJECTED", "FAILED"}


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _local_bridge_request(request: Request) -> bool:
    client = request.client
    if client is None or request.headers.get("origin"):
        return False
    try:
        return ipaddress.ip_address(client.host).is_loopback
    except ValueError:
        return False


def _require_local_bridge(request: Request) -> None:
    if not _local_bridge_request(request):
        raise HTTPException(status_code=403, detail="Execution bridge is restricted to localhost")


@router.post("/mt5/position-close-jobs/next")
def next_position_close_job(request: Request, db: Session = Depends(get_db)) -> dict[str, object]:
    _require_local_bridge(request)
    now = datetime.now(timezone.utc)
    heartbeat = db.get(MT5Heartbeat, 1)
    if heartbeat is None or not heartbeat.valid_demo_connection or now - _aware(heartbeat.received_at) > HEARTBEAT_TIMEOUT:
        db.commit()
        return {"job": None}
    stale_executing = db.scalars(select(PositionCloseCommand).where(
        PositionCloseCommand.state == "EXECUTING",
        PositionCloseCommand.updated_at < now - CLAIM_TIMEOUT,
    )).all()
    for stale in stale_executing:
        stale.state = "UNKNOWN"
        stale.updated_at = now
        stale.rejection_reason = "MT5 position action timed out; checking the live position before any retry."
    live_positions = heartbeat.account_positions or heartbeat.open_positions or []
    live_tickets = {str(item.get("ticket")) for item in live_positions}
    unresolved = db.scalars(select(PositionCloseCommand).where(PositionCloseCommand.state == "UNKNOWN")).all()
    for prior in unresolved:
        if prior.action == "CLOSE" and str(prior.position_ticket) not in live_tickets:
            prior.state = "EXECUTED"
            prior.completed_at = now
            prior.updated_at = now
            prior.rejection_reason = None
    command = db.scalar(select(PositionCloseCommand).where(
        PositionCloseCommand.state == "QUEUED",
    ).order_by(
        case((PositionCloseCommand.action == "CLOSE", 0), else_=1),
        PositionCloseCommand.created_at,
    ).limit(1))
    if command is None:
        db.commit()
        return {"job": None}
    positions = live_positions
    position = next((item for item in positions if str(item.get("ticket")) == str(command.position_ticket)), None)
    if position is None:
        command.state = "EXECUTED" if command.action == "CLOSE" else "REJECTED"
        command.completed_at = now
        command.updated_at = now
        command.rejection_reason = "Position was already closed before the request was processed." if command.action == "CLOSE" else "Position is no longer open; no position changes were made."
        db.commit()
        return {"job": None}
    claimed = db.execute(
        update(PositionCloseCommand)
        .where(PositionCloseCommand.id == command.id, PositionCloseCommand.state == "QUEUED")
        .values(state="EXECUTING", updated_at=now)
    )
    if claimed.rowcount != 1:
        db.rollback()
        return {"job": None}
    db.commit()
    return {
        "job": {
            "command_id": command.id,
            "ticket": str(command.position_ticket),
            "symbol": command.symbol,
            "action": command.action,
            "target_profit_usd": float(command.target_profit_usd) if command.target_profit_usd is not None else None,
        }
    }


@router.post("/mt5/position-close-jobs/{command_id}/result")
def report_position_close_result(command_id: int, request: Request, payload: dict[str, object], db: Session = Depends(get_db)) -> dict[str, object]:
    _require_local_bridge(request)
    state = payload.get("state")
    if state not in {"EXECUTED", "REJECTED", "FAILED", "UNKNOWN"}:
        raise HTTPException(status_code=422, detail="Invalid position-close result")
    command = db.get(PositionCloseCommand, command_id)
    if command is None:
        raise HTTPException(status_code=404, detail="Position-close command not found")
    if command.state not in {"EXECUTING", "UNKNOWN"}:
        return {"command_id": command.id, "state": command.state}
    now = datetime.now(timezone.utc)
    command.state = str(state)
    command.rejection_reason = str(payload.get("reason", ""))[:256] or None
    command.updated_at = now
    if state in {"EXECUTED", "REJECTED", "FAILED"}:
        command.completed_at = now
    db.commit()
    return {"command_id": command.id, "state": command.state}


def _control(db: Session, *, lock: bool = False) -> ExecutionControl:
    control = (
        db.scalar(select(ExecutionControl).where(ExecutionControl.id == 1).with_for_update())
        if lock
        else db.get(ExecutionControl, 1)
    )
    if control is None:
        control = ExecutionControl(id=1, emergency_stop=True, updated_at=datetime.now(timezone.utc))
        db.add(control)
        db.flush()
    return control


def _record_event(
    db: Session,
    execution: ExecutionRecord,
    new_state: str,
    now: datetime,
    reason: str | None = None,
) -> None:
    previous = execution.state
    execution.state = new_state
    execution.updated_at = now
    if new_state in FINAL_STATES:
        execution.execution_at = now
    db.add(ExecutionEvent(
        execution_id=execution.id,
        previous_state=previous,
        state=new_state,
        reason=reason[:256] if reason else None,
        created_at=now,
    ))


def _serialize(execution: ExecutionRecord) -> ExecutionResponse:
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
        stop_loss_price=execution.stop_loss_price,
        broker_retcode=execution.broker_retcode,
        rejection_reason=execution.rejection_reason,
    )


@router.get("/manager/execution-control", response_model=ExecutionControlResponse)
def read_execution_control(
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> ExecutionControlResponse:
    control = _control(db)
    db.commit()
    return ExecutionControlResponse(emergency_stop=control.emergency_stop, updated_at=control.updated_at)


@router.put("/manager/execution-control", response_model=ExecutionControlResponse)
def update_execution_control(
    payload: ExecutionControlUpdate,
    manager: User = Depends(require_manager),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ExecutionControlResponse:
    now = datetime.now(timezone.utc)
    control = _control(db, lock=True)
    if not payload.emergency_stop:
        heartbeat = db.get(MT5Heartbeat, 1)
        if (
            heartbeat is None
            or not heartbeat.valid_demo_connection
            or not is_valid_exness_account(heartbeat.account_server, heartbeat.account_mode, heartbeat.is_demo)
            or now - _aware(heartbeat.received_at) > HEARTBEAT_TIMEOUT
        ):
            raise HTTPException(status_code=409, detail="A fresh verified Exness MT5 demo or real account is required to enable execution")
        unresolved = db.scalar(select(ExecutionRecord.id).where(ExecutionRecord.state == "UNKNOWN").limit(1))
        if unresolved is not None:
            raise HTTPException(status_code=409, detail="Unknown executions must be reconciled before enabling new execution")
    control.emergency_stop = payload.emergency_stop
    control.updated_by_id = manager.id
    control.updated_at = now
    if payload.emergency_stop:
        queued = db.scalars(select(ExecutionRecord).where(ExecutionRecord.state == "QUEUED")).all()
        for execution in queued:
            execution.rejection_reason = "Emergency execution stop is active."
            _record_event(db, execution, "REJECTED", now, execution.rejection_reason)
    db.commit()
    return ExecutionControlResponse(emergency_stop=control.emergency_stop, updated_at=control.updated_at)


@router.get("/manager/executions", response_model=list[ExecutionResponse])
def manager_executions(
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[ExecutionResponse]:
    records = db.scalars(select(ExecutionRecord).order_by(ExecutionRecord.created_at.desc()).limit(50)).all()
    return [_serialize(record) for record in records]


@router.get("/trader/executions/{execution_id}", response_model=ExecutionResponse)
def trader_execution(
    execution_id: int,
    trader: User = Depends(require_trader),
    db: Session = Depends(get_db),
) -> ExecutionResponse:
    execution = db.get(ExecutionRecord, execution_id)
    if execution is None or execution.user_id != trader.id:
        raise HTTPException(status_code=404, detail="Execution record not found")
    return _serialize(execution)


@router.post("/mt5/execution-jobs/next")
def next_execution_job(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, ExecutionJobResponse | None]:
    _require_local_bridge(request)
    now = datetime.now(timezone.utc)
    heartbeat = db.get(MT5Heartbeat, 1)
    if heartbeat is not None:
        heartbeat.execution_bridge_at = now
    db.scalar(select(ManagerSettings).where(ManagerSettings.id == 1).with_for_update())
    control = _control(db, lock=True)

    executing = db.scalars(select(ExecutionRecord).where(ExecutionRecord.state == "EXECUTING")).all()
    for execution in executing:
        if execution.claimed_at is None or _aware(execution.claimed_at) >= now - CLAIM_TIMEOUT:
            continue
        _record_event(db, execution, "UNKNOWN", now, "MT5 response timed out; reconcile before any further action.")
    db.flush()

    if control.emergency_stop:
        db.commit()
        return {"job": None}

    # Unknown outcomes are surfaced only for history reconciliation, never resubmission.
    unresolved = db.scalar(select(ExecutionRecord).where(
        ExecutionRecord.state == "UNKNOWN",
    ).order_by(ExecutionRecord.created_at).limit(1))
    if unresolved is not None:
        db.commit()
        return {"job": ExecutionJobResponse(
            execution_id=unresolved.id,
            symbol="XAUUSD",
            direction=unresolved.direction,
            lot_size=unresolved.lot_size,
            state="UNKNOWN",
            comment_tag=f"TG{unresolved.id}",
        )}

    candidate = db.scalar(select(ExecutionRecord).where(
        ExecutionRecord.state == "QUEUED",
    ).order_by(ExecutionRecord.created_at).limit(1))
    if candidate is None:
        db.commit()
        return {"job": None}

    reason, lot_size = intent_rejection_reason(
        db,
        now,
        reserve_execution_slots=True,
        exclude_execution_id=candidate.id,
    )
    if (
        reason is not None
        or lot_size != candidate.lot_size
        or heartbeat is None
        or not heartbeat.valid_demo_connection
        or not is_valid_exness_account(heartbeat.account_server, heartbeat.account_mode, heartbeat.is_demo)
    ):
        rejection = reason or "The Exness account or Manager lot size changed before execution."
        _record_event(db, candidate, "REJECTED", now, rejection)
        candidate.rejection_reason = rejection
        db.commit()
        return {"job": None}

    # Conditional update ensures only one local EA can claim a queued request.
    claimed = db.execute(
        update(ExecutionRecord)
        .where(ExecutionRecord.id == candidate.id, ExecutionRecord.state == "QUEUED")
        .values(state="EXECUTING", claimed_at=now, updated_at=now)
    )
    if claimed.rowcount != 1:
        db.rollback()
        return {"job": None}
    db.add(ExecutionEvent(
        execution_id=candidate.id,
        previous_state="QUEUED",
        state="EXECUTING",
        reason="Claimed by the local MT5 bridge after final backend risk validation.",
        created_at=now,
    ))
    db.commit()
    return {"job": ExecutionJobResponse(
        execution_id=candidate.id,
        symbol="XAUUSD",
        direction=candidate.direction,
        lot_size=candidate.lot_size,
        state="EXECUTING",
        comment_tag=f"TG{candidate.id}",
    )}


@router.post("/mt5/execution-jobs/{execution_id}/result", response_model=ExecutionResponse)
def report_execution_result(
    execution_id: int,
    payload: ExecutionResultRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> ExecutionResponse:
    _require_local_bridge(request)
    execution = db.get(ExecutionRecord, execution_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Execution record not found")
    if execution.state not in {"EXECUTING", "UNKNOWN"}:
        if execution.state in FINAL_STATES:
            return _serialize(execution)
        raise HTTPException(status_code=409, detail="Execution record is not awaiting a broker result")
    if payload.state in {"EXECUTED", "PARTIALLY_EXECUTED"}:
        if payload.executed_volume is None or payload.executed_volume > execution.lot_size:
            raise HTTPException(status_code=422, detail="Executed volume exceeds the approved lot size")
        is_full = payload.executed_volume == execution.lot_size
        if (payload.state == "EXECUTED") != is_full:
            raise HTTPException(status_code=422, detail="Execution state does not match the confirmed filled volume")

    now = datetime.now(timezone.utc)
    execution.mt5_order_ticket = payload.order_ticket
    execution.mt5_deal_ticket = payload.deal_ticket
    execution.executed_volume = payload.executed_volume
    execution.execution_price = payload.execution_price
    execution.stop_loss_price = payload.stop_loss_price
    execution.broker_retcode = payload.broker_retcode
    execution.rejection_reason = payload.rejection_reason[:256] if payload.rejection_reason else None
    execution.execution_at = now if payload.state in FINAL_STATES else None
    _record_event(db, execution, payload.state, now, payload.rejection_reason)
    db.commit()
    db.refresh(execution)
    return _serialize(execution)


@router.post("/mt5/execution-jobs/{execution_id}/authorize", response_model=ExecutionAuthorizationResponse)
def authorize_execution(
    execution_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> ExecutionAuthorizationResponse:
    _require_local_bridge(request)
    execution = db.get(ExecutionRecord, execution_id)
    if execution is None or execution.state != "EXECUTING":
        raise HTTPException(status_code=409, detail="Execution is no longer awaiting authorization")
    now = datetime.now(timezone.utc)
    db.scalar(select(ManagerSettings).where(ManagerSettings.id == 1).with_for_update())
    control = _control(db, lock=True)
    reason, lot_size = intent_rejection_reason(
        db,
        now,
        reserve_execution_slots=True,
        exclude_execution_id=execution.id,
    )
    heartbeat = db.get(MT5Heartbeat, 1)
    if control.emergency_stop:
        reason = "Emergency execution stop is active."
    elif (
        reason is None
        and (
            lot_size != execution.lot_size
            or heartbeat is None
            or not heartbeat.valid_demo_connection
            or not is_valid_exness_account(heartbeat.account_server, heartbeat.account_mode, heartbeat.is_demo)
        )
    ):
        reason = "The Exness account or Manager lot size changed before execution."
    if reason is not None:
        execution.rejection_reason = reason
        _record_event(db, execution, "REJECTED", now, reason)
        db.commit()
        return ExecutionAuthorizationResponse(approved=False, reason=reason)
    db.commit()
    return ExecutionAuthorizationResponse(approved=True, reason=None)
