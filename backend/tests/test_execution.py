from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.models import ExecutionControl, ExecutionEvent, ExecutionRecord, ManagerSettings
from conftest import csrf_headers, login


def demo_heartbeat(**overrides):
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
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
        "quote_time_ms": now_ms,
        "terminal_time_ms": now_ms,
        "daily_realized_pnl": "0.00",
        "open_floating_pnl": "0.00",
        "open_positions_count": 0,
        "broker_trading_day": datetime.now(timezone.utc).date().isoformat(),
        "risk_day_basis": "BROKER_SERVER",
        **overrides,
    }


def live_execution_trader(test_context, maximum_open_positions=3):
    client, sessions = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    assert client.put(
        "/manager/settings",
        json={
            "fixed_lot_size": "0.07",
            "maximum_daily_loss": "100.00",
            "maximum_open_positions": maximum_open_positions,
            "trading_enabled": True,
        },
        headers=csrf_headers(client),
    ).status_code == 200
    assert client.post("/mt5/heartbeat", json=demo_heartbeat()).status_code == 202
    assert client.put(
        "/manager/execution-control",
        json={"emergency_stop": False},
        headers=csrf_headers(client),
    ).status_code == 200
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    return client, sessions


def submit(client, direction="BUY", key=None):
    return client.post(
        "/trader/intents",
        json={"symbol": "XAUUSD", "direction": direction},
        headers={**csrf_headers(client), "Idempotency-Key": key or str(uuid4())},
    )


def test_bridge_claims_job_and_reports_actual_fill(test_context):
    client, sessions = live_execution_trader(test_context)
    queued = submit(client)
    assert queued.status_code == 202
    execution_id = queued.json()["execution_id"]

    claim = client.post("/mt5/execution-jobs/next", json={})
    assert claim.status_code == 200
    assert claim.json()["job"] == {
        "execution_id": execution_id,
        "symbol": "XAUUSD",
        "direction": "BUY",
        "lot_size": "0.07",
        "state": "EXECUTING",
        "comment_tag": f"TG{execution_id}",
    }
    authorized = client.post(f"/mt5/execution-jobs/{execution_id}/authorize", json={})
    assert authorized.json() == {"approved": True, "reason": None}
    result = client.post(
        f"/mt5/execution-jobs/{execution_id}/result",
        json={
            "state": "EXECUTED",
            "order_ticket": 12345,
            "deal_ticket": 12346,
            "executed_volume": "0.07",
            "execution_price": "2350.35000",
            "broker_retcode": 10009,
        },
    )
    assert result.status_code == 200
    assert result.json()["state"] == "EXECUTED"
    assert result.json()["execution_price"] == "2350.35000"
    assert result.json()["mt5_order_ticket"] == 12345
    assert client.get(f"/trader/executions/{execution_id}").json()["executed_volume"] == "0.07"

    db = sessions()
    record = db.query(ExecutionRecord).one()
    assert str(record.lot_size) == queued.json()["lot_size"]
    assert [event.state for event in db.query(ExecutionEvent).order_by(ExecutionEvent.id)] == [
        "QUEUED", "EXECUTING", "EXECUTED"
    ]
    db.close()


def test_manager_role_and_trader_authentication_are_required_for_execution_history(test_context):
    client, _ = test_context
    assert client.get("/manager/executions").status_code == 401
    assert client.get("/trader/executions/1").status_code == 401
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert client.get("/manager/executions").status_code == 403
    assert client.get("/manager/execution-control").status_code == 403
    assert client.get("/trader/executions/1").status_code == 404


def test_queued_execution_reserves_a_position_slot(test_context):
    client, sessions = live_execution_trader(test_context, maximum_open_positions=1)
    assert submit(client, "BUY").status_code == 202
    blocked = submit(client, "SELL")
    assert blocked.status_code == 409
    assert "Maximum open positions" in blocked.json()["detail"]
    db = sessions()
    assert db.query(ExecutionRecord).count() == 1
    db.close()


def test_exness_real_heartbeat_is_accepted_and_unknown_mode_rejected(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    live = client.post("/mt5/heartbeat", json=demo_heartbeat(is_demo=False, account_mode="REAL"))
    assert live.status_code == 202
    unknown = client.post("/mt5/heartbeat", json=demo_heartbeat(account_mode="UNKNOWN"))
    assert unknown.status_code == 400
    status = client.get("/manager/mt5-status").json()
    assert status["demo_account_confirmed"] is False
    assert status["account_mode"] == "UNKNOWN"


def test_execution_bridge_rejects_non_loopback_request(test_context):
    _, _ = test_context
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, client=("203.0.113.8", 43000)) as remote:
        assert remote.post("/mt5/execution-jobs/next", json={}).status_code == 403


def test_manager_sees_local_execution_bridge_poll_status(test_context):
    client, _ = live_execution_trader(test_context)
    assert client.post("/mt5/execution-jobs/next", json={}).json()["job"] is None
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    status = client.get("/manager/mt5-status").json()
    assert status["execution_bridge_status"] == "ONLINE"
    assert status["last_execution_poll_at"] is not None


def test_final_risk_check_rejects_job_after_trading_permission_is_turned_off(test_context):
    client, sessions = live_execution_trader(test_context)
    execution_id = submit(client).json()["execution_id"]
    assert client.post("/mt5/execution-jobs/next", json={}).json()["job"]["state"] == "EXECUTING"
    db = sessions()
    settings = db.get(ManagerSettings, 1)
    assert settings is not None
    settings.trading_enabled = False
    db.commit()
    db.close()

    response = client.post(f"/mt5/execution-jobs/{execution_id}/authorize", json={})
    assert response.status_code == 200
    assert response.json()["approved"] is False
    assert "permission is OFF" in response.json()["reason"]
    assert client.get(f"/trader/executions/{execution_id}").json()["state"] == "REJECTED"


def test_broker_rejection_is_persisted_without_claiming_success(test_context):
    client, _ = live_execution_trader(test_context)
    execution_id = submit(client).json()["execution_id"]
    first_claim = client.post("/mt5/execution-jobs/next", json={}).json()["job"]
    assert first_claim is not None and first_claim["state"] == "EXECUTING"
    result = client.post(
        f"/mt5/execution-jobs/{execution_id}/result",
        json={"state": "REJECTED", "broker_retcode": 10006, "rejection_reason": "Market closed"},
    )
    assert result.json()["state"] == "REJECTED"
    assert result.json()["execution_price"] is None
    assert result.json()["rejection_reason"] == "Market closed"


def test_partial_fill_is_persisted_as_partial_and_reserves_the_position(test_context):
    client, _ = live_execution_trader(test_context, maximum_open_positions=2)
    execution_id = submit(client).json()["execution_id"]
    client.post("/mt5/execution-jobs/next", json={})
    result = client.post(
        f"/mt5/execution-jobs/{execution_id}/result",
        json={
            "state": "PARTIALLY_EXECUTED",
            "order_ticket": 22222,
            "deal_ticket": 22223,
            "executed_volume": "0.03",
            "execution_price": "2350.40000",
            "broker_retcode": 10010,
        },
    )
    assert result.json()["state"] == "PARTIALLY_EXECUTED"
    assert result.json()["executed_volume"] == "0.03"
    assert submit(client, "SELL").status_code == 202


def test_timed_out_execution_becomes_unknown_and_is_reconciled_without_retry(test_context):
    client, sessions = live_execution_trader(test_context)
    execution_id = submit(client).json()["execution_id"]
    first_claim = client.post("/mt5/execution-jobs/next", json={}).json()["job"]
    assert first_claim is not None and first_claim["state"] == "EXECUTING"
    db = sessions()
    record = db.get(ExecutionRecord, execution_id)
    assert record is not None
    record.claimed_at = datetime.now(timezone.utc) - timedelta(seconds=21)
    control = db.get(ExecutionControl, 1)
    assert control is not None and control.emergency_stop is False
    db.commit()
    db.close()

    reconcile_response = client.post("/mt5/execution-jobs/next", json={})
    reconcile = reconcile_response.json()["job"]
    assert client.get(f"/trader/executions/{execution_id}").json()["state"] == "UNKNOWN"
    assert reconcile["state"] == "UNKNOWN"
    assert reconcile["execution_id"] == execution_id
    assert client.post("/mt5/execution-jobs/next", json={}).json()["job"]["state"] == "UNKNOWN"
    assert submit(client, "SELL").status_code == 409
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    cannot_resume = client.put(
        "/manager/execution-control",
        json={"emergency_stop": False},
        headers=csrf_headers(client),
    )
    assert cannot_resume.status_code == 409
    assert "Unknown executions" in cannot_resume.json()["detail"]
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200

    result = client.post(
        f"/mt5/execution-jobs/{execution_id}/result",
        json={
            "state": "EXECUTED",
            "order_ticket": 54321,
            "deal_ticket": 54322,
            "executed_volume": "0.07",
            "execution_price": "2351.00000",
            "broker_retcode": 0,
        },
    )
    assert result.json()["state"] == "EXECUTED"
    assert client.post("/mt5/execution-jobs/next", json={}).json()["job"] is None


def test_emergency_stop_blocks_jobs_and_cancels_unclaimed_queue(test_context):
    client, sessions = live_execution_trader(test_context)
    execution_id = submit(client).json()["execution_id"]
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    stopped = client.put(
        "/manager/execution-control",
        json={"emergency_stop": True},
        headers=csrf_headers(client),
    )
    assert stopped.status_code == 200 and stopped.json()["emergency_stop"] is True
    assert client.post("/mt5/execution-jobs/next", json={}).json()["job"] is None
    db = sessions()
    record = db.get(ExecutionRecord, execution_id)
    assert record is not None and record.state == "REJECTED"
    db.close()
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert submit(client).status_code == 409
