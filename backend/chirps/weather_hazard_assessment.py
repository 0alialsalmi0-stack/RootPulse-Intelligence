"""Source-backed, crop-aware weather hazard screening for RootPulse.

This is a screening engine, not an official warning service or disease diagnosis.
Thresholds must be supplied with explicit references and applicability; no
universal thresholds are invented. Daily rainfall cannot assess flash floods.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


VARIABLE_UNITS = {
    "temperature_2m_max": "°C",
    "temperature_2m_min": "°C",
    "precipitation_sum": "mm",
    "wind_speed_10m_max": "m/s",
    "relative_humidity_2m_mean": "%",
}
HAZARD_RULES = {
    "HEAT_STRESS_SCREEN": ("temperature_2m_max", "gte"),
    "FROST_SCREEN": ("temperature_2m_min", "lte"),
    "HEAVY_RAIN_SCREEN": ("precipitation_sum", "gte"),
    "HIGH_WIND_SCREEN": ("wind_speed_10m_max", "gte"),
}
ALLOWED_SEVERITIES = {"INFO", "WATCH", "WARNING"}
ALLOWED_SEVERITIES = {"INFO", "WATCH", "WARNING"}


class WeatherHazardAssessmentError(ValueError):
    """Raised when weather evidence or source-backed threshold rules are invalid."""


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WeatherHazardAssessmentError(f"{label} must be a non-empty string.")
    return value.strip()


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise WeatherHazardAssessmentError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise WeatherHazardAssessmentError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise WeatherHazardAssessmentError(f"{label} must be finite.")
    return result


def _date(value: Any, label: str) -> date:
    raw = _text(value, label)
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise WeatherHazardAssessmentError(f"{label} must use YYYY-MM-DD.") from exc
    if parsed.isoformat() != raw:
        raise WeatherHazardAssessmentError(f"{label} must be canonical YYYY-MM-DD.")
    return parsed


def _validate_weather(weather: dict) -> tuple[list[dict], dict]:
    if not isinstance(weather, dict):
        raise WeatherHazardAssessmentError("weather must be an object.")
    source_id = _text(weather.get("source_id"), "weather.source_id")
    evidence_class = _text(weather.get("evidence_class"), "weather.evidence_class")
    if evidence_class not in {
        "MEASURED", "LOCALLY_VALIDATED", "MODEL_ESTIMATE", "FORECAST",
        "REMOTE_SENSING_ESTIMATE", "HISTORICAL_REFERENCE",
    }:
        raise WeatherHazardAssessmentError("weather.evidence_class is unsupported.")
    timezone_name = _text(weather.get("timezone"), "weather.timezone")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise WeatherHazardAssessmentError(
            "weather.timezone must be a valid IANA timezone."
        ) from exc
    units = weather.get("units")
    if not isinstance(units, dict):
        raise WeatherHazardAssessmentError("weather.units must be an object.")
    for variable, expected in VARIABLE_UNITS.items():
        if variable in units and units[variable] != expected:
            raise WeatherHazardAssessmentError(
                f"weather.units.{variable} must be {expected!r}."
            )
    records = weather.get("records")
    if not isinstance(records, list) or not records or len(records) > 366:
        raise WeatherHazardAssessmentError(
            "weather.records must contain 1 to 366 daily records."
        )
    normalized = []
    previous = None
    for index, item in enumerate(records):
        if not isinstance(item, dict):
            raise WeatherHazardAssessmentError(f"weather.records[{index}] must be an object.")
        day = _date(item.get("date"), f"weather.records[{index}].date")
        if previous is not None and day != previous + timedelta(days=1):
            raise WeatherHazardAssessmentError(
                "weather.records must be unique, ordered and calendar-contiguous."
            )
        previous = day
        values = {}
        variable_bounds = {
            "temperature_2m_max": (-80.0, 70.0),
            "temperature_2m_min": (-90.0, 65.0),
            "precipitation_sum": (0.0, 2000.0),
            "wind_speed_10m_max": (0.0, 150.0),
            "relative_humidity_2m_mean": (0.0, 100.0),
        }
        for variable in VARIABLE_UNITS:
            raw = item.get(variable)
            if raw is None:
                values[variable] = None
            else:
                value = _finite(raw, f"weather.records[{index}].{variable}")
                lower, upper = variable_bounds[variable]
                if not lower <= value <= upper:
                    raise WeatherHazardAssessmentError(
                        f"weather.records[{index}].{variable} is outside physical validation bounds."
                    )
                values[variable] = value
        if values["temperature_2m_min"] is not None and values["temperature_2m_max"] is not None:
            if values["temperature_2m_min"] > values["temperature_2m_max"]:
                raise WeatherHazardAssessmentError(
                    f"weather.records[{index}] minimum temperature exceeds maximum."
                )
        if values["precipitation_sum"] is not None and values["precipitation_sum"] < 0:
            raise WeatherHazardAssessmentError("Daily precipitation cannot be negative.")
        if values["relative_humidity_2m_mean"] is not None and not 0 <= values["relative_humidity_2m_mean"] <= 100:
            raise WeatherHazardAssessmentError("Relative humidity must be within 0..100%.")
        normalized.append({"date": day, **values})
    return normalized, {
        "source_id": source_id,
        "evidence_class": evidence_class,
        "timezone": timezone_name,
        "units": {key: value for key, value in units.items() if key in VARIABLE_UNITS},
    }


def _validate_rule(rule: dict, index: int) -> dict:
    label = f"threshold_rules[{index}]"
    if not isinstance(rule, dict):
        raise WeatherHazardAssessmentError(f"{label} must be an object.")
    rule_id = _text(rule.get("rule_id"), f"{label}.rule_id")
    hazard = _text(rule.get("hazard_type"), f"{label}.hazard_type")
    if hazard not in HAZARD_RULES:
        raise WeatherHazardAssessmentError(f"{label}.hazard_type is unsupported.")
    variable = _text(rule.get("variable"), f"{label}.variable")
    if variable not in VARIABLE_UNITS:
        raise WeatherHazardAssessmentError(f"{label}.variable is unsupported.")
    expected_variable, expected_operator = HAZARD_RULES[hazard]
    if variable != expected_variable:
        raise WeatherHazardAssessmentError(
            f"{label}.variable must be {expected_variable!r} for {hazard}."
        )
    unit = _text(rule.get("unit"), f"{label}.unit")
    if unit != VARIABLE_UNITS[variable]:
        raise WeatherHazardAssessmentError(
            f"{label}.unit must match {variable} ({VARIABLE_UNITS[variable]})."
        )
    operator = _text(rule.get("operator"), f"{label}.operator")
    if operator != expected_operator:
        raise WeatherHazardAssessmentError(
            f"{label}.operator must be {expected_operator!r} for {hazard}."
        )
    threshold = _finite(rule.get("threshold"), f"{label}.threshold")
    severity = _text(rule.get("severity"), f"{label}.severity")
    if severity not in ALLOWED_SEVERITIES:
        raise WeatherHazardAssessmentError(f"{label}.severity is unsupported.")
    consecutive = rule.get("minimum_consecutive_days", 1)
    if isinstance(consecutive, bool) or not isinstance(consecutive, int) or not 1 <= consecutive <= 30:
        raise WeatherHazardAssessmentError(
            f"{label}.minimum_consecutive_days must be an integer from 1 to 30."
        )
    source = rule.get("source")
    if not isinstance(source, dict):
        raise WeatherHazardAssessmentError(f"{label}.source is required.")
    source_id = _text(source.get("source_id"), f"{label}.source.source_id")
    citation = _text(source.get("citation"), f"{label}.source.citation")
    applicability = rule.get("applicability")
    if not isinstance(applicability, dict):
        raise WeatherHazardAssessmentError(f"{label}.applicability is required.")
    crop_codes = applicability.get("crop_codes")
    if not isinstance(crop_codes, list) or not crop_codes or any(
        not isinstance(code, str) or not code.strip() for code in crop_codes
    ):
        raise WeatherHazardAssessmentError(
            f"{label}.applicability.crop_codes must be a non-empty list; use ['*'] only for a genuinely general rule."
        )
    region_code = _text(applicability.get("region_code"), f"{label}.applicability.region_code")
    return {
        "rule_id": rule_id,
        "hazard_type": hazard,
        "variable": variable,
        "unit": unit,
        "operator": operator,
        "threshold": threshold,
        "severity": severity,
        "minimum_consecutive_days": consecutive,
        "source": {"source_id": source_id, "citation": citation},
        "applicability": {
            "crop_codes": [code.strip().upper() for code in crop_codes],
            "region_code": region_code.upper(),
        },
    }


def assess_weather_hazards(
    weather: dict,
    threshold_rules: list[dict],
    *,
    crop_code: str,
    region_code: str,
) -> dict:
    """Evaluate explicit, cited daily weather thresholds for one crop and region.

    Missing daily values break a consecutive run; they are never treated as zero.
    The result is informational screening and never an official emergency warning.
    """
    records, source = _validate_weather(weather)
    if not isinstance(threshold_rules, list):
        raise WeatherHazardAssessmentError("threshold_rules must be a list.")
    crop = _text(crop_code, "crop_code").upper()
    region = _text(region_code, "region_code").upper()
    rules = [_validate_rule(rule, i) for i, rule in enumerate(threshold_rules)]
    if len({rule["rule_id"] for rule in rules}) != len(rules):
        raise WeatherHazardAssessmentError("threshold_rules.rule_id values must be unique.")

    alerts = []
    not_assessed = []
    for rule in rules:
        applies = (
            "*" in rule["applicability"]["crop_codes"]
            or crop in rule["applicability"]["crop_codes"]
        ) and rule["applicability"]["region_code"] in {"*", region}
        if not applies:
            not_assessed.append({
                "rule_id": rule["rule_id"],
                "hazard_type": rule["hazard_type"],
                "status": "NOT_APPLICABLE",
                "reason": "CROP_OR_REGION_OUTSIDE_RULE_SCOPE",
            })
            continue
        if rule["variable"] not in source["units"]:
            not_assessed.append({
                "rule_id": rule["rule_id"],
                "hazard_type": rule["hazard_type"],
                "status": "NOT_ASSESSED",
                "reason": "REQUIRED_WEATHER_VARIABLE_OR_UNIT_UNAVAILABLE",
            })
            continue

        runs = []
        current = []
        for record in records:
            value = record[rule["variable"]]
            triggered = (
                value is not None
                and (
                    value >= rule["threshold"]
                    if rule["operator"] == "gte"
                    else value <= rule["threshold"]
                )
            )
            if triggered:
                current.append((record["date"], value))
            else:
                if current:
                    runs.append(current)
                    current = []
        if current:
            runs.append(current)

        matched = [
            run for run in runs
            if len(run) >= rule["minimum_consecutive_days"]
        ]
        for run in matched:
            values = [value for _, value in run]
            alerts.append({
                "alert_id": f"{rule['rule_id']}:{run[0][0]}:{run[-1][0]}",
                "rule_id": rule["rule_id"],
                "hazard_type": rule["hazard_type"],
                "severity": rule["severity"],
                "start_date": run[0][0].isoformat(),
                "end_date": run[-1][0].isoformat(),
                "duration_days": len(run),
                "variable": rule["variable"],
                "threshold": rule["threshold"],
                "unit": rule["unit"],
                "observed_minimum": min(values),
                "observed_maximum": max(values),
                "operator": rule["operator"],
                "weather_source_id": source["source_id"],
                "weather_evidence_class": source["evidence_class"],
                "threshold_source": rule["source"],
                "interpretation": "SOURCE_BACKED_WEATHER_THRESHOLD_SCREEN_ONLY",
            })

    if not rules:
        status = "NO_THRESHOLD_RULES_CONFIGURED"
    elif alerts and not_assessed:
        status = "ALERTS_FOUND_PARTIAL_ASSESSMENT"
    elif alerts:
        status = "ALERTS_FOUND"
    elif len(not_assessed) == len(rules):
        status = "NOT_ASSESSED"
    elif not_assessed:
        status = "PARTIALLY_ASSESSED"
    else:
        status = "NO_CONFIGURED_THRESHOLD_TRIGGERED"

    return {
        "status": status,
        "rule_count": len(rules),
        "not_assessed_rule_count": len(not_assessed),
        "assessed_rule_count": len(rules) - len(not_assessed),
        "farm_context": {"crop_code": crop, "region_code": region},
        "weather_context": source,
        "alert_count": len(alerts),
        "alerts": alerts,
        "rules_not_assessed": not_assessed,
        "hazards_not_assessed": {
            "flash_flood": {
                "status": "NOT_ASSESSED",
                "reason": (
                    "Daily rainfall alone cannot establish flash-flood risk; "
                    "sub-hourly rainfall intensity, catchment response, terrain, "
                    "drainage and authoritative local thresholds are required."
                ),
            },
            "crop_disease_or_pest_diagnosis": {
                "status": "NOT_ASSESSED",
                "reason": (
                    "Weather suitability screening is not a diagnosis. "
                    "A crop-pathogen-specific model and validated local observations "
                    "are required before issuing a disease or pest alert."
                ),
            },
        },
        "safety": {
            "informational_screening_only": True,
            "official_emergency_warning": False,
            "disease_or_pest_diagnosis": False,
            "operational_irrigation_instruction": False,
            "locally_calibrated": False,
            "thresholds_require_source_and_scope": True,
        },
        "limitations": [
            "Thresholds are caller-supplied and must be approved for the crop and region.",
            "Forecast and model-estimated weather retain their evidence class.",
            "A missing weather value breaks a consecutive-day run; it is not zero.",
            "Daily precipitation does not represent sub-hourly intensity or effective rainfall.",
            "No probability or confidence score is inferred from threshold matches.",
        ],
    }
