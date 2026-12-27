"""Direct CHIRPS v3 final daily COG extraction for a farm geometry.

Uses GDAL /vsicurl/ so Rasterio can request only the COG byte ranges needed
for the raster window. Daily values are temporally disaggregated from pentads;
they are not independent daily gauge-blended observations.
"""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlparse

import rasterio

from processor import ChirpsProcessingError, extract_raster


CHIRPS_V3_BASE = (
    "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/"
    "daily/final/{product}/cogs/{year}/"
    "chirps-v3.0.{product}.{date}.cog"
)
MAX_DAYS_PER_REQUEST = 31


def _root_cause_summary(error: BaseException) -> str:
    """Return the deepest exception type/message without losing provider diagnostics."""
    current = error
    seen: set[int] = set()
    while current.__cause__ is not None and id(current.__cause__) not in seen:
        seen.add(id(current))
        current = current.__cause__
    message = str(current).strip()
    return type(current).__name__ + (f": {message}" if message else "")


class ChirpsV3RemoteError(RuntimeError):
    """Raised when a CHIRPS v3 remote COG cannot be read or validated."""


def build_daily_cog_url(day: date, product: str = "rnl") -> str:
    if not isinstance(day, date):
        raise ValueError("day must be datetime.date.")
    if product not in ("rnl", "sat"):
        raise ValueError("product must be rnl or sat.")
    if product == "sat" and day < date(1998, 1, 1):
        raise ValueError("CHIRPS v3 sat daily disaggregation starts in 1998.")
    date_text = day.isoformat().replace("-", ".")
    return CHIRPS_V3_BASE.format(
        product=product,
        year=day.year,
        date=date_text,
    )


def fetch_daily_geometry(
    geometry_wgs84: dict,
    start_date: date,
    end_date: date,
    product: str = "rnl",
) -> dict:
    """Extract CHIRPS v3 daily COG values for a point or polygon.

    The COG is accessed remotely using HTTP range reads. Only the geometry
    window is read by the shared raster processor. The full global COG is not
    downloaded or cached by this function.
    """
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise ValueError("start_date and end_date must be datetime.date values.")
    if end_date < start_date:
        raise ValueError("end_date must not be earlier than start_date.")
    number_of_days = (end_date - start_date).days + 1
    if number_of_days > MAX_DAYS_PER_REQUEST:
        raise ValueError(
            f"Maximum CHIRPS v3 request interval is {MAX_DAYS_PER_REQUEST} days."
        )
    if product not in ("rnl", "sat"):
        raise ValueError("product must be rnl or sat.")
    if product == "sat" and start_date < date(1998, 1, 1):
        raise ValueError("CHIRPS v3 sat daily disaggregation starts in 1998.")

    records = []
    day = start_date
    disaggregation_source = (
        "ECMWF ERA5 reanalysis" if product == "rnl"
        else "NASA IMERG Late V07"
    )

    try:
        with rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".cog,.tif",
            GDAL_HTTP_USERAGENT=(
                "RootPulse-Intelligence/0.3 "
                "(+https://github.com/0alialsalmi0-stack/RootPulse-Intelligence)"
            ),
            GDAL_HTTP_MULTIRANGE="YES",
            GDAL_HTTP_CONNECTTIMEOUT="15",
            GDAL_HTTP_TIMEOUT="45",
            GDAL_HTTP_MAX_RETRY="1",
            GDAL_HTTP_RETRY_DELAY="1",
        ):
            while day <= end_date:
                url = build_daily_cog_url(day, product)
                remote_path = "/vsicurl/" + urlparse(url).geturl()

                try:
                    extracted = extract_raster(
                        remote_path,
                        geometry_wgs84,
                    )
                except ChirpsProcessingError as exc:
                    raise ChirpsV3RemoteError(
                        "Unable to read CHIRPS v3 COG for "
                        f"{day.isoformat()} ({product}). "
                        "Source host data.chc.ucsb.edu. "
                        f"Deepest raster/GDAL cause: {_root_cause_summary(exc)}"
                    ) from exc

                records.append({
                    "date": day.isoformat(),
                    "date_convention": "CHIRPS_V3_UTC_DAILY_LABEL",
                    "source": "CHIRPS",
                    "version": "3.0",
                    "product": product,
                    "stage": "final",
                    "precipitation_unit": "mm/day",
                    "daily_disaggregation_source": disaggregation_source,
                    "daily_interpretation": (
                        "Daily allocation of a CHIRPS v3 pentadal total; "
                        "not an independent daily station-blended observation."
                    ),
                    "source_file": url,
                    "source_sha256": None,
                    "source_checksum_note": (
                        "No full-file checksum is computed for remote range reads."
                    ),
                    **extracted,
                })
                day += timedelta(days=1)
    except ChirpsV3RemoteError:
        raise
    except Exception as exc:
        raise ChirpsV3RemoteError(
            "Remote CHIRPS v3 COG access failed."
        ) from exc

    return {
        "provider": "Climate Hazards Center",
        "dataset": "CHIRPS v3 daily final",
        "dataset_version": "3.0",
        "product": product,
        "daily_disaggregation_source": disaggregation_source,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "record_count": len(records),
        "records": records,
        "methodological_notes": [
            "CHIRPS v3 is fundamentally a pentadal and monthly rainfall product.",
            "Daily values are temporally disaggregated using ERA5 (rnl) or IMERG Late V07 (sat).",
            "The rnl and sat products share the same pentadal totals but allocate rainfall differently among days.",
            "Use pentadal or monthly totals where the scientific question allows.",
            "Daily date labels use a consistent UTC disaggregation convention; contributing station observation windows may differ.",
            "Compare rnl and sat when daily event timing materially affects the analysis.",
            "Raw precipitation is not effective rainfall and is not an irrigation recommendation.",
        ],
    }
