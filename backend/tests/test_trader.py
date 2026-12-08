from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from app.models import IntentAudit, MT5Heartbeat, ManagerSettings, RiskBreachEvent, TradeIntent
from conftest import csrf_headers, login


def quote_heartbeat(**overrides):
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
        "quote_time_ms": int(datetime.now(timezone.utc).timestamp() * 1000),
        "terminal_time_ms": int(datetime.now(timezone.utc).timestamp() * 1000),
        "daily_realized_pnl": "0.00",
        "open_floating_pnl": "0.00",
        "open_positions_count": 0,
        "broker_trading_day": datetime.now(timezone.utc).date().isoformat(),
        "risk_day_basis": "BROKER_SERVER",
        **overrides,
    }


def enable_trading(client, lot_size="0.07", enabled=True):
    response = client.put(
        "/manager/settings",
        json={
            "fixed_lot_size": lot_size,
            "maximum_daily_loss": "100.00",
            "maximum_open_positions": 3,
            "trading_enabled": enabled,
        },
        headers=csrf_headers(client),
    )
    assert response.status_code == 200


def setup_live_trader(test_context, enabled=True):
    client, sessions = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    enable_trading(client, enabled=enabled)
    assert client.post("/mt5/heartbeat", json=quote_heartbeat()).status_code == 202
    assert client.put(
        "/manager/execution-control",
        json={"emergency_stop": False},
        headers=csrf_headers(client),
    ).status_code == 200
    client.post("/auth/logout", headers=csrf_headers(client))
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    return client, sessions


def test_trader_can_access_live_quote_and_refresh_direction(test_context):
    client, _ = setup_live_trader(test_context)
    status = client.get("/trader/market-status")
    assert status.status_code == 200
    data = status.json()
    assert data["bid"] == "2350.12500"
    assert data["ask"] == "2350.32500"
    assert data["reference_price"] == "2350.22500"
    assert data["quote_status"] == "LIVE"
    assert data["can_submit_intent"] is True
    assert data["risk_data_available"] is True

    changed = quote_heartbeat(xauusd_bid="2350.22500", xauusd_ask="2350.42500")
    assert client.post("/mt5/heartbeat", json=changed).status_code == 202
    assert client.get("/trader/market-status").json()["direction"] == "UP"
    changed_again = quote_heartbeat(xauusd_bid="2350.02500", xauusd_ask="2350.22500")
    assert client.post("/mt5/heartbeat", json=changed_again).status_code == 202
    assert client.get("/trader/market-status").json()["direction"] == "DOWN"


def test_server_clock_offset_does_not_reject_valid_mt5_quote(test_context):
    client, _ = setup_live_trader(test_context)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    server_offset_ms = 3 * 60 * 60 * 1000
    heartbeat = quote_heartbeat(
        quote_time_ms=now_ms + server_offset_ms,
        terminal_time_ms=now_ms + server_offset_ms + 2000,
    )
    response = client.post("/mt5/heartbeat", json=heartbeat)
    assert response.status_code == 202
    status = client.get("/trader/market-status").json()
    assert status["quote_status"] == "LIVE"
    assert status["bid"] == "2350.12500"


def test_unauthenticated_and_manager_cannot_access_trader_market(test_context):
    client, _ = test_context
    assert client.get("/trader/market-status").status_code == 401
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.get("/trader/market-status").status_code == 403


def test_only_trader_can_submit_intents(test_context):
    client, _ = test_context
    intent = {"symbol": "XAUUSD", "direction": "BUY"}
    headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    assert client.post("/trader/intents", json=intent, headers=headers).status_code == 401
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    manager_headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    assert client.post("/trader/intents", json=intent, headers=manager_headers).status_code == 403


def test_cors_allows_secure_intent_headers_and_manager_settings_put(test_context):
    client, _ = test_context
    response = client.options(
        "/trader/intents",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token,idempotency-key",
        },
    )
    assert response.status_code == 200
    assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()
    assert "PUT" in response.headers["access-control-allow-methods"]


def test_stale_quote_is_hidden_and_blocks_intents(test_context):
    client, sessions = setup_live_trader(test_context)
    db = sessions()
    heartbeat = db.get(MT5Heartbeat, 1)
    assert heartbeat is not None
    heartbeat.quote_at = datetime.now(timezone.utc) - timedelta(seconds=16)
    db.commit()
    db.close()
    status = client.get("/trader/market-status").json()
    assert status["quote_status"] == "STALE"
    assert status["bid"] is None and status["ask"] is None
    response = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert response.status_code == 409
    assert "quote is stale" in response.json()["detail"]


def test_disconnected_mt5_blocks_intents(test_context):
    client, sessions = setup_live_trader(test_context)
    db = sessions()
    heartbeat = db.get(MT5Heartbeat, 1)
    assert heartbeat is not None
    heartbeat.received_at = datetime.now(timezone.utc) - timedelta(seconds=31)
    db.commit()
    db.close()
    status = client.get("/trader/market-status").json()
    assert status["connection_status"] == "DISCONNECTED"
    assert status["bid"] is None
    response = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "SELL"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert response.status_code == 409
    assert "disconnected" in response.json()["detail"]


def test_buy_intent_creates_durable_demo_execution_job_using_manager_lot(test_context):
    client, sessions = setup_live_trader(test_context)
    headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    response = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers=headers)
    assert response.status_code == 202
    execution = response.json()
    assert execution["direction"] == "BUY"
    assert execution["lot_size"] == "0.07"
    assert execution["state"] == "QUEUED"
    db = sessions()
    assert db.query(TradeIntent).count() == 1
    assert db.query(IntentAudit).filter_by(outcome="ACCEPTED").count() == 1
    assert db.query(TradeIntent).one().lot_size == Decimal("0.07")
    db.close()


def test_sell_intent_and_idempotency_retry_only_record_once(test_context):
    client, sessions = setup_live_trader(test_context)
    headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    payload = {"symbol": "XAUUSD", "direction": "SELL"}
    first = client.post("/trader/intents", json=payload, headers=headers)
    retry = client.post("/trader/intents", json=payload, headers=headers)
    assert first.status_code == retry.status_code == 202
    assert first.json()["execution_id"] == retry.json()["execution_id"]
    assert first.json()["direction"] == "SELL"
    db = sessions()
    assert db.query(TradeIntent).count() == 1
    assert db.query(IntentAudit).filter_by(outcome="ACCEPTED").count() == 1
    assert db.query(IntentAudit).filter_by(outcome="DUPLICATE").count() == 1
    db.close()


def test_trading_off_blocks_intent(test_context):
    client, _ = setup_live_trader(test_context, enabled=False)
    response = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert response.status_code == 409
    assert "permission is OFF" in response.json()["detail"]


def test_incomplete_settings_block_intent(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.post("/mt5/heartbeat", json=quote_heartbeat()).status_code == 202
    client.post("/auth/logout", headers=csrf_headers(client))
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    response = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert response.status_code == 409
    assert "settings are incomplete" in response.json()["detail"]


def test_intent_rejects_other_symbols_and_submitted_lot_size(test_context):
    client, sessions = setup_live_trader(test_context)
    headers = {**csrf_headers(client), "Idempotency-Key": str(uuid4())}
    assert client.post("/trader/intents", json={"symbol": "EURUSD", "direction": "BUY"}, headers=headers).status_code == 422
    mismatch = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY", "lot_size": "0.09"}, headers={**headers, "Idempotency-Key": str(uuid4())})
    assert mismatch.status_code == 409
    assert "lot size" in mismatch.json()["detail"]
    db = sessions()
    assert db.query(TradeIntent).count() == 0
    assert db.query(IntentAudit).filter_by(outcome="REJECTED").count() == 2
    db.close()


def test_maximum_open_positions_reached_blocks_intent(test_context):
    client, _ = setup_live_trader(test_context)
    response = client.post("/mt5/heartbeat", json=quote_heartbeat(open_positions_count=3))
    assert response.status_code == 202
    result = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert result.status_code == 409
    assert "Maximum open positions" in result.json()["detail"]


def test_overnight_floating_loss_at_limit_disables_permission_and_records_plan(test_context):
    client, sessions = setup_live_trader(test_context)
    assert client.post("/mt5/heartbeat", json=quote_heartbeat(open_floating_pnl="-100.00")).status_code == 202
    db = sessions()
    settings = db.get(ManagerSettings, 1)
    assert settings is not None and settings.trading_enabled is False
    heartbeat = db.get(MT5Heartbeat, 1)
    assert heartbeat is not None and heartbeat.daily_pnl == Decimal("-100.00")
    breach = db.query(RiskBreachEvent).one()
    assert breach.event_type == "DAILY_LOSS_LIMIT"
    assert breach.observed_daily_pnl == Decimal("-100.00")
    assert breach.current_action == "TRADING_PERMISSION_DISABLED"
    assert breach.future_action_plan == ["close_open_positions", "cancel_pending_orders"]
    db.close()
    result = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "SELL"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert result.status_code == 409
    assert "Maximum daily loss" in result.json()["detail"]


def test_missing_risk_telemetry_blocks_intents(test_context):
    client, _ = setup_live_trader(test_context)
    response = client.post("/mt5/heartbeat", json=quote_heartbeat(daily_realized_pnl=None, open_floating_pnl=None, open_positions_count=None))
    assert response.status_code == 202
    result = client.post("/trader/intents", json={"symbol": "XAUUSD", "direction": "BUY"}, headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())})
    assert result.status_code == 409
    assert "risk data is unavailable" in result.json()["detail"]


def test_stale_trading_day_telemetry_is_unavailable_and_blocks_intents(test_context):
    client, _ = setup_live_trader(test_context)
    old_day = (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
    response = client.post("/mt5/heartbeat", json=quote_heartbeat(broker_trading_day=old_day))
    assert response.status_code == 202
    status = client.get("/trader/market-status").json()
    assert status["risk_data_available"] is False
    assert status["can_submit_intent"] is False
    result = client.post(
        "/trader/intents",
        json={"symbol": "XAUUSD", "direction": "BUY"},
        headers={**csrf_headers(client), "Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 409
    assert "risk data is unavailable" in result.json()["detail"]
