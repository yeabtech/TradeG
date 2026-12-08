from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_csrf, require_trader
from app.models import MT5Heartbeat, PaperTrade, PaperTradeEvent, User
from app.paper_trading import (
    PAPER_CONTRACT_OUNCES_PER_LOT,
    calculate_paper_pnl,
    daily_virtual_pnl,
    paper_entry_rejection_reason,
    paper_quote_is_fresh,
    refresh_open_paper_pnl,
)
from app.schemas import PaperBookResponse, PaperTradeCreateRequest, PaperTradeResponse

router = APIRouter(prefix="/trader/paper", tags=["paper trading"])


def _serialize(trade: PaperTrade, heartbeat: MT5Heartbeat | None, fresh: bool) -> PaperTradeResponse:
    current_price = None
    unrealized_pnl = None
    if trade.status == "OPEN" and fresh and heartbeat is not None:
        if trade.direction == "BUY":
            current_price = heartbeat.xauusd_bid
        else:
            current_price = heartbeat.xauusd_ask
        unrealized_pnl = trade.unrealized_pnl
    return PaperTradeResponse(
        virtual_trade_id=trade.id,
        symbol="XAUUSD",
        direction=trade.direction,
        lot_size=trade.lot_size,
        entry_price=trade.entry_price,
        entry_at=trade.entry_at,
        status=trade.status,
        current_price=current_price,
        unrealized_pnl=unrealized_pnl,
        exit_price=trade.exit_price,
        exit_at=trade.exit_at,
        realized_pnl=trade.realized_pnl,
    )


def _audit(db: Session, user_id: int, key: str, outcome: str, now: datetime, reason: str | None = None, trade_id: int | None = None) -> None:
    db.add(PaperTradeEvent(
        user_id=user_id,
        paper_trade_id=trade_id,
        idempotency_key=key,
        outcome=outcome,
        reason=reason[:256] if reason else None,
        created_at=now,
    ))


@router.get("", response_model=PaperBookResponse)
def read_paper_book(
    trader: User = Depends(require_trader),
    db: Session = Depends(get_db),
) -> PaperBookResponse:
    now = datetime.now(timezone.utc)
    heartbeat = db.get(MT5Heartbeat, 1)
    fresh = paper_quote_is_fresh(heartbeat, now)
    refresh_open_paper_pnl(db, heartbeat, now)
    blocked_reason, _, _, _ = paper_entry_rejection_reason(db, now)
    pnl = (
        daily_virtual_pnl(db, heartbeat.broker_trading_day)
        if fresh and heartbeat is not None and heartbeat.broker_trading_day is not None
        else None
    )
    open_trades = db.scalars(select(PaperTrade).where(
        PaperTrade.user_id == trader.id,
        PaperTrade.status == "OPEN",
    ).order_by(PaperTrade.entry_at.desc())).all()
    history = db.scalars(select(PaperTrade).where(
        PaperTrade.user_id == trader.id,
        PaperTrade.status == "CLOSED",
    ).order_by(PaperTrade.exit_at.desc()).limit(50)).all()
    db.commit()  # Persists refreshed simulated P/L and any virtual loss breach.
    return PaperBookResponse(
        account_currency="USD",
        contract_size_oz_per_lot=PAPER_CONTRACT_OUNCES_PER_LOT,
        daily_virtual_pnl=pnl,
        can_open=blocked_reason is None,
        blocked_reason=blocked_reason,
        open_positions=[_serialize(trade, heartbeat, fresh) for trade in open_trades],
        history=[_serialize(trade, heartbeat, fresh) for trade in history],
    )


@router.post("", response_model=PaperTradeResponse, status_code=status.HTTP_201_CREATED)
def open_paper_trade(
    payload: PaperTradeCreateRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=36, max_length=36),
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PaperTradeResponse:
    try:
        key = str(UUID(idempotency_key))
    except ValueError:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key UUID is required") from None
    now = datetime.now(timezone.utc)
    existing = db.scalar(select(PaperTrade).where(PaperTrade.user_id == trader.id, PaperTrade.idempotency_key == key))
    if existing is not None:
        if existing.symbol != payload.symbol or existing.direction != payload.direction:
            raise HTTPException(status_code=409, detail="This request key was already used for a different paper trade")
        _audit(db, trader.id, key, "DUPLICATE", now, "Existing virtual trade returned; no second entry was created.", existing.id)
        heartbeat = db.get(MT5Heartbeat, 1)
        fresh = paper_quote_is_fresh(heartbeat, now)
        refresh_open_paper_pnl(db, heartbeat, now)
        db.commit()
        db.refresh(existing)
        return _serialize(existing, heartbeat, fresh)

    reason, _pnl, heartbeat, manager_settings = paper_entry_rejection_reason(db, now)
    if reason is not None:
        _audit(db, trader.id, key, "REJECTED", now, reason)
        db.commit()
        raise HTTPException(status_code=409, detail=reason)
    assert heartbeat is not None and manager_settings is not None
    assert heartbeat.xauusd_bid is not None and heartbeat.xauusd_ask is not None
    entry_price = heartbeat.xauusd_ask if payload.direction == "BUY" else heartbeat.xauusd_bid
    trade = PaperTrade(
        user_id=trader.id,
        idempotency_key=key,
        symbol="XAUUSD",
        direction=payload.direction,
        lot_size=manager_settings.fixed_lot_size,
        entry_price=entry_price,
        entry_at=now,
        entry_trading_day=heartbeat.broker_trading_day,
        status="OPEN",
        unrealized_pnl=calculate_paper_pnl(payload.direction, manager_settings.fixed_lot_size, entry_price, heartbeat.xauusd_bid, heartbeat.xauusd_ask),
    )
    db.add(trade)
    try:
        db.flush()
        _audit(db, trader.id, key, "OPENED", now, "PAPER virtual position opened from the fresh MT5 quote.", trade.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(PaperTrade).where(PaperTrade.user_id == trader.id, PaperTrade.idempotency_key == key))
        if existing is None or existing.symbol != payload.symbol or existing.direction != payload.direction:
            raise HTTPException(status_code=409, detail="This paper entry was already submitted") from None
        heartbeat = db.get(MT5Heartbeat, 1)
        return _serialize(existing, heartbeat, paper_quote_is_fresh(heartbeat, now))
    db.refresh(trade)
    return _serialize(trade, heartbeat, True)


@router.post("/{virtual_trade_id}/close", response_model=PaperTradeResponse)
def close_paper_trade(
    virtual_trade_id: int,
    trader: User = Depends(require_trader),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> PaperTradeResponse:
    now = datetime.now(timezone.utc)
    trade = db.get(PaperTrade, virtual_trade_id)
    if trade is None or trade.user_id != trader.id:
        raise HTTPException(status_code=404, detail="Paper position not found")
    heartbeat = db.get(MT5Heartbeat, 1)
    if trade.status == "CLOSED":
        return _serialize(trade, heartbeat, paper_quote_is_fresh(heartbeat, now))
    if not paper_quote_is_fresh(heartbeat, now):
        raise HTTPException(status_code=409, detail="A fresh Exness MT5 quote is required to close a paper position")
    assert heartbeat is not None and heartbeat.xauusd_bid is not None and heartbeat.xauusd_ask is not None
    if heartbeat.account_currency != "USD" or heartbeat.broker_trading_day is None:
        raise HTTPException(status_code=409, detail="Fresh USD account and trading-day data are required")
    exit_price = heartbeat.xauusd_bid if trade.direction == "BUY" else heartbeat.xauusd_ask
    realized = calculate_paper_pnl(trade.direction, trade.lot_size, trade.entry_price, heartbeat.xauusd_bid, heartbeat.xauusd_ask)
    trade.exit_price = exit_price
    trade.exit_at = now
    trade.exit_trading_day = heartbeat.broker_trading_day
    trade.realized_pnl = realized
    trade.unrealized_pnl = None
    trade.status = "CLOSED"
    _audit(db, trader.id, trade.idempotency_key, "CLOSED", now, "PAPER virtual position closed in the database only.", trade.id)
    db.commit()
    db.refresh(trade)
    return _serialize(trade, heartbeat, True)
