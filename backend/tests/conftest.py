from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Role, User
from app.security import password_hasher


@pytest.fixture()
def test_context():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db = TestingSession()
    manager = User(email="manager@example.com", password_hash=password_hasher.hash("Manager-passphrase-42"), role=Role.MANAGER, created_at=datetime.now(timezone.utc))
    trader = User(email="trader@example.com", password_hash=password_hasher.hash("Trader-passphrase-42"), role=Role.TRADER, created_at=datetime.now(timezone.utc))
    db.add_all([manager, trader])
    db.commit()
    db.close()
    with TestClient(app, client=("127.0.0.1", 54321)) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def csrf_headers(client):
    response = client.get("/auth/csrf")
    return {"Origin": "http://localhost:3000", "X-CSRF-Token": response.json()["csrf_token"]}


def login(client, email, password):
    return client.post("/auth/login", json={"email": email, "password": password}, headers=csrf_headers(client))
