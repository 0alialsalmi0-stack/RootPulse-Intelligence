
"""Live integration test for ClimateSERV CHIRPS and Open-Meteo."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from climateserv_client import (
    ClimateServClient,
    ClimateServError
)
from open_meteo_rainfall import (
    OpenMeteoError,
    fetch_daily_rainfall
)

LONGITUDE = 49.124
LATITUDE = 14.543

START_DATE = date(2025, 11, 1)
END_DATE = date(2025, 11, 3)

REPORT_PATH = Path("real_data_report.json")


def main():
    report = {
        "test": "RootPulse rainfall provider integration",
        "test_coordinate": {
            "longitude": LONGITUDE,
            "latitude": LATITUDE
        },
        "period": {
            "start": START_DATE.isoformat(),
            "end": END_DATE.isoformat()
        },
        "google_earth_engine_used": False,
        "sources": {},
        "overall_status": "failed"
    }

    primary_error = None

    try:
        chirps = ClimateServClient().fetch_daily_point(
            LONGITUDE,
            LATITUDE,
            START_DATE,
            END_DATE
        )

        if len(chirps["records"]) != 3:
            raise AssertionError(
                "Expected exactly three daily CHIRPS records."
            )

        report["sources"]["climateserv_chirps"] = {
            "status": "passed",
            "result": chirps
        }

        print(
            "ClimateSERV CHIRPS integration passed.",
            flush=True
        )

    except (
        ClimateServError,
        AssertionError,
        ValueError
    ) as exc:
        primary_error = str(exc)

        report["sources"]["climateserv_chirps"] = {
            "status": "failed",
            "error": primary_error
        }

        print(
            f"ClimateSERV CHIRPS integration failed: {exc}",
            flush=True
        )

    try:
        comparison = fetch_daily_rainfall(
            LONGITUDE,
            LATITUDE,
            START_DATE,
            END_DATE
        )

        report["sources"]["open_meteo_comparison"] = {
            "status": "passed",
            "result": comparison
        }

        print(
            "Open-Meteo independent comparison passed.",
            flush=True
        )

    except (OpenMeteoError, ValueError) as exc:
        report["sources"]["open_meteo_comparison"] = {
            "status": "unavailable",
            "error": str(exc)
        }

        print(
            f"Open-Meteo comparison unavailable: {exc}",
            flush=True
        )

    # Open-Meteo must not make a failed CHIRPS test pass.
    report["overall_status"] = (
        "passed" if primary_error is None else "failed"
    )

    report["scientific_guardrail"] = (
        "ClimateSERV CHIRPS and Open-Meteo precipitation "
        "are stored as separate provider records. "
        "No source substitution or cross-labeling is performed."
    )

    REPORT_PATH.write_text(
        json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

    print(
        f"Validation report written to {REPORT_PATH.resolve()}",
        flush=True
    )

    if primary_error is not None:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
