"""Daily FAO-56 Penman-Monteith reference evapotranspiration."""
from __future__ import annotations

import math


class Fao56Et0Error(ValueError):
    """Invalid or physically inconsistent FAO-56 ET0 input."""


def _finite(value, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise Fao56Et0Error(f"{name} must be numeric.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise Fao56Et0Error(f"{name} must be numeric.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise Fao56Et0Error(f"{name} must be finite and between {minimum} and {maximum}.")
    return number


def saturation_vapour_pressure_kpa(temp_c: float) -> float:
    return 0.6108 * math.exp((17.27 * temp_c) / (temp_c + 237.3))


def calculate_fao56_et0_daily(
    *,
    tmax_c: float,
    tmin_c: float,
    rhmax_percent: float,
    rhmin_percent: float,
    wind_speed_2m_m_s: float,
    solar_radiation_mj_m2_day: float,
    elevation_m: float,
    latitude_deg: float,
    day_of_year: int,
) -> dict:
    """Calculate daily grass-reference ET0 using FAO-56 Eq. 2.4 and radiation equations.

    Radiation is incoming shortwave Rs in MJ m-2 day-1. Wind must already be
    normalized to 2 m. Relative humidity is supplied as daily maximum/minimum.
    """
    tmax = _finite(tmax_c, "tmax_c", -40.0, 60.0)
    tmin = _finite(tmin_c, "tmin_c", -50.0, 55.0)
    if tmax < tmin:
        raise Fao56Et0Error("tmax_c must be greater than or equal to tmin_c.")
    rhmax = _finite(rhmax_percent, "rhmax_percent", 0.0, 100.0)
    rhmin = _finite(rhmin_percent, "rhmin_percent", 0.0, 100.0)
    if rhmax < rhmin:
        raise Fao56Et0Error("rhmax_percent must be greater than or equal to rhmin_percent.")
    u2 = _finite(wind_speed_2m_m_s, "wind_speed_2m_m_s", 0.0, 75.0)
    rs = _finite(solar_radiation_mj_m2_day, "solar_radiation_mj_m2_day", 0.0, 45.0)
    z = _finite(elevation_m, "elevation_m", -500.0, 6000.0)
    latitude = _finite(latitude_deg, "latitude_deg", -90.0, 90.0)
    if isinstance(day_of_year, bool) or not isinstance(day_of_year, int) or not 1 <= day_of_year <= 366:
        raise Fao56Et0Error("day_of_year must be an integer from 1 to 366.")

    tmean = (tmax + tmin) / 2.0
    es_tmax = saturation_vapour_pressure_kpa(tmax)
    es_tmin = saturation_vapour_pressure_kpa(tmin)
    es = (es_tmax + es_tmin) / 2.0
    ea = (es_tmin * rhmax / 100.0 + es_tmax * rhmin / 100.0) / 2.0
    delta = (
        4098.0 * saturation_vapour_pressure_kpa(tmean)
        / ((tmean + 237.3) ** 2)
    )

    pressure = 101.3 * (((293.0 - 0.0065 * z) / 293.0) ** 5.26)
    gamma = 0.000665 * pressure

    phi = math.radians(latitude)
    dr = 1.0 + 0.033 * math.cos(2.0 * math.pi * day_of_year / 365.0)
    solar_declination = 0.409 * math.sin(
        2.0 * math.pi * day_of_year / 365.0 - 1.39
    )
    sunset_argument = -math.tan(phi) * math.tan(solar_declination)
    sunset_angle = math.acos(max(-1.0, min(1.0, sunset_argument)))
    extraterrestrial_radiation = (
        (24.0 * 60.0 / math.pi)
        * 0.0820
        * dr
        * (
            sunset_angle * math.sin(phi) * math.sin(solar_declination)
            + math.cos(phi) * math.cos(solar_declination) * math.sin(sunset_angle)
        )
    )
    clear_sky_radiation = (0.75 + 2.0e-5 * z) * extraterrestrial_radiation
    if clear_sky_radiation <= 0.0:
        raise Fao56Et0Error("Clear-sky radiation is zero; daily ET0 cannot be calculated.")
    net_shortwave = (1.0 - 0.23) * rs
    relative_shortwave_ratio_raw = rs / clear_sky_radiation
    # FAO-56 limits Rs/Rso to 0.3..1.0 in the net-longwave equation.
    # The lower bound prevents a negative cloudiness correction at very low Rs.
    relative_shortwave_ratio = min(max(relative_shortwave_ratio_raw, 0.3), 1.0)
    radiation_ratio_clamped_low = relative_shortwave_ratio_raw < 0.3
    radiation_ratio_clamped = relative_shortwave_ratio_raw > 1.0
    cloudiness = 1.35 * relative_shortwave_ratio - 0.35
    net_longwave = (
        4.903e-9
        * (((tmax + 273.15) ** 4 + (tmin + 273.15) ** 4) / 2.0)
        * (0.34 - 0.14 * math.sqrt(ea))
        * cloudiness
    )
    net_radiation = net_shortwave - net_longwave
    soil_heat_flux = 0.0

    denominator = delta + gamma * (1.0 + 0.34 * u2)
    numerator = (
        0.408 * delta * (net_radiation - soil_heat_flux)
        + gamma * (900.0 / (tmean + 273.0)) * u2 * (es - ea)
    )
    et0 = numerator / denominator if denominator > 0 else float("nan")
    if not math.isfinite(et0) or et0 < 0.0:
        raise Fao56Et0Error("Calculated ET0 is negative or non-finite; review weather inputs.")

    return {
        "et0_mm_day": et0,
        "method": "FAO56_REV1_2025_PENMAN_MONTEITH_DAILY",
        "equation": "FAO56_EQ_2_4",
        "components": {
            "tmean_c": tmean,
            "saturation_vapour_pressure_kpa": es,
            "actual_vapour_pressure_kpa": ea,
            "vapour_pressure_deficit_kpa": es - ea,
            "slope_vapour_pressure_curve_kpa_c": delta,
            "atmospheric_pressure_kpa": pressure,
            "psychrometric_constant_kpa_c": gamma,
            "extraterrestrial_radiation_mj_m2_day": extraterrestrial_radiation,
            "clear_sky_radiation_mj_m2_day": clear_sky_radiation,
            "relative_shortwave_radiation_ratio": relative_shortwave_ratio,
            "relative_shortwave_radiation_ratio_raw": relative_shortwave_ratio_raw,
            "radiation_ratio_clamped_to_minimum": radiation_ratio_clamped_low,
            "radiation_ratio_clamped_to_one": radiation_ratio_clamped,
            "net_shortwave_radiation_mj_m2_day": net_shortwave,
            "net_longwave_radiation_mj_m2_day": net_longwave,
            "net_radiation_mj_m2_day": net_radiation,
            "soil_heat_flux_mj_m2_day": soil_heat_flux,
        },
        "input_units": {
            "temperature": "degC",
            "relative_humidity": "%",
            "wind_speed": "m/s at 2 m",
            "solar_radiation": "MJ/m2/day",
            "elevation": "m",
            "latitude": "degrees",
        },
        "quality": "CALCULATED_FROM_WEATHER_INPUTS_NOT_FIELD_VALIDATED",
        "operational_use_allowed": False,
    }
