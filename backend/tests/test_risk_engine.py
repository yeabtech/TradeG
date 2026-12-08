from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from app.models import ManagerSettings, MT5Heartbeat, RiskBreachEvent
from app.risk_engine import apply_daily_loss_breach, calculate_daily_pnl


def test_daily_pnl_calculation_combines_realized_and_floating_values():
    assert calculate_daily_pnl(Decimal("12.34"), Decimal("-7.89")) == Decimal("4.45")


def test_daily_pnl_is_unavailable_when_either_component_is_missing():
    assert calculate_daily_pnl(Decimal("10.00"), None) is None
    assert calculate_daily_pnl(None, Decimal("-10.00")) is None


def test_daily_loss_resets_at_trading_day_boundary(test_context):
    _, session_factory = test_context
    db = session_factory()
    trading_day = datetime.now(timezone.utc).date()
    before_boundary = datetime.combine(trading_day, time(23, 59, 59), tzinfo=timezone.utc)
    after_boundary = before_boundary + timedelta(seconds=2)
    settings = ManagerSettings(
        id=1,
        fixed_lot_size=Decimal("0.10"),
        maximum_daily_loss=Decimal("100.00"),
        maximum_open_positions=2,
        trading_enabled=True,
        updated_at=before_boundary,
    )
    heartbeat = MT5Heartbeat(
        id=1,
        account_server="Exness-MT5Trial7",
        account_currency="USD",
        account_mode="DEMO",
        stop_loss_pips=100,
        balance=Decimal("10000.00"),
        equity=Decimal("9900.00"),
        is_demo=True,
        terminal_connected=True,
        xauusd_available=True,
        xauusd_bid=Decimal("2350.00000"),
        xauusd_ask=Decimal("2350.20000"),
        quote_at=before_boundary,
        daily_realized_pnl=Decimal("-100.00"),
        open_floating_pnl=Decimal("0.00"),
        daily_pnl=Decimal("-100.00"),
        open_positions_count=0,
        broker_trading_day=trading_day,
        risk_day_basis="BROKER_SERVER",
        valid_demo_connection=True,
        received_at=before_boundary,
    )
    db.add_all([settings, heartbeat])
    db.commit()

    assert apply_daily_loss_breach(db, before_boundary) is True
    db.commit()
    assert db.get(ManagerSettings, 1).trading_enabled is False
    event = db.query(RiskBreachEvent).one()
    assert event.trading_day == trading_day

    # The next broker day reports a fresh zero daily total. The prior day's loss
    # event remains auditable but does not carry into the new day.
    settings = db.get(ManagerSettings, 1)
    heartbeat = db.get(MT5Heartbeat, 1)
    assert settings is not None and heartbeat is not None
    settings.trading_enabled = True
    heartbeat.daily_realized_pnl = Decimal("0.00")
    heartbeat.open_floating_pnl = Decimal("0.00")
    heartbeat.daily_pnl = calculate_daily_pnl(heartbeat.daily_realized_pnl, heartbeat.open_floating_pnl)
    heartbeat.broker_trading_day = trading_day + timedelta(days=1)
    heartbeat.received_at = after_boundary
    assert apply_daily_loss_breach(db, after_boundary) is False
    db.commit()
    assert settings.trading_enabled is True
    assert db.query(RiskBreachEvent).count() == 1
    db.close()
