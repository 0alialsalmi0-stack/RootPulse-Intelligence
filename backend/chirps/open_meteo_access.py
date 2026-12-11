"""Explicit Open-Meteo licence/access-mode selection.

The free endpoints are non-commercial only. Commercial access requires a
customer API key; historical/archive endpoints require Professional or
Enterprise according to the current provider pricing documentation.
"""
from __future__ import annotations

import os


class OpenMeteoAccessError(RuntimeError):
    """Raised when API access mode or licence configuration is incomplete."""


FREE_ENDPOINTS = {
    "forecast": "https://api.open-meteo.com/v1/forecast",
    "historical": "https://archive-api.open-meteo.com/v1/archive",
    "historical_forecast": "https://historical-forecast-api.open-meteo.com/v1/forecast",
    "archive": "https://archive-api.open-meteo.com/v1/archive",
}
CUSTOMER_ENDPOINTS = {
    "forecast": "https://customer-api.open-meteo.com/v1/forecast",
    "historical": "https://customer-archive-api.open-meteo.com/v1/archive",
    "historical_forecast": "https://customer-historical-forecast-api.open-meteo.com/v1/forecast",
    "archive": "https://customer-archive-api.open-meteo.com/v1/archive",
}


def resolve_open_meteo_access(service: str) -> dict:
    if service not in FREE_ENDPOINTS:
        raise OpenMeteoAccessError("Unsupported Open-Meteo service.")

    mode = os.getenv("ROOTPULSE_OPEN_METEO_ACCESS_MODE", "").strip().upper()
    if mode == "NON_COMMERCIAL":
        return {
            "url": FREE_ENDPOINTS[service],
            "params": {},
            "usage_mode": "NON_COMMERCIAL_FREE_API",
            "attribution": "Weather data by Open-Meteo.com",
            "data_license": "CC BY 4.0",
        }

    if mode != "COMMERCIAL":
        raise OpenMeteoAccessError(
            "Set ROOTPULSE_OPEN_METEO_ACCESS_MODE to NON_COMMERCIAL or COMMERCIAL "
            "after confirming the application's actual use."
        )

    api_key = os.getenv("ROOTPULSE_OPEN_METEO_API_KEY", "").strip()
    if not api_key:
        raise OpenMeteoAccessError(
            "Commercial Open-Meteo use requires ROOTPULSE_OPEN_METEO_API_KEY."
        )

    plan = os.getenv("ROOTPULSE_OPEN_METEO_API_PLAN", "").strip().upper()
    if service in {"historical", "archive", "historical_forecast"}:
        allowed_plans = {"PROFESSIONAL", "ENTERPRISE"}
    else:
        allowed_plans = {"STANDARD", "PROFESSIONAL", "ENTERPRISE"}
    if plan not in allowed_plans:
        required = "PROFESSIONAL or ENTERPRISE" if service in {"historical", "archive", "historical_forecast"} else (
            "STANDARD, PROFESSIONAL or ENTERPRISE"
        )
        raise OpenMeteoAccessError(
            f"{service} commercial access requires a configured {required} plan."
        )

    return {
        "url": CUSTOMER_ENDPOINTS[service],
        "params": {"apikey": api_key},
        "usage_mode": f"COMMERCIAL_{plan}_CUSTOMER_API",
        "attribution": "Weather data by Open-Meteo.com",
        "data_license": "CC BY 4.0",
    }
