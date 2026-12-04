
"""Public ClimateSERV adapter for daily UCSB CHIRPS point rainfall."""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

import requests


class ClimateServError(RuntimeError):
    pass


@dataclass(frozen=True)
class ClimateServConfig:
    base_url: str = "https://climateserv.servirglobal.net/api"
    datatype: int = 0
    intervaltype: int = 0
    operationtype: int = 5
    timeout_seconds: int = 30
    max_wait_seconds: int = 240
    poll_seconds: float = 4.0


class ClimateServClient:
    def __init__(
        self,
        config=None,
        session=None,
        sleep=time.sleep,
        clock=time.monotonic
    ):
        self.config = config or ClimateServConfig()
        self.session = session or requests.Session()
        self.sleep = sleep
        self.clock = clock

    @staticmethod
    def _json(response):
        try:
            return response.json()
        except ValueError:
            body = (response.text or "").strip()
            match = re.fullmatch(
                r"[A-Za-z_$][\w$]*\((.*)\);?",
                body,
                re.DOTALL
            )
            if match:
                body = match.group(1).strip()
            try:
                return json.loads(body)
            except (TypeError, ValueError) as exc:
                raise ClimateServError(
                    "ClimateSERV returned invalid JSON."
                ) from exc

    def _request(self, method, params):
        url = (
            f"{self.config.base_url.rstrip('/')}/"
            f"{method}/"
        )
        try:
            if method == "submitDataRequest":
                response = self.session.post(
                    url,
                    data=params,
                    timeout=self.config.timeout_seconds
                )
            else:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=self.config.timeout_seconds
                )

            response.raise_for_status()
            return self._json(response)

        except requests.RequestException as exc:
            raise ClimateServError(
                f"ClimateSERV {method} failed: {exc}"
            ) from exc

    @staticmethod
    def _job_id(payload):
        if isinstance(payload, dict):
            value = payload.get("uniqueid") or payload.get("id")
        else:
            value = payload

        if isinstance(value, list):
            value = value[0] if value else None

        try:
            return str(UUID(str(value).strip()))
        except (ValueError, AttributeError) as exc:
            raise ClimateServError(
                f"Invalid ClimateSERV job ID: {value!r}"
            ) from exc

    @staticmethod
    def _progress(payload):
        value = (
            payload[0]
            if isinstance(payload, list) and payload
            else payload
        )

        if isinstance(value, dict):
            value = value.get(
                "progress",
                value.get("value")
            )

        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise ClimateServError(
                f"Invalid progress response: {payload!r}"
            ) from exc

        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ClimateServError(
                f"ClimateSERV returned failed progress: {value}"
            )

        return value

    @staticmethod
    def _date(value):
        if not isinstance(value, str):
            raise ClimateServError(
                f"Invalid ClimateSERV date: {value!r}"
            )

        for fmt in (
            "%d/%m/%Y",
            "%m/%d/%Y",
            "%Y-%m-%d"
        ):
            try:
                return datetime.strptime(
                    value.strip(),
                    fmt
                ).date()
            except ValueError:
                pass

        raise ClimateServError(
            f"Unrecognized ClimateSERV date: {value!r}"
        )

    @staticmethod
    def _mm(value):
        if isinstance(value, dict):
            key = next(
                (
                    k for k in ("avg", "average", "mean")
                    if k in value
                ),
                None
            )

            if key is None:
                raise ClimateServError(
                    "Response lacks the requested average statistic."
                )

            value = value[key]

        if value is None:
            return None

        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise ClimateServError(
                f"Invalid precipitation value: {value!r}"
            ) from exc

        if not math.isfinite(value):
            raise ClimateServError(
                "ClimateSERV returned a non-finite value."
            )

        if value in (-9999.0, -999.0):
            return None

        if value < 0:
            raise ClimateServError(
                f"Negative precipitation value: {value}"
            )

        return value

    def fetch_daily_point(
        self,
        longitude: float,
        latitude: float,
        start_date: date,
        end_date: date
    ):
        if not (
            -180 <= longitude <= 180
            and -90 <= latitude <= 90
        ):
            raise ValueError(
                "Coordinates must be WGS84 longitude/latitude."
            )

        if (
            end_date < start_date
            or (end_date - start_date).days > 365 * 20
        ):
            raise ValueError(
                "Invalid date range; ClimateSERV supports "
                "up to 20 years per request."
            )

        geometry = {
            "type": "Point",
            "coordinates": [
                float(longitude),
                float(latitude)
            ]
        }

        payload = self._request(
            "submitDataRequest",
            {
                "datatype": self.config.datatype,
                "begintime": start_date.strftime("%m/%d/%Y"),
                "endtime": end_date.strftime("%m/%d/%Y"),
                "intervaltype": self.config.intervaltype,
                "operationtype": self.config.operationtype,
                "dateType_Category": "default",
                "isZip_CurrentDataType": "false",
                "geometry": json.dumps(
                    geometry,
                    separators=(",", ":")
                )
            }
        )

        job_id = self._job_id(payload)

        deadline = (
            self.clock() + self.config.max_wait_seconds
        )

        progress = 0.0

        while progress < 100:
            if self.clock() >= deadline:
                raise ClimateServError(
                    f"ClimateSERV job timed out at {progress:.1f}%."
                )

            progress = self._progress(
                self._request(
                    "getDataRequestProgress",
                    {"id": job_id}
                )
            )

            if progress < 100:
                self.sleep(self.config.poll_seconds)

        result = self._request(
            "getDataFromRequest",
            {"id": job_id}
        )

        granules = (
            result.get("data")
            if isinstance(result, dict)
            else None
        )

        if not isinstance(granules, list):
            raise ClimateServError(
                "ClimateSERV response does not contain a data array."
            )

        by_date = {}

        for item in granules:
            if not isinstance(item, dict):
                raise ClimateServError(
                    "Malformed ClimateSERV data granule."
                )

            day = self._date(item.get("date"))

            if start_date <= day <= end_date:
                if day in by_date:
                    raise ClimateServError(
                        f"Duplicate daily result: {day}"
                    )

                by_date[day] = self._mm(
                    item.get("value")
                )

        days = [
            start_date + timedelta(days=i)
            for i in range(
                (end_date - start_date).days + 1
            )
        ]

        missing = [
            d.isoformat()
            for d in days
            if d not in by_date
        ]

        if missing:
            raise ClimateServError(
                "ClimateSERV omitted requested dates: "
                + ", ".join(missing)
            )

        return {
            "provider": "ClimateSERV / SERVIR",
            "dataset": "UCSB CHIRPS daily rainfall",
            "dataset_version": (
                "2.0 endpoint lineage; API response "
                "does not expose version metadata"
            ),
            "datatype": self.config.datatype,
            "operation": "average",
            "interval": "daily",
            "longitude": float(longitude),
            "latitude": float(latitude),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "job_id": job_id,
            "records": [
                {
                    "date": d.isoformat(),
                    "precipitation_mm": by_date[d],
                    "unit": "mm/day",
                    "is_missing": by_date[d] is None
                }
                for d in days
            ],
            "provenance_note": (
                "ClimateSERV datatype 0 is documented as "
                "UCSB CHIRPS daily rainfall. The API does not "
                "expose a version field; do not label this "
                "as CHIRPS v3."
            )
        }
