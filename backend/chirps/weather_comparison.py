"""Transparent model-to-model weather comparison; never treats either source as truth."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date


COMPARABLE_VARIABLES = {
    "et0_fao_evapotranspiration": "mm/day",
    "precipitation_sum": "mm/day",
    "temperature_2m_max": "°C",
    "temperature_2m_min": "°C",
    "relative_humidity_2m_mean": "%",
    "relative_humidity_2m_max": "%",
    "relative_humidity_2m_min": "%",
    "wind_speed_10m_mean": "m/s",
    "wind_speed_10m_max": "m/s",
    "shortwave_radiation_sum": "MJ/m²/day",
}


class WeatherComparisonError(ValueError):
    """Raised when two weather products cannot be compared safely."""


def _number(value, label):
    if isinstance(value, bool):
        raise WeatherComparisonError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise WeatherComparisonError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise WeatherComparisonError(f"{label} must be finite.")
    return result


def _records_by_date(product, label):
    records = product.get("records")
    if not isinstance(records, list):
        raise WeatherComparisonError(f"{label}.records must be a list.")
    result = {}
    for record in records:
        if not isinstance(record, dict):
            raise WeatherComparisonError(f"{label} record must be an object.")
        try:
            day = date.fromisoformat(record.get("date"))
        except (TypeError, ValueError) as exc:
            raise WeatherComparisonError(f"{label} contains an invalid date.") from exc
        key = day.isoformat()
        if key in result:
            raise WeatherComparisonError(f"{label} contains duplicate dates.")
        result[key] = record
    return result


def compare_weather_products(historical_forecast: dict, reanalysis: dict) -> dict:
    """Compare same-date daily model values without averaging or calibration."""
    if not isinstance(historical_forecast, dict) or not isinstance(reanalysis, dict):
        raise WeatherComparisonError("Both weather products must be objects.")

    forecast_source = historical_forecast.get("source_id")
    reanalysis_source = reanalysis.get("source_id")
    if not forecast_source or not reanalysis_source or forecast_source == reanalysis_source:
        raise WeatherComparisonError("Two distinct source identifiers are required.")
    if historical_forecast.get("evidence_class") != "MODEL_ESTIMATE":
        raise WeatherComparisonError("Historical forecast must be labelled MODEL_ESTIMATE.")
    if reanalysis.get("evidence_class") != "MODEL_ESTIMATE":
        raise WeatherComparisonError("Reanalysis must be labelled MODEL_ESTIMATE.")

    for coordinate in ("requested_latitude", "requested_longitude"):
        left = historical_forecast.get(coordinate)
        right = reanalysis.get(coordinate)
        if left is None or right is None or abs(_number(left, coordinate) - _number(right, coordinate)) > 1e-6:
            raise WeatherComparisonError("Weather products must refer to the same requested coordinates.")
    if historical_forecast.get("timezone") != reanalysis.get("timezone"):
        raise WeatherComparisonError("Weather products must use the same timezone.")
    for product_name, product in (
        ("historical_forecast", historical_forecast),
        ("reanalysis", reanalysis),
    ):
        units = product.get("units")
        if not isinstance(units, dict):
            raise WeatherComparisonError(f"{product_name}.units is required.")
        for variable, expected_unit in COMPARABLE_VARIABLES.items():
            if units.get(variable) != expected_unit:
                raise WeatherComparisonError(
                    f"{product_name}.{variable} must use {expected_unit!r}."
                )

    forecast_records = _records_by_date(historical_forecast, "historical_forecast")
    reanalysis_records = _records_by_date(reanalysis, "reanalysis")
    common_dates = sorted(set(forecast_records) & set(reanalysis_records))

    daily_differences = []
    summary_values = defaultdict(list)
    missing_pairs = defaultdict(int)
    for day in common_dates:
        forecast_record = forecast_records[day]
        reanalysis_record = reanalysis_records[day]
        variables = {}
        for variable, unit in COMPARABLE_VARIABLES.items():
            left = forecast_record.get(variable)
            right = reanalysis_record.get(variable)
            if left is None or right is None:
                missing_pairs[variable] += 1
                continue
            left_value = _number(left, f"{day}.{variable}.historical_forecast")
            right_value = _number(right, f"{day}.{variable}.reanalysis")
            difference = left_value - right_value
            variables[variable] = {
                "historical_forecast": left_value,
                "reanalysis": right_value,
                "difference_forecast_minus_reanalysis": difference,
                "absolute_difference": abs(difference),
                "unit": unit,
            }
            summary_values[variable].append(difference)
        daily_differences.append({"date": day, "variables": variables})

    summary = {}
    for variable, unit in COMPARABLE_VARIABLES.items():
        differences = summary_values.get(variable, [])
        if not differences:
            summary[variable] = {
                "unit": unit,
                "n": 0,
                "mean_signed_difference": None,
                "mean_absolute_difference": None,
                "root_mean_square_difference": None,
                "max_absolute_difference": None,
                "missing_pair_count": missing_pairs.get(variable, 0),
            }
            continue
        summary[variable] = {
            "unit": unit,
            "n": len(differences),
            "mean_signed_difference": sum(differences) / len(differences),
            "mean_absolute_difference": sum(abs(x) for x in differences) / len(differences),
            "root_mean_square_difference": math.sqrt(
                sum(x * x for x in differences) / len(differences)
            ),
            "max_absolute_difference": max(abs(x) for x in differences),
            "missing_pair_count": missing_pairs.get(variable, 0),
        }

    return {
        "comparison_type": "MODEL_TO_MODEL_DISAGREEMENT_NOT_VALIDATION",
        "historical_forecast_source": {
            "source_id": forecast_source,
            "model_id": historical_forecast.get("model_id"),
            "dataset": historical_forecast.get("dataset"),
        },
        "reanalysis_source": {
            "source_id": reanalysis_source,
            "model_id": reanalysis.get("model_id"),
            "dataset": reanalysis.get("dataset"),
        },
        "common_date_count": len(common_dates),
        "compared_dates": common_dates,
        "daily_differences": daily_differences,
        "summary": summary,
        "interpretation": (
            "Differences describe disagreement between two model products. "
            "Neither product is ground truth; these metrics are not forecast "
            "accuracy, calibrated uncertainty intervals, or a correction factor."
        ),
        "automatic_bias_correction_applied": False,
        "operational_recommendation_allowed": False,
    }
