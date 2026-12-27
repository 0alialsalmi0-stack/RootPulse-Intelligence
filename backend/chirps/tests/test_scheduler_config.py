from pathlib import Path

import pytest

from scheduler_config import (
    SchedulerConfigurationError,
    validate_scheduler_origin,
    validate_scheduler_token,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://api.example.com", "https://api.example.com"),
        ("https://api.example.com/", "https://api.example.com"),
        ("https://api.example.com:443", "https://api.example.com"),
        ("https://api.example.com:8443", "https://api.example.com:8443"),
        ("https://127.0.0.1:8443", "https://127.0.0.1:8443"),
        ("https://[::1]:8443", "https://[::1]:8443"),
    ],
)
def test_scheduler_accepts_https_origins_only(value, expected):
    assert validate_scheduler_origin(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "http://api.example.com",
        "https://",
        "https://user:password@api.example.com",
        "https://api.example.com/internal",
        "https://api.example.com/internal/",
        "https://api.example.com?token=secret",
        "https://api.example.com#fragment",
        "https://api.example.com?",
        "https://api.example.com#",
        "https://api.example.com:",
        "https://bad_host.example",
        "https://api..example.com",
        "https://api.example.com:0",
        "https://api.example.com:65536",
        "https://api.example.com/path\\n",
        " https://api.example.com",
        "https://api.example.com ",
    ],
)
def test_scheduler_rejects_non_origin_or_malformed_urls(value):
    with pytest.raises(SchedulerConfigurationError):
        validate_scheduler_origin(value)


@pytest.mark.parametrize("token", ["", "short", "x" * 31, " " + "x" * 32, "x" * 32 + " ", "x" * 20 + "\\n" + "x" * 20, "x" * 40 + "/"])
def test_scheduler_rejects_missing_short_or_padded_tokens(token):
    with pytest.raises(SchedulerConfigurationError):
        validate_scheduler_token(token)


def test_scheduler_accepts_long_unpadded_token():
    validate_scheduler_token("x" * 48)

def test_refresh_workflow_validates_origin_before_posting_scheduler_secret():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (
        repository_root / ".github" / "workflows" / "farm-evidence-refresh.yml"
    ).read_text(encoding="utf-8")

    validator = 'ROOTPULSE_SCHEDULER_URL="$(PYTHONPATH=backend/chirps python -m scheduler_config)"'
    curl = "          curl"
    assert validator in workflow
    assert workflow.index(validator) < workflow.index(curl)
    assert "--proto '=https'" in workflow
    assert "--tlsv1.2" in workflow
    assert "--location" not in workflow
    assert "--fail-with-body" not in workflow
    assert "--output /dev/null" not in workflow


def test_refresh_workflow_uses_staging_environment_and_rejects_production_origin():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (
        repository_root / ".github" / "workflows" / "farm-evidence-refresh.yml"
    ).read_text(encoding="utf-8")

    assert "    environment: staging" in workflow
    assert "EXPECTED_STAGING_ORIGIN=\"https://rootpulse-staging.fastapicloud.dev\"" in workflow
    assert "Refusing scheduled refresh: destination is not the approved Staging origin." in workflow
    assert "vars.ROOTPULSE_SCHEDULER_URL" in workflow
    assert "secrets.ROOTPULSE_SCHEDULER_URL" not in workflow
    assert "secrets.ROOTPULSE_SCHEDULER_TOKEN" in workflow
    assert "repository Actions secrets" not in workflow
    assert "farm-evidence-refresh-response.json" in workflow
    assert "snapshot_status_" in workflow

def test_refresh_workflow_is_live_disabled_by_default_and_manual_dispatch_is_non_mutating():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (
        repository_root / ".github" / "workflows" / "farm-evidence-refresh.yml"
    ).read_text(encoding="utf-8")

    assert "id: live_refresh_guard" in workflow
    assert "ROOTPULSE_ENABLE_LIVE_FARM_REFRESH: ${{ vars.ROOTPULSE_ENABLE_LIVE_FARM_REFRESH }}" in workflow
    assert 'if [[ "${ROOTPULSE_ENABLE_LIVE_FARM_REFRESH:-}" == "true" ]]' in workflow
    assert 'echo "mode=live" >> "$GITHUB_OUTPUT"' in workflow
    assert 'elif [[ "${GITHUB_EVENT_NAME}" == "workflow_dispatch" ]]' in workflow
    assert 'echo "mode=dry_run" >> "$GITHUB_OUTPUT"' in workflow
    assert 'echo "mode=disabled" >> "$GITHUB_OUTPUT"' in workflow
    assert "if: steps.live_refresh_guard.outputs.mode != 'disabled'" in workflow
    assert """REQUEST_BODY='{"limit":1,"min_interval_hours":24,"dry_run":true}'""" in workflow
    assert "no_targets_claimed" in workflow
    assert "no_snapshots_created" in workflow
    assert "no_evidence_collected" in workflow


def test_staging_readiness_checks_scheduler_environment_secret_without_logging_it():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (
        repository_root / ".github" / "workflows" / "phase1-staging-readiness.yml"
    ).read_text(encoding="utf-8")

    assert "ROOTPULSE_SCHEDULER_URL: ${{ vars.ROOTPULSE_SCHEDULER_URL }}" in workflow
    assert "ROOTPULSE_SCHEDULER_TOKEN: ${{ secrets.ROOTPULSE_SCHEDULER_TOKEN }}" in workflow
    assert 'if [[ -z "${ROOTPULSE_SCHEDULER_TOKEN:-}" ]]' in workflow
    assert "Add it as an Environment secret under staging" in workflow
    assert "echo \"$ROOTPULSE_SCHEDULER_TOKEN\"" not in workflow
