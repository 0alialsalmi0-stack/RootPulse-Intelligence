"""Independent FAO-56 Penman-Monteith reference implementation for regression tests.

This module is a calculation oracle for published FAO-56 examples. It is not
an alternative production data pipeline and does not calibrate local crop
coefficients or field water balance.
"""
from __future__ import annotations

import math


class Fao56ReferenceError(ValueError):
    """Raised when a FAO-56 reference input is outside its valid domain."""


def saturation_vapour_pressure_kpa(temperature_c: float) -> float:
    return 0.6108 * math.exp((17.27 * temperature_c) / (temperature_c + 237.3))


def calculate_fao56_et0_reference(
    *,
    day_of_year: int,
    latitude_deg: float,
    elevation_m: float,
    tmin_c: float,
    tmax_c: float,
    rhmax_percent: float,
    rhmin_percent: float,
    wind_2m_m_s: float,
    solar_radiation_mj_m2_day: float,
) -> dict:
    """Calculate daily ET0 using FAO-56 PM and the RHmax/RHmin vapour path."""
    values = (
        latitude_deg, elevation_m, tmin_c, tmax_c, rhmax_percent,
        rhmin_percent, wind_2m_m_s, solar_radiation_mj_m2_day,
    )
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in values):
        raise Fao56ReferenceError("All meteorological inputs must be finite numeric values.")
    if isinstance(day_of_year, bool) or not isinstance(day_of_year, int) or not 1 <= day_of_year <= 366:
        raise Fao56ReferenceError("day_of_year must be an integer from 1 to 366.")
    if not -90 <= latitude_deg <= 90:
        raise Fao56ReferenceError("latitude_deg must be between -90 and 90.")
    if not -500 <= elevation_m <= 9000:
        raise Fao56ReferenceError("elevation_m is outside the supported physical range.")
    if tmax_c <= tmin_c or tmin_c <= -80 or tmax_c >= 60:
        raise Fao56ReferenceError("Temperature range is invalid.")
    if not 0 <= rhmin_percent <= rhmax_percent <= 100:
        raise Fao56ReferenceError("Relative humidity values must satisfy 0 <= RHmin <= RHmax <= 100.")
    if wind_2m_m_s < 0 or solar_radiation_mj_m2_day < 0:
        raise Fao56ReferenceError("Wind speed and solar radiation cannot be negative.")

    tmean = (tmax_c + tmin_c) / 2.0
    es_tmax = saturation_vapour_pressure_kpa(tmax_c)
    es_tmin = saturation_vapour_pressure_kpa(tmin_c)
    es = (es_tmax + es_tmin) / 2.0
    ea = (es_tmin * rhmax_percent / 100.0 + es_tmax * rhmin_percent / 100.0) / 2.0
    delta = 4098.0 * saturation_vapour_pressure_kpa(tmean) / ((tmean + 237.3) ** 2)
    pressure = 101.3 * (((293.0 - 0.0065 * elevation_m) / 293.0) ** 5.26)
    gamma = 0.000665 * pressure

    latitude_rad = math.radians(latitude_deg)
    inverse_distance = 1.0 + 0.033 * math.cos((2.0 * math.pi / 365.0) * day_of_year)
    solar_declination = 0.409 * math.sin((2.0 * math.pi / 365.0) * day_of_year - 1.39)
    sunset_argument = -math.tan(latitude_rad) * math.tan(solar_declination)
    sunset_angle = math.acos(max(-1.0, min(1.0, sunset_argument)))
    extraterrestrial_radiation = (
        (24.0 * 60.0 / math.pi) * 0.0820 * inverse_distance
        * (
            sunset_angle * math.sin(latitude_rad) * math.sin(solar_declination)
            + math.cos(latitude_rad) * math.cos(solar_declination) * math.sin(sunset_angle)
        )
    )
    clear_sky_radiation = (0.75 + 2.0e-5 * elevation_m) * extraterrestrial_radiation
    if clear_sky_radiation <= 0:
        raise Fao56ReferenceError("Clear-sky radiation is non-positive for the supplied day and location.")
    if solar_radiation_mj_m2_day > clear_sky_radiation * 1.5:
        raise Fao56ReferenceError("Solar radiation is implausibly greater than clear-sky radiation.")

    net_shortwave = (1.0 - 0.23) * solar_radiation_mj_m2_day
    cloudiness = 1.35 * min(solar_radiation_mj_m2_day / clear_sky_radiation, 1.0) - 0.35
    net_longwave = (
        4.903e-9
        * (((tmax_c + 273.16) ** 4 + (tmin_c + 273.16) ** 4) / 2.0)
        * (0.34 - 0.14 * math.sqrt(ea))
        * cloudiness
    )
    net_radiation = net_shortwave - net_longwave
    et0 = (
        0.408 * delta * net_radiation
        + gamma * (900.0 / (tmean + 273.0)) * wind_2m_m_s * (es - ea)
    ) / (delta + gamma * (1.0 + 0.34 * wind_2m_m_s))
    if not math.isfinite(et0) or et0 < 0:
        raise Fao56ReferenceError("FAO-56 reference ET0 result is invalid.")
    return {
        "et0_mm_day": et0,
        "tmean_c": tmean,
        "saturation_vapour_pressure_kpa": es,
        "actual_vapour_pressure_kpa": ea,
        "slope_vapour_pressure_curve_kpa_c": delta,
        "psychrometric_constant_kpa_c": gamma,
        "extraterrestrial_radiation_mj_m2_day": extraterrestrial_radiation,
        "clear_sky_radiation_mj_m2_day": clear_sky_radiation,
        "net_shortwave_radiation_mj_m2_day": net_shortwave,
        "net_longwave_radiation_mj_m2_day": net_longwave,
        "net_radiation_mj_m2_day": net_radiation,
        "reference": "FAO Irrigation and Drainage Paper 56, Chapter 4, Example 18",
        "implementation_class": "INDEPENDENT_PYTHON_REFERENCE_ORACLE",
    }
