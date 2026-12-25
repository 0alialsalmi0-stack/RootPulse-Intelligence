import re
from pathlib import Path

import pytest

from open_meteo_access import OpenMeteoAccessError, resolve_open_meteo_access


def test_noncommercial_mode_uses_public_archive_without_api_key(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")
    monkeypatch.delenv("ROOTPULSE_OPEN_METEO_API_KEY", raising=False)

    access = resolve_open_meteo_access("historical")

    assert access["url"] == "https://archive-api.open-meteo.com/v1/archive"
    assert access["params"] == {}
    assert access["usage_mode"] == "NON_COMMERCIAL_FREE_API"


def test_commercial_historical_mode_requires_professional_plan_and_key(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "COMMERCIAL")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_KEY", "test-key")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_PLAN", "PROFESSIONAL")

    access = resolve_open_meteo_access("historical")

    assert access["url"] == "https://customer-archive-api.open-meteo.com/v1/archive"
    assert access["params"] == {"apikey": "test-key"}
    assert access["usage_mode"] == "COMMERCIAL_PROFESSIONAL_CUSTOMER_API"
    assert access["data_license"] == "CC BY 4.0"


def test_commercial_historical_forecast_uses_customer_archive_host(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "COMMERCIAL")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_KEY", "test-key")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_PLAN", "PROFESSIONAL")

    access = resolve_open_meteo_access("historical_forecast")

    assert access["url"] == (
        "https://customer-historical-forecast-api.open-meteo.com/v1/forecast"
    )
    assert access["params"] == {"apikey": "test-key"}


def test_commercial_historical_mode_rejects_standard_plan(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "COMMERCIAL")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_KEY", "test-key")
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_PLAN", "STANDARD")

    with pytest.raises(OpenMeteoAccessError, match="PROFESSIONAL"):
        resolve_open_meteo_access("historical")


def test_commercial_mode_requires_customer_api_key(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "COMMERCIAL")
    monkeypatch.delenv("ROOTPULSE_OPEN_METEO_API_KEY", raising=False)
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_API_PLAN", "PROFESSIONAL")

    with pytest.raises(OpenMeteoAccessError, match="API_KEY"):
        resolve_open_meteo_access("historical")


def test_missing_access_mode_fails_closed(monkeypatch):
    monkeypatch.delenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", raising=False)

    with pytest.raises(OpenMeteoAccessError, match="ACCESS_MODE"):
        resolve_open_meteo_access("forecast")


def test_unsupported_service_is_rejected(monkeypatch):
    monkeypatch.setenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "NON_COMMERCIAL")

    with pytest.raises(OpenMeteoAccessError, match="Unsupported"):
        resolve_open_meteo_access("unknown")

def test_render_blueprint_never_assumes_open_meteo_noncommercial_eligibility():
    repository_root = Path(__file__).resolve().parents[3]
    render = (repository_root / "render.yaml").read_text(encoding="utf-8")
    lines = render.splitlines()

    def env_block(key):
        marker = f"      - key: {key}"
        try:
            start = lines.index(marker)
        except ValueError as exc:
            raise AssertionError(f"{key} must be declared in render.yaml") from exc
        end = next(
            (
                index for index in range(start + 1, len(lines))
                if lines[index].startswith("      - key: ")
            ),
            len(lines),
        )
        return "\\n".join(lines[start:end])

    access_mode = env_block("ROOTPULSE_OPEN_METEO_ACCESS_MODE")
    assert re.search(r"(?m)^\\s+sync: false\\s*$", access_mode)
    assert not re.search(r"(?m)^\\s+value:", access_mode)

    scheduler_token = env_block("ROOTPULSE_SCHEDULER_TOKEN")
    assert re.search(r"(?m)^\\s+sync: false\\s*$", scheduler_token)
    assert not re.search(r"(?m)^\\s+value:", scheduler_token)


def test_local_env_example_keeps_licence_and_scheduler_secrets_unset():
    repository_root = Path(__file__).resolve().parents[3]
    example = (repository_root / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"(?m)^ROOTPULSE_OPEN_METEO_ACCESS_MODE=$", example)
    assert re.search(r"(?m)^ROOTPULSE_SCHEDULER_TOKEN=$", example)
\n