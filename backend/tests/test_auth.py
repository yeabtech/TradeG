from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import ManagerSettings, Role, TraderInvitation, User
from app.security import token_digest
from conftest import csrf_headers, login


def test_manager_can_log_in_and_user_response_has_no_password_hash(test_context):
    client, _ = test_context
    response = login(client, "manager@example.com", "Manager-passphrase-42")
    assert response.status_code == 200
    assert response.json()["role"] == "manager"
    assert "password_hash" not in response.json()
    assert client.cookies.get("tradeguardian_session")


def test_trader_can_log_in(test_context):
    client, _ = test_context
    response = login(client, "trader@example.com", "Trader-passphrase-42")
    assert response.status_code == 200
    assert response.json()["role"] == "trader"


def test_invalid_password_is_rejected(test_context):
    client, _ = test_context
    response = login(client, "manager@example.com", "wrong password")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_requires_origin_and_csrf_header(test_context):
    client, _ = test_context
    csrf = client.get("/auth/csrf").json()["csrf_token"]
    assert client.post("/auth/login", json={"email": "manager@example.com", "password": "Manager-passphrase-42"}).status_code == 403
    assert client.post("/auth/login", json={"email": "manager@example.com", "password": "Manager-passphrase-42"}, headers={"Origin": "https://untrusted.example", "X-CSRF-Token": csrf}).status_code == 403


def test_logout_revokes_session_and_session_cookie_is_http_only(test_context):
    client, _ = test_context
    response = login(client, "manager@example.com", "Manager-passphrase-42")
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    assert client.get("/auth/me").status_code == 200
    logged_out = client.post("/auth/logout", headers=csrf_headers(client))
    assert logged_out.status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_unauthenticated_requests_cannot_access_protected_endpoints(test_context):
    client, _ = test_context
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/invitations").status_code == 401


def test_trader_cannot_create_invitations(test_context):
    client, _ = test_context
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    response = client.post("/auth/invitations", json={}, headers=csrf_headers(client))
    assert response.status_code == 403


def test_trader_cannot_access_manager_only_endpoint(test_context):
    client, _ = test_context
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert client.get("/auth/invitations").status_code == 403


def test_manager_can_create_invitation(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    response = client.post("/auth/invitations", json={"expires_in_hours": 24}, headers=csrf_headers(client))
    assert response.status_code == 201
    assert len(response.json()["invitation_token"]) >= 32
    records = client.get("/auth/invitations")
    assert records.status_code == 200
    assert records.json()[0]["consumed"] is False


def test_valid_invitation_registers_trader(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    issued = client.post("/auth/invitations", json={}, headers=csrf_headers(client)).json()
    client.cookies.clear()
    response = client.post("/auth/register-trader", json={"invitation_token": issued["invitation_token"], "email": "new.trader@example.com", "password": "Long-enough-pass-123"}, headers=csrf_headers(client))
    assert response.status_code == 201
    assert response.json()["role"] == "trader"
    assert "password_hash" not in response.json()


def test_expired_invitation_is_rejected(test_context):
    client, session_factory = test_context
    db = session_factory()
    from app.models import User
    manager = db.query(User).filter_by(email="manager@example.com").one()
    raw_token = "expired-invitation-token-with-sufficient-length"
    db.add(TraderInvitation(token_hash=token_digest(raw_token), created_by_id=manager.id, created_at=datetime.now(timezone.utc) - timedelta(days=2), expires_at=datetime.now(timezone.utc) - timedelta(days=1)))
    db.commit()
    db.close()
    response = client.post("/auth/register-trader", json={"invitation_token": raw_token, "email": "expired@example.com", "password": "Long-enough-pass-123"}, headers=csrf_headers(client))
    assert response.status_code == 400


def test_used_invitation_cannot_be_reused(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    token = client.post("/auth/invitations", json={}, headers=csrf_headers(client)).json()["invitation_token"]
    client.cookies.clear()
    payload = {"invitation_token": token, "email": "first.trader@example.com", "password": "Long-enough-pass-123"}
    first = client.post("/auth/register-trader", json=payload, headers=csrf_headers(client))
    second = client.post("/auth/register-trader", json={**payload, "email": "second.trader@example.com"}, headers=csrf_headers(client))
    assert first.status_code == 201
    assert second.status_code == 400


def test_registration_cannot_choose_manager_role(test_context):
    client, session_factory = test_context
    raw_token = "invitation-for-role-check-012345678901"
    from app.models import User
    # Use the fixture session factory to add a valid Manager and invitation.
    session = session_factory()
    manager = session.query(User).filter_by(email="manager@example.com").one()
    session.add(TraderInvitation(token_hash=token_digest(raw_token), created_by_id=manager.id, created_at=datetime.now(timezone.utc), expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    session.commit()
    session.close()
    response = client.post("/auth/register-trader", json={"invitation_token": raw_token, "email": "role.test@example.com", "password": "Long-enough-pass-123", "role": "manager"}, headers=csrf_headers(client))
    assert response.status_code == 422


def test_database_allows_only_one_manager(test_context):
    _, session_factory = test_context
    db = session_factory()
    db.add(User(email="second.manager@example.com", password_hash="argon2id-test-hash", role=Role.MANAGER, created_at=datetime.now(timezone.utc)))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.close()


def test_health_endpoint_remains_available(test_context):
    client, _ = test_context
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "tradeguardian-api"}


def test_manager_settings_start_unconfigured_and_off(test_context):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    response = client.get("/manager/settings")
    assert response.status_code == 200
    assert response.json()["trading_enabled"] is False
    assert response.json()["is_configured"] is False
    assert response.json()["fixed_lot_size"] is None


def test_trader_cannot_read_or_change_manager_settings(test_context):
    client, _ = test_context
    assert login(client, "trader@example.com", "Trader-passphrase-42").status_code == 200
    assert client.get("/manager/settings").status_code == 403
    response = client.put(
        "/manager/settings",
        json={"fixed_lot_size": 0.01, "maximum_daily_loss": 100, "maximum_open_positions": 2, "trading_enabled": False},
        headers=csrf_headers(client),
    )
    assert response.status_code == 403


def test_unauthenticated_users_cannot_access_manager_settings(test_context):
    client, _ = test_context
    assert client.get("/manager/settings").status_code == 401
    response = client.put("/manager/settings", json={}, headers=csrf_headers(client))
    assert response.status_code == 401


def test_manager_settings_save_and_persist(test_context):
    client, session_factory = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    payload = {"fixed_lot_size": 0.05, "maximum_daily_loss": 250, "maximum_open_positions": 3, "trading_enabled": True}
    response = client.put("/manager/settings", json=payload, headers=csrf_headers(client))
    assert response.status_code == 200
    assert response.json()["is_configured"] is True
    assert response.json()["trading_enabled"] is True
    assert float(response.json()["fixed_lot_size"]) == 0.05
    assert float(response.json()["maximum_daily_loss"]) == 250

    db = session_factory()
    saved = db.get(ManagerSettings, 1)
    assert saved is not None
    assert str(saved.fixed_lot_size) == "0.05"
    assert saved.maximum_open_positions == 3
    assert saved.trading_enabled is True
    db.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"fixed_lot_size": 0, "maximum_daily_loss": 100, "maximum_open_positions": 2, "trading_enabled": False},
        {"fixed_lot_size": 0.001, "maximum_daily_loss": 100, "maximum_open_positions": 2, "trading_enabled": False},
        {"fixed_lot_size": 0.01, "maximum_daily_loss": 0, "maximum_open_positions": 2, "trading_enabled": False},
        {"fixed_lot_size": 0.01, "maximum_daily_loss": 100, "maximum_open_positions": 0, "trading_enabled": False},
        {"fixed_lot_size": 0.01, "maximum_daily_loss": 100, "maximum_open_positions": 101, "trading_enabled": True},
    ],
)
def test_invalid_manager_settings_are_rejected(test_context, payload):
    client, _ = test_context
    assert login(client, "manager@example.com", "Manager-passphrase-42").status_code == 200
    response = client.put("/manager/settings", json=payload, headers=csrf_headers(client))
    assert response.status_code == 422
