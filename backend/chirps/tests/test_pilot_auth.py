from __future__ import annotations

import pytest

from pilot_auth import (
    PilotAuthError,
    hash_password,
    issue_access_token,
    verify_access_token,
    verify_password,
)


def test_password_hash_uses_salt_and_verifies():
    encoded = hash_password("A-long-private-pilot-password")
    assert encoded.startswith("pbkdf2_sha256$310000$")
    assert verify_password("A-long-private-pilot-password", encoded)
    assert not verify_password("wrong-password-value", encoded)


def test_password_hash_rejects_short_password():
    with pytest.raises(PilotAuthError):
        hash_password("short")


def test_access_token_round_trip_and_claims():
    token = issue_access_token("pilot-owner", "x" * 40, now=1_800_000_000)
    claims = verify_access_token(token, "x" * 40, now=1_800_000_010)
    assert claims["sub"] == "pilot-owner"
    assert claims["scope"] == "rootpulse:pilot"
    assert claims["exp"] == 1_800_001_800


def test_access_token_rejects_expiry_tampering_and_wrong_secret():
    token = issue_access_token("pilot-owner", "x" * 40, now=1_800_000_000)
    with pytest.raises(PilotAuthError, match="expired"):
        verify_access_token(token, "x" * 40, now=1_800_001_800)
    with pytest.raises(PilotAuthError, match="signature"):
        verify_access_token(token, "y" * 40, now=1_800_000_010)
    parts = token.split(".")
    tampered = parts[0] + "." + parts[1][:-1] + "A." + parts[2]
    with pytest.raises(PilotAuthError):
        verify_access_token(tampered, "x" * 40, now=1_800_000_010)


def test_access_token_rejects_secret_shorter_than_32_bytes():
    with pytest.raises(PilotAuthError, match="32 bytes"):
        issue_access_token("pilot-owner", "too-short")
