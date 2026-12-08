from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from app.models import MT5Heartbeat, PaperRiskBreachEvent, PaperTrade, Role, User
from app.paper_trading import calculate_paper_pnl
from conftest import csrf_headers, login


def heartbeat(**overrides):
    timestamp = int(datetime.now(timezone.utc).timestamp() * 1000)
    return {
        "account_server": "Exness-MT5Trial7",
        "account_currency": "USD",
        "account_mode": "DEMO",
        "stop_loss_pips": 100,
        "balance": "10000.00",
        "equity": "10000.00",
        "is_demo": True,
        "terminal_connected": True,
        "xauusd_available": True,
        "xauusd_bid": "2350.12500",
        "xauusd_ask": "2350.32500",
        "quote_time_ms": timestamp,
        "terminal_time_ms": timestamp,
        "daily_realized_pnl": "0.00",
        "open_floating_pnl": "0.00",
        "open_positions_count": 0,
        "broker_trading_day": datetime.now(timezone.utc).date().isoformat(),
        "risk_day_basis": "BROKER_SERVER",
        **overrides,
    }


def setup_trader(test_context, *, max_positions=3, daily_loss="100.00"):
    client, sessions = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    settings = client.put(
        "/manager/settings",
        json={
            "fixed_lot_size": "0.10",
            "maximum_daily_loss": daily_loss,
            "maximum_open_positions": max_positions,
            "trading_enabled": True,
        },
        headers=csrf_headers(client),
    )
    assert settings.status_code == 200
    assert client.post("/mt5/heartbeat", json=heartbeat()).status_code == 202
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    return client, sessions


def entry(client, direction, key=None):
    return client.post(
        "/trader/paper",
        json={"symbol": "XAUUSD", "direction": direction},
        headers={**csrf_headers(client), "Idempotency-Key": key or str(uuid4())},
    )


def test_paper_buy_enters_at_current_ask_and_manager_lot(test_context):
    client, sessions = setup_trader(test_context)
    response = entry(client, "BUY")
    assert response.status_code == 201
    data = response.json()
    assert data["paper_label"] == "PAPER"
    assert data["direction"] == "BUY"
    assert data["entry_price"] == "2350.32500"
    assert data["lot_size"] == "0.10"
    db = sessions()
    trade = db.query(PaperTrade).one()
    assert trade.status == "OPEN"
    assert trade.entry_price == Decimal("2350.32500")
    db.close()


def test_paper_sell_enters_at_current_bid(test_context):
    client, _ = setup_trader(test_context)
    response = entry(client, "SELL")
    assert response.status_code == 201
    assert response.json()["entry_price"] == "2350.12500"


def test_virtual_pnl_uses_contract_size_and_correct_exit_side():
    assert calculate_paper_pnl("BUY", Decimal("0.10"), Decimal("2350.325"), Decimal("2351.325"), Decimal("2351.525")) == Decimal("10.00")
    assert calculate_paper_pnl("SELL", Decimal("0.10"), Decimal("2350.125"), Decimal("2349.725"), Decimal("2349.925")) == Decimal("2.00")


def test_close_uses_executable_side_and_only_closes_virtual_row(test_context):
    client, sessions = setup_trader(test_context)
    opened = entry(client, "BUY")
    virtual_id = opened.json()["virtual_trade_id"]
    assert client.post("/mt5/heartbeat", json=heartbeat(xauusd_bid="2351.32500", xauusd_ask="2351.52500")).status_code == 202
    closed = client.post(f"/trader/paper/{virtual_id}/close", headers=csrf_headers(client))
    assert closed.status_code == 200
    data = closed.json()
    assert data["paper_label"] == "PAPER"
    assert data["status"] == "CLOSED"
    assert data["exit_price"] == "2351.32500"
    assert data["realized_pnl"] == "10.00"
    db = sessions()
    trade = db.get(PaperTrade, virtual_id)
    assert trade is not None and trade.status == "CLOSED"
    assert db.query(PaperTrade).count() == 1
    account_heartbeat = db.get(MT5Heartbeat, 1)
    assert account_heartbeat is not None
    assert account_heartbeat.open_positions_count == 0
    assert account_heartbeat.daily_pnl == Decimal("0.00")
    db.close()


def test_duplicate_paper_entry_returns_same_virtual_position(test_context):
    client, sessions = setup_trader(test_context)
    key = str(uuid4())
    first = entry(client, "BUY", key)
    retry = entry(client, "BUY", key)
    assert first.status_code == retry.status_code == 201
    assert first.json()["virtual_trade_id"] == retry.json()["virtual_trade_id"]
    db = sessions()
    assert db.query(PaperTrade).count() == 1
    db.close()


def test_maximum_open_paper_positions_blocks_next_entry(test_context):
    client, _ = setup_trader(test_context, max_positions=2)
    assert entry(client, "BUY").status_code == 201
    assert entry(client, "SELL").status_code == 201
    rejected = entry(client, "BUY")
    assert rejected.status_code == 409
    assert "Maximum open virtual positions" in rejected.json()["detail"]


def test_actual_and_virtual_positions_share_manager_position_cap(test_context):
    client, _ = setup_trader(test_context, max_positions=2)
    assert client.post("/mt5/heartbeat", json=heartbeat(open_positions_count=1)).status_code == 202
    assert entry(client, "BUY").status_code == 201
    rejected = entry(client, "SELL")
    assert rejected.status_code == 409
    assert "Maximum open virtual positions" in rejected.json()["detail"]


def test_daily_virtual_loss_breach_blocks_entry_and_is_separate_event(test_context):
    client, sessions = setup_trader(test_context, daily_loss="100.00")
    db = sessions()
    trader = db.query(User).filter_by(role=Role.TRADER).one()
    db.add(PaperTrade(
        user_id=trader.id,
        idempotency_key=str(uuid4()),
        symbol="XAUUSD",
        direction="BUY",
        lot_size=Decimal("0.10"),
        entry_price=Decimal("2350.00000"),
        entry_at=datetime.now(timezone.utc),
        entry_trading_day=datetime.now(timezone.utc).date(),
        status="CLOSED",
        exit_price=Decimal("2340.00000"),
        exit_at=datetime.now(timezone.utc),
        exit_trading_day=datetime.now(timezone.utc).date(),
        realized_pnl=Decimal("-100.00"),
    ))
    db.commit()
    db.close()
    rejected = entry(client, "SELL")
    assert rejected.status_code == 409
    assert "Daily virtual loss limit reached" in rejected.json()["detail"]
    db = sessions()
    assert db.query(PaperRiskBreachEvent).one().event_type == "PAPER_DAILY_LOSS_LIMIT"
    db.close()


def test_unauthenticated_and_manager_cannot_access_paper_positions(test_context):
    client, _ = test_context
    assert client.get("/trader/paper").status_code == 401
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.get("/trader/paper").status_code == 403


def test_trader_cannot_submit_lot_size_or_other_symbol(test_context):
    client, _ = setup_trader(test_context)
    headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    lot = client.post("/trader/paper", json={"symbol": "XAUUSD", "direction": "BUY", "lot_size": 1}, headers=headers)
    symbol = client.post("/trader/paper", json={"symbol": "EURUSD", "direction": "BUY"}, headers={**headers, "Idempotency-Key": str(uuid4())})
    assert lot.status_code == 422
    assert symbol.status_code == 422


def test_trading_off_and_stale_quote_block_paper_entries(test_context):
    client, _ = setup_trader(test_context)
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    off = client.put(
        "/manager/settings",
        json={
            "fixed_lot_size": "0.10",
            "maximum_daily_loss": "100.00",
            "maximum_open_positions": 3,
            "trading_enabled": False,
        },
        headers=csrf_headers(client),
    )
    assert off.status_code == 200
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert entry(client, "BUY").status_code == 409

    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.put(
        "/manager/settings",
        json={
            "fixed_lot_size": "0.10",
            "maximum_daily_loss": "100.00",
            "maximum_open_positions": 3,
            "trading_enabled": True,
        },
        headers=csrf_headers(client),
    ).status_code == 200
    assert client.post("/mt5/heartbeat", json=heartbeat()).status_code == 202
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    terminal_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    assert client.post("/mt5/heartbeat", json=heartbeat(quote_time_ms=terminal_ms - 16000, terminal_time_ms=terminal_ms)).status_code == 202
    stale = client.post("/trader/paper", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert stale.status_code == 409
