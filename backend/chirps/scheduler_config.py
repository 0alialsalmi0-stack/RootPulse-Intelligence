"""Fail-closed validation for the internal evidence scheduler endpoint."""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit


class SchedulerConfigurationError(ValueError):
    """Raised when a scheduler secret or destination is unsafe."""


def validate_scheduler_origin(value: str) -> str:
    """Return a normalized HTTPS origin; reject URL parts that could leak secrets."""
    if not isinstance(value, str) or not value:
        raise SchedulerConfigurationError("Scheduler URL is not configured.")
    if value != value.strip() or any(ord(char) < 33 or ord(char) == 127 for char in value) or "?" in value or "#" in value:
        raise SchedulerConfigurationError("Scheduler URL contains whitespace or control characters.")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise SchedulerConfigurationError("Scheduler URL is malformed.") from exc

    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or parsed.netloc.endswith(":")
    ):
        raise SchedulerConfigurationError(
            "Scheduler URL must be an HTTPS origin without userinfo, path, query or fragment."
        )

    hostname = parsed.hostname
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        try:
            ascii_hostname = hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise SchedulerConfigurationError("Scheduler URL host is invalid.") from exc
        labels = ascii_hostname.rstrip(".").split(".")
        if (
            len(ascii_hostname) > 253
            or not labels
            or any(
                not label
                or len(label) > 63
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
                for label in labels
            )
        ):
            raise SchedulerConfigurationError("Scheduler URL host is invalid.")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise SchedulerConfigurationError("Scheduler URL port is invalid.")

    netloc = parsed.netloc
    if netloc.endswith(":443"):
        netloc = netloc[:-4]
    return f"https://{netloc}".rstrip("/")


def validate_scheduler_token(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{32,}", value):
        raise SchedulerConfigurationError("Scheduler token must contain at least 32 non-padded characters.")


def validate_scheduler_environment() -> str:
    """Validate secrets without ever returning or printing their values."""
    origin = validate_scheduler_origin(os.getenv("ROOTPULSE_SCHEDULER_URL", ""))
    validate_scheduler_token(os.getenv("ROOTPULSE_SCHEDULER_TOKEN", ""))
    return origin


if __name__ == "__main__":
    try:
        validate_scheduler_environment()
    except SchedulerConfigurationError as exc:
        raise SystemExit(str(exc)) from exc
    print("Scheduler configuration validated.")
