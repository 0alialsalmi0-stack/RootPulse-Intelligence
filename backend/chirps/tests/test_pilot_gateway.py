from fastapi.testclient import TestClient

import api
from api import app
from pilot_auth import hash_password


def configure_pilot(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ROOTPULSE_API_TOKEN", "")
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "")
    monkeypatch.setenv("ROOTPULSE_PILOT_AUTH_ENABLED", "true")
    monkeypatch.setenv("ROOTPULSE_PILOT_USERNAME", "pilot-owner")
    monkeypatch.setenv(
        "ROOTPULSE_PILOT_PASSWORD_HASH",
        hash_password("A-long-private-pilot-password"),
    )
    monkeypatch.setenv("ROOTPULSE_PILOT_JWT_SECRET", "p" * 48)
    api._LOGIN_ATTEMPTS.clear()


def test_pilot_login_issues_short_lived_token_and_gateway_accepts_it(monkeypatch):
    configure_pilot(monkeypatch)
    client = TestClient(app)
    login = client.post(
        "/api/rootpulse/v1/auth/token",
        json={
            "username": "pilot-owner",
            "password": "A-long-private-pilot-password",
        },
    )
    assert login.status_code == 200
    body = login.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 1800
    assert body["scope"] == "rootpulse:pilot"
    token = body["access_token"]

    gateway = client.get(
        "/api/rootpulse/v1/data-sources",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert gateway.status_code == 200
    assert "sources" in gateway.json()

    canonical = client.get(
        "/v1/data-sources",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert canonical.status_code == 200


def test_pilot_gateway_rejects_missing_and_invalid_tokens(monkeypatch):
    configure_pilot(monkeypatch)
    client = TestClient(app)
    assert client.get("/api/rootpulse/v1/data-sources").status_code == 401
    assert client.get(
        "/api/rootpulse/v1/data-sources",
        headers={"Authorization": "Bearer invalid.token.value"},
    ).status_code == 401


def test_pilot_login_rejects_wrong_password(monkeypatch):
    configure_pilot(monkeypatch)
    client = TestClient(app)
    response = client.post(
        "/api/rootpulse/v1/auth/token",
        json={"username": "pilot-owner", "password": "A-different-password"},
    )
    assert response.status_code == 401


def test_pilot_login_is_rate_limited_after_five_failures(monkeypatch):
    configure_pilot(monkeypatch)
    client = TestClient(app)
    payload = {"username": "pilot-owner", "password": "A-different-password"}
    for _ in range(5):
        assert client.post("/api/rootpulse/v1/auth/token", json=payload).status_code == 401
    limited = client.post("/api/rootpulse/v1/auth/token", json=payload)
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "900"


def test_pilot_login_fails_closed_when_not_configured(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ROOTPULSE_API_TOKEN", "")
    monkeypatch.setenv("ROOTPULSE_PILOT_AUTH_ENABLED", "false")
    monkeypatch.delenv("ROOTPULSE_PILOT_USERNAME", raising=False)
    monkeypatch.delenv("ROOTPULSE_PILOT_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("ROOTPULSE_PILOT_JWT_SECRET", raising=False)
    client = TestClient(app)
    response = client.post(
        "/api/rootpulse/v1/auth/token",
        json={"username": "pilot-owner", "password": "A-long-private-pilot-password"},
    )
    assert response.status_code == 503
