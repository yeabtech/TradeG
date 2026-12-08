from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.models import MT5Heartbeat
from conftest import csrf_headers, login


def valid_heartbeat(**overrides):
    return {
        "account_server": "Exness-MT5Trial7",
        "account_currency": "USD",
        "account_mode": "DEMO",
        "stop_loss_pips": 100,
        "balance": "10000.00",
        "equity": "9950.50",
        "is_demo": True,
        "terminal_connected": True,
        "xauusd_available": True,
        "daily_realized_pnl": "0.00",
        "open_floating_pnl": "0.00",
        "open_positions_count": 0,
        "broker_trading_day": datetime.now(timezone.utc).date().isoformat(),
        "risk_day_basis": "BROKER_SERVER",
        **overrides,
    }


def test_valid_demo_heartbeat_is_available_to_manager(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    heartbeat = client.post("/mt5/heartbeat", json=valid_heartbeat())
    assert heartbeat.status_code == 202

    status = client.get("/manager/mt5-status")
    assert status.status_code == 200
    data = status.json()
    assert data["connected"] is True
    assert data["local_development_test"] is True
    assert data["account_server"] == "Exness-MT5Trial7"
    assert data["account_currency"] == "USD"
    assert data["demo_account_confirmed"] is True
    assert data["terminal_connected"] is True
    assert data["balance"] == "10000.00"
    assert data["equity"] == "9950.50"
    assert data["xauusd_available"] is True
    assert data["daily_pnl"] == "0.00"
    assert data["open_positions_count"] == 0
    assert data["risk_data_available"] is True
    assert data["risk_day_basis"] == "BROKER_SERVER"
    assert data["last_heartbeat_at"] is not None


def test_exness_real_heartbeat_is_accepted(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    response = client.post("/mt5/heartbeat", json=valid_heartbeat(is_demo=False, account_mode="REAL"))
    assert response.status_code == 202
    status = client.get("/manager/mt5-status").json()
    assert status["connected"] is True
    assert status["exness_account_confirmed"] is True
    assert status["account_mode"] == "REAL"
    assert status["demo_account_confirmed"] is False


def test_wrong_server_heartbeat_is_rejected(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    response = client.post("/mt5/heartbeat", json=valid_heartbeat(account_server="Other-Demo"))
    assert response.status_code == 400
    status = client.get("/manager/mt5-status").json()
    assert status["connected"] is False
    assert status["demo_account_confirmed"] is False


def test_missing_heartbeat_is_disconnected_and_values_are_unavailable(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    status = client.get("/manager/mt5-status").json()
    assert status["connected"] is False
    assert status["balance"] is None
    assert status["equity"] is None
    assert status["last_heartbeat_at"] is None


def test_stale_heartbeat_is_disconnected_after_timeout(test_context):
    client, session_factory = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.post("/mt5/heartbeat", json=valid_heartbeat()).status_code == 202
    db = session_factory()
    heartbeat = db.get(MT5Heartbeat, 1)
    assert heartbeat is not None
    heartbeat.received_at = datetime.now(timezone.utc) - timedelta(seconds=31)
    db.commit()
    db.close()

    status = client.get("/manager/mt5-status").json()
    assert status["connected"] is False
    assert status["account_server"] is None
    assert status["balance"] is None
    assert status["equity"] is None
    assert status["last_heartbeat_at"] is not None


def test_trader_cannot_access_mt5_account_information(test_context):
    client, _ = test_context
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert client.get("/manager/mt5-status").status_code == 403


def test_unauthenticated_cannot_access_mt5_account_information(test_context):
    client, _ = test_context
    assert client.get("/manager/mt5-status").status_code == 401


def test_non_loopback_heartbeat_is_rejected(test_context):
    _, _session_factory = test_context
    with TestClient(app, client=("203.0.113.10", 23456)) as remote_client:
        response = remote_client.post("/mt5/heartbeat", json=valid_heartbeat())
    assert response.status_code == 403


def test_browser_origin_cannot_post_heartbeat(test_context):
    client, _ = test_context
    response = client.post("/mt5/heartbeat", json=valid_heartbeat(), headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 403


def test_invalid_heartbeat_values_are_rejected(test_context):
    client, _ = test_context
    bad_currency = client.post("/mt5/heartbeat", json=valid_heartbeat(account_currency="US"))
    negative_balance = client.post("/mt5/heartbeat", json=valid_heartbeat(balance="-0.01"))
    string_demo_flag = client.post("/mt5/heartbeat", json=valid_heartbeat(is_demo="true"))
    password_field = client.post("/mt5/heartbeat", json=valid_heartbeat(account_password="do-not-accept"))
    unknown_mode = client.post("/mt5/heartbeat", json=valid_heartbeat(account_mode="UNKNOWN"))
    assert bad_currency.status_code == 422
    assert negative_balance.status_code == 422
    assert string_demo_flag.status_code == 422
    assert password_field.status_code == 422
    assert unknown_mode.status_code == 400
