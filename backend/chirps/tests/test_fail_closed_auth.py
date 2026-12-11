import pytest
from fastapi.testclient import TestClient

import api

client = TestClient(api.app)

PROTECTED = "/v1/weather/forecast"
BODY = {"latitude": 15.3, "longitude": 49.1, "forecast_days": 3}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)


def test_protected_endpoint_is_closed_without_token_or_dev_flag():
    response = client.post(PROTECTED, json=BODY)
    assert response.status_code == 503


def test_explicit_dev_flag_allows_local_request_to_pass_auth(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = client.post(PROTECTED, json=BODY)
    assert response.status_code != 503


def test_production_never_allows_unauthenticated_dev_flag(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", "1")
    response = client.post(PROTECTED, json=BODY)
    assert response.status_code == 503


def test_configured_token_rejects_missing_or_wrong_bearer(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_API_TOKEN", "t" * 40)
    assert client.post(PROTECTED, json=BODY).status_code == 401
    wrong = client.post(
        PROTECTED, json=BODY, headers={"Authorization": "Bearer nope"}
    )
    assert wrong.status_code == 401
