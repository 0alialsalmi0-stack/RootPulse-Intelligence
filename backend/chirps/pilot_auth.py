"""Single-owner pilot authentication for the independent RootPulse test gateway.

This is a deliberately narrow pilot identity provider, not a multi-tenant
production identity platform. It issues short-lived HMAC-signed bearer tokens
from one configured account and never exposes the RootPulse service token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 310_000
TOKEN_ISSUER = "rootpulse-independent-pilot"
TOKEN_AUDIENCE = "rootpulse-android-pilot"
TOKEN_TTL_SECONDS = 30 * 60
TOKEN_SCOPE = "rootpulse:pilot"


class PilotAuthError(ValueError):
    """Raised when a pilot password hash or access token is invalid."""


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 8192:
        raise PilotAuthError("Malformed pilot access token.")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception as exc:
        raise PilotAuthError("Malformed pilot access token.") from exc


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """Return a PBKDF2 password hash suitable for a deployment secret."""
    if not isinstance(password, str) or len(password) < 12 or len(password) > 1024:
        raise PilotAuthError("Pilot password must contain 12 to 1024 characters.")
    salt_bytes = salt or secrets.token_bytes(16)
    if len(salt_bytes) < 16:
        raise PilotAuthError("Password salt must contain at least 16 bytes.")
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt_bytes, PASSWORD_ITERATIONS, dklen=32
    )
    return "$".join((
        PASSWORD_SCHEME,
        str(PASSWORD_ITERATIONS),
        _b64url_encode(salt_bytes),
        _b64url_encode(digest),
    ))


def verify_password(password: str, encoded_hash: str) -> bool:
    if not isinstance(password, str) or not isinstance(encoded_hash, str):
        return False
    try:
        scheme, iterations_text, salt_text, digest_text = encoded_hash.split("$", 3)
        iterations = int(iterations_text)
        if scheme != PASSWORD_SCHEME or not 100_000 <= iterations <= 2_000_000:
            return False
        salt = _b64url_decode(salt_text)
        expected = _b64url_decode(digest_text)
        if len(salt) < 16 or len(expected) != 32:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations, dklen=32
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeError):
        return False


def password_hash_format_valid(encoded_hash: str) -> bool:
    if not isinstance(encoded_hash, str):
        return False
    try:
        scheme, iterations_text, salt_text, digest_text = encoded_hash.split("$", 3)
        iterations = int(iterations_text)
        salt = _b64url_decode(salt_text)
        digest = _b64url_decode(digest_text)
        return (
            scheme == PASSWORD_SCHEME
            and 100_000 <= iterations <= 2_000_000
            and len(salt) >= 16
            and len(digest) == 32
        )
    except (ValueError, TypeError):
        return False


def pilot_auth_configured(environ=None) -> bool:
    env = os.environ if environ is None else environ
    enabled = str(env.get("ROOTPULSE_PILOT_AUTH_ENABLED", "")).strip().lower()
    username = str(env.get("ROOTPULSE_PILOT_USERNAME", "")).strip()
    password_hash = str(env.get("ROOTPULSE_PILOT_PASSWORD_HASH", "")).strip()
    secret = str(env.get("ROOTPULSE_PILOT_JWT_SECRET", ""))
    return (
        enabled in {"1", "true", "yes"}
        and bool(username)
        and password_hash_format_valid(password_hash)
        and len(secret.encode("utf-8")) >= 32
    )


def issue_access_token(
    subject: str,
    secret: str,
    *,
    now: int | None = None,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
) -> str:
    if not isinstance(subject, str) or not subject.strip():
        raise PilotAuthError("Pilot token subject is required.")
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise PilotAuthError("Pilot JWT secret must contain at least 32 bytes.")
    if isinstance(ttl_seconds, bool) or not 60 <= ttl_seconds <= TOKEN_TTL_SECONDS:
        raise PilotAuthError("Pilot token lifetime must be from 60 to 1800 seconds.")
    issued = int(time.time() if now is None else now)
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "sub": subject.strip(),
        "scope": TOKEN_SCOPE,
        "iat": issued,
        "nbf": issued,
        "exp": issued + ttl_seconds,
    }
    encoded_header = _b64url_encode(json.dumps(
        header, sort_keys=True, separators=(",", ":")
    ).encode("utf-8"))
    encoded_claims = _b64url_encode(json.dumps(
        claims, sort_keys=True, separators=(",", ":")
    ).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_claims}.{_b64url_encode(signature)}"


def verify_access_token(
    token: str,
    secret: str,
    *,
    now: int | None = None,
) -> dict[str, Any]:
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise PilotAuthError("Pilot JWT authentication is not configured.")
    if not isinstance(token, str) or len(token) > 8192:
        raise PilotAuthError("Malformed pilot access token.")
    parts = token.split(".")
    if len(parts) != 3:
        raise PilotAuthError("Malformed pilot access token.")
    encoded_header, encoded_claims, encoded_signature = parts
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    supplied = _b64url_decode(encoded_signature)
    if not hmac.compare_digest(expected, supplied):
        raise PilotAuthError("Invalid pilot access token signature.")
    try:
        header = json.loads(_b64url_decode(encoded_header))
        claims = json.loads(_b64url_decode(encoded_claims))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PilotAuthError("Malformed pilot access token payload.") from exc
    if not isinstance(header, dict) or header != {"alg": "HS256", "typ": "JWT"}:
        raise PilotAuthError("Unsupported pilot access token header.")
    if not isinstance(claims, dict):
        raise PilotAuthError("Malformed pilot access token claims.")
    current = int(time.time() if now is None else now)
    try:
        issued = int(claims["iat"])
        not_before = int(claims["nbf"])
        expires = int(claims["exp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PilotAuthError("Pilot access token timestamps are invalid.") from exc
    if (
        claims.get("iss") != TOKEN_ISSUER
        or claims.get("aud") != TOKEN_AUDIENCE
        or claims.get("scope") != TOKEN_SCOPE
        or not isinstance(claims.get("sub"), str)
        or not claims["sub"].strip()
        or issued > current + 30
        or not_before > current + 30
        or expires <= current
        or expires <= issued
        or expires - issued > TOKEN_TTL_SECONDS
    ):
        raise PilotAuthError("Pilot access token is expired or has invalid claims.")
    return claims
