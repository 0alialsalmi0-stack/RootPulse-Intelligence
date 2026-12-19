"""Crop/pathogen-specific health screening with explicit evidence boundaries.

The current Yemen Graphiola model is a literature-context screen only. It does
not estimate disease probability or diagnose infection. Red palm weevil is
handled as observation-led surveillance, never as a weather-only model.
"""
from __future__ import annotations

from datetime import date
import math
from typing import Any


class CropHealthScreeningError(ValueError):
    """Raised when crop-health evidence is incomplete or inconsistent."""


GRAPHIOLA_MODEL_ID = "YEM_DATE_PALM_GRAPHIOLA_ENVIRONMENTAL_CONTEXT_2012"
RPW_MODEL_ID = "YEM_DATE_PALM_RED_PALM_WEEVIL_SURVEILLANCE"


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CropHealthScreeningError(f"{label} must be a non-empty string.")
    return value.strip()


def _temperature(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise CropHealthScreeningError(f"{label} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise CropHealthScreeningError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or not -30 <= result <= 65:
        raise CropHealthScreeningError(f"{label} is outside the accepted physical range.")
    return result


def assess_date_palm_graphiola_context(
    records: list[dict],
    *,
    region_code: str,
    cultivar_name: str | None,
    source: dict,
    tree_age_years: float | None = None,
) -> dict:
    """Compare weather observations with the published Yemen study context."""
    region = _text(region_code, "region_code").upper()
    if region != "YEMEN_SOUTHERN_COASTAL_PLAINS":
        return {
            "status": "OUTSIDE_STUDY_REGION",
            "model_id": GRAPHIOLA_MODEL_ID,
            "disease": "Graphiola leaf spot (Graphiola phaenicis)",
            "environmental_context_matches": None,
            "disease_probability": None,
            "diagnosis": False,
            "limitations": ["The local study evidence is limited to Yemen southern coastal plains."],
        }
    if not isinstance(records, list) or not records or len(records) > 400:
        raise CropHealthScreeningError("records must contain 1 to 400 daily observations.")
    if not isinstance(source, dict):
        raise CropHealthScreeningError("source must contain provenance metadata.")
    source_id = _text(source.get("source_id"), "source.source_id")
    evidence_class = _text(source.get("evidence_class"), "source.evidence_class")
    if evidence_class not in {"MEASURED", "LOCALLY_VALIDATED", "MODEL_ESTIMATE", "FORECAST"}:
        raise CropHealthScreeningError("Weather evidence class is unsupported.")
    parsed = []
    previous = None
    for index, item in enumerate(records):
        if not isinstance(item, dict):
            raise CropHealthScreeningError(f"records[{index}] must be an object.")
        try:
            day = date.fromisoformat(_text(item.get("date"), f"records[{index}].date"))
        except ValueError as exc:
            raise CropHealthScreeningError(f"records[{index}].date must use YYYY-MM-DD.") from exc
        if previous is not None and (day - previous).days != 1:
            raise CropHealthScreeningError("Daily records must be continuous; gaps cannot be interpolated.")
        previous = day
        temp = _temperature(item.get("air_temperature_c"), f"records[{index}].air_temperature_c")
        dew = item.get("heavy_dew_or_leaf_wetness_observed")
        if dew is not None and not isinstance(dew, bool):
            raise CropHealthScreeningError("heavy_dew_or_leaf_wetness_observed must be boolean or null.")
        parsed.append((day, temp, dew))
    evaluable = [x for x in parsed if x[2] is not None]
    matches = [x for x in evaluable if 32.0 <= x[1] <= 38.0 and x[2] is True]
    cultivar = cultivar_name.strip() if isinstance(cultivar_name, str) and cultivar_name.strip() else None
    if tree_age_years is not None:
        if isinstance(tree_age_years, bool) or not isinstance(tree_age_years, (int, float)) or not math.isfinite(float(tree_age_years)) or not 0 <= tree_age_years <= 200:
            raise CropHealthScreeningError("tree_age_years must be between 0 and 200 when supplied.")
        tree_age_years = float(tree_age_years)
    cultivar_context = "NOT_MATCHED"
    if cultivar:
        normalized = cultivar.strip().casefold()
        if normalized in {"gizaz", "tha-fal", "thafal", "khodari"}:
            cultivar_context = "LOWER_INFECTION_REPORTED_IN_ONE_LOCAL_STUDY"
        elif normalized == "sagaee":
            cultivar_context = "NO_SYMPTOMS_REPORTED_IN_ONE_LOCAL_STUDY"
        elif normalized in {"shahree", "soqotree", "khalas"}:
            cultivar_context = "HIGHER_SUSCEPTIBILITY_REPORTED_IN_ONE_LOCAL_STUDY"
    status = "NOT_ASSESSED_MISSING_DEW_OR_LEAF_WETNESS" if len(evaluable) != len(parsed) else "CONTEXT_SCREEN_COMPLETED"
    return {
        "status": status,
        "model_id": GRAPHIOLA_MODEL_ID,
        "disease": "Graphiola leaf spot (Graphiola phaenicis)",
        "region_code": region,
        "date_start": parsed[0][0].isoformat(),
        "date_end": parsed[-1][0].isoformat(),
        "weather_source": {"source_id": source_id, "evidence_class": evidence_class},
        "published_context": {
            "temperature_range_c": [32.0, 38.0],
            "moisture_context": "heavy dew or leaf wetness observed",
            "interpretation": "Conditions reported as favorable in one 2012 local study; not a validated infection threshold.",
        },
        "evaluated_days": len(evaluable),
        "total_days": len(parsed),
        "environmental_context_match_days": len(matches),
        "matching_dates": [x[0].isoformat() for x in matches],
        "cultivar_name_as_entered": cultivar,
        "cultivar_response_context": cultivar_context,
        "tree_age_years": tree_age_years,
        "tree_age_context": (
            "AGE_ASSOCIATION_REPORTED_IN_ONE_LOCAL_STUDY_NO_AGE_THRESHOLD_VALIDATED"
            if tree_age_years is not None else "NOT_PROVIDED"
        ),
        "disease_probability": None,
        "diagnosis": False,
        "field_confirmation_required": True,
        "limitations": [
            "The 32–38 C range is a reported summer context, not a validated pathogen infection threshold.",
            "The publication summary does not specify whether 32–38 C is a daily maximum, mean or instantaneous measurement; range overlap is descriptive only.",
            "The publication summary supplies no leaf-wetness duration, RH threshold, infection probability or forecast lead time.",
            "Cultivar response labels come from one local study and are not generalized to other pathogens or regions.",
            "Weather suitability does not prove pathogen presence; field scouting and expert/pathology confirmation are required.",
        ],
    }


def assess_red_palm_weevil_surveillance(observations: list[dict]) -> dict:
    """Raise a referral flag only from documented field/trap observations."""
    if not isinstance(observations, list) or len(observations) > 500:
        raise CropHealthScreeningError("observations must be a list of at most 500 records.")
    accepted = {"verified_species_trap_capture", "trained_inspector_symptom_report", "official_plant_protection_report"}
    referrals = []
    for index, item in enumerate(observations):
        if not isinstance(item, dict):
            raise CropHealthScreeningError(f"observations[{index}] must be an object.")
        kind = _text(item.get("observation_type"), f"observations[{index}].observation_type")
        if kind not in accepted:
            continue
        source = _text(item.get("source_reference"), f"observations[{index}].source_reference")
        observed_on = _text(item.get("observed_on"), f"observations[{index}].observed_on")
        try:
            date.fromisoformat(observed_on)
        except ValueError as exc:
            raise CropHealthScreeningError("observed_on must use YYYY-MM-DD.") from exc
        verified = item.get("species_identified") is True if kind == "verified_species_trap_capture" else True
        if verified:
            local_context = None
            region = item.get("region_code")
            cultivar = item.get("cultivar_name")
            age = item.get("tree_age_years")
            if age is not None and (
                isinstance(age, bool) or not isinstance(age, (int, float))
                or not math.isfinite(float(age)) or not 0 <= age <= 200
            ):
                raise CropHealthScreeningError("tree_age_years must be between 0 and 200 when supplied.")
            if region is not None and (not isinstance(region, str) or not region.strip()):
                raise CropHealthScreeningError("region_code must be a non-empty string when supplied.")
            if cultivar is not None and (not isinstance(cultivar, str) or not cultivar.strip()):
                raise CropHealthScreeningError("cultivar_name must be a non-empty string when supplied.")
            if region == "WADI_HADHRAMOUT_SEIYUN_SHIBAM_AL_QATEEN":
                cultivar_rates = {
                    "sabiahsafra": 16.67, "khalas": 11.67,
                    "nabootsaif": 2.42, "mijraf": 1.32,
                }
                cultivar_rate = (
                    cultivar_rates.get(cultivar.casefold())
                    if isinstance(cultivar, str) else None
                )
                month = date.fromisoformat(observed_on).month
                seasonal_context = (
                    "MARCH_MONTH_CONTAINS_REPORTED_MID_MONTH_PEAK_NOT_A_DAILY_FORECAST"
                    if month == 3 else
                    "JULY_MONTH_CONTAINS_REPORTED_MID_MONTH_MINIMUM_NOT_ABSENCE"
                    if month == 7 else
                    "NO_MONTH_SPECIFIC_ACTIVITY_CONTEXT"
                )
                local_context = {
                    "reference_id": "YEM_DATE_PALM_RPW_WADI_HADHRAMOUT_FIELD_SURVEY_2017",
                    "historical_cultivar_sample_infestation_percent": cultivar_rate,
                    "cultivar_rate_is_current_farm_risk": False,
                    "tree_age_years_as_entered": age,
                    "seasonal_activity_context": seasonal_context,
                    "seasonal_reference_id": "YEM_DATE_PALM_RPW_SEASONAL_TRAP_ACTIVITY_WADI_HADHRAMOUT_2025",
                    "interpretation": "Historical Wadi Hadhramout study context only; not a current risk score or absence/presence inference.",
                }
            referrals.append({
                "observation_type": kind,
                "observed_on": observed_on,
                "source_reference": source,
                "local_reference_context": local_context,
                "status": "REFER_TO_COMPETENT_PLANT_PROTECTION_AUTHORITY",
            })
    return {
        "status": "REFERRAL_REQUIRED" if referrals else "NO_VERIFIED_SURVEILLANCE_TRIGGER",
        "pest": "Red palm weevil (Rhynchophorus ferrugineus)",
        "verified_observation_count": len(referrals),
        "referrals": referrals,
        "diagnosis": False,
        "weather_only_prediction": False,
        "pesticide_recommendation": False,
        "limitations": [
            "Weather alone cannot establish infestation.",
            "Trap capture requires species identification and trap-effort metadata.",
            "Referral is not a diagnosis; inspection by the competent plant-protection authority is required.",
        ],
    }



def assess_bactrocera_zonata_surveillance(
    *,
    crop_code: str,
    region_code: str,
    observed_on: str,
    trap_capture_count: int,
    species_identified: bool,
    source_reference: str,
    fruit_ripening_observed: bool | None = None,
) -> dict:
    """Use Lahij trap/host-season evidence only for species-confirmed B. zonata."""
    crop = _text(crop_code, "crop_code").upper()
    region = _text(region_code, "region_code").upper()
    source = _text(source_reference, "source_reference")
    if crop not in {"MANGO", "GUAVA"}:
        raise CropHealthScreeningError("Bactrocera zonata reference is limited to mango and guava.")
    if not isinstance(species_identified, bool):
        raise CropHealthScreeningError("species_identified must be boolean.")
    if fruit_ripening_observed is not None and not isinstance(fruit_ripening_observed, bool):
        raise CropHealthScreeningError("fruit_ripening_observed must be boolean or null.")
    if isinstance(trap_capture_count, bool) or not isinstance(trap_capture_count, int) or trap_capture_count < 0:
        raise CropHealthScreeningError("trap_capture_count must be a non-negative integer.")
    try:
        day = date.fromisoformat(_text(observed_on, "observed_on"))
    except ValueError as exc:
        raise CropHealthScreeningError("observed_on must use YYYY-MM-DD.") from exc
    if region != "LAHIJ_GOVERNORATE":
        return {
            "status": "OUTSIDE_STUDY_REGION",
            "model_id": "YEM_MANGO_GUAVA_BACTROCERA_ZONATA_LAHEJ_2012",
            "referral_required": False,
            "limitations": ["The local trap study is specific to Lahij Governorate."],
        }
    if not species_identified:
        status = "NOT_ASSESSED_SPECIES_UNCONFIRMED"
    elif trap_capture_count <= 0:
        status = "NO_CAPTURE_RECORDED"
    else:
        status = "VERIFIED_TRAP_SURVEILLANCE_TRIGGER"
    ripening_months = {6, 7, 8, 9} if crop == "MANGO" else {5, 6, 7, 8}
    return {
        "status": status,
        "model_id": "YEM_MANGO_GUAVA_BACTROCERA_ZONATA_LAHEJ_2012",
        "crop_code": crop,
        "region_code": region,
        "observed_on": day.isoformat(),
        "trap_capture_count": trap_capture_count,
        "species_identified": species_identified,
        "historical_host_ripening_month_context": day.month in ripening_months,
        "fruit_ripening_observed": fruit_ripening_observed,
        "historical_peak_capture_month_context": day.month in {8, 9},
        "source_reference": source,
        "referral_required": status == "VERIFIED_TRAP_SURVEILLANCE_TRIGGER",
        "disease_or_pest_probability": None,
        "limitations": [
            "The local study has an internal year-label inconsistency and is used only as historical context.",
            "Calendar month is not a substitute for observed fruit maturity at the farm.",
            "Temperature association is not a causal threshold; trap capture and species identification are required.",
            "A trap trigger is a referral for inspection, not proof of crop infestation or a pesticide recommendation.",
        ],
    }


def assess_yemen_coffee_berry_moth_differential(
    *,
    region_code: str,
    local_symptom_label: str,
    verified_cause: str | None,
    source_reference: str,
) -> dict:
    """Separate locally reported coffee 'Khariz' from confirmed moth and dieback."""
    region = _text(region_code, "region_code").upper()
    symptom = _text(local_symptom_label, "local_symptom_label").upper()
    source = _text(source_reference, "source_reference")
    allowed_regions = {
        "YEMEN_SANAA_PROJECT_AREA",
        "YEMEN_IBB_PROJECT_AREA",
        "YEMEN_DHAMAR_PROJECT_AREA",
    }
    if region not in allowed_regions:
        return {
            "status": "OUTSIDE_PROJECT_REGIONS",
            "model_id": "YEM_COFFEE_BERRY_MOTH_SANA_A_IBB_DHAMAR_2021",
            "diagnosis": False,
        }
    if symptom != "KHARIZ":
        return {
            "status": "NOT_ASSESSED_SYMPTOM_NOT_IN_LOCAL_REFERENCE",
            "model_id": "YEM_COFFEE_BERRY_MOTH_SANA_A_IBB_DHAMAR_2021",
            "diagnosis": False,
        }
    cause = verified_cause.strip().upper() if isinstance(verified_cause, str) and verified_cause.strip() else None
    if cause == "COFFEE_BERRY_MOTH":
        status = "CONFIRMED_CAUSE_REQUIRES_PLANT_PROTECTION_FOLLOWUP"
    elif cause == "DIEBACK_NUTRIENT_DEFICIENCY":
        status = "NON_PEST_AGRONOMIC_DIFFERENTIAL"
    else:
        status = "NOT_ASSESSED_AMBIGUOUS_LOCAL_SYMPTOM"
    return {
        "status": status,
        "model_id": "YEM_COFFEE_BERRY_MOTH_SANA_A_IBB_DHAMAR_2021",
        "crop_code": "COFFEE",
        "region_code": region,
        "local_symptom_label": symptom,
        "verified_cause": cause,
        "source_reference": source,
        "diagnosis": False,
        "pesticide_recommendation": False,
        "limitations": [
            "Khariz is a local symptom label, not a pathogen or insect identification.",
            "Coffee Berry Moth was confirmed in the project through laboratory analysis and field visits.",
            "The project also documented non-pest dieback associated with nutrient deficiency in alkaline soils.",
            "No weather threshold or disease probability is supplied by the reference.",
        ],
    }


def assess_sorghum_early_pest_surveillance(
    *,
    region_code: str,
    days_after_sowing: int,
    observed_species: str | None = None,
    field_observation_reference: str | None = None,
) -> dict:
    """Expose the historical first-three-weeks surveillance window for sorghum."""
    region = _text(region_code, "region_code").upper()
    if isinstance(days_after_sowing, bool) or not isinstance(days_after_sowing, int) or not 0 <= days_after_sowing <= 180:
        raise CropHealthScreeningError("days_after_sowing must be an integer from 0 to 180.")
    allowed_species = {"ATHERIGONA YORKI", "CHILO PARTELLUS", "SESAMIA CRETICA"}
    species = observed_species.strip().upper() if isinstance(observed_species, str) and observed_species.strip() else None
    reference = field_observation_reference.strip() if isinstance(field_observation_reference, str) and field_observation_reference.strip() else None
    in_region = region == "FORMER_PDR_YEMEN_STUDY_SCOPE"
    if not in_region:
        return {
            "status": "OUTSIDE_HISTORICAL_STUDY_SCOPE",
            "model_id": "YEM_SORGHUM_SHOOTFLY_STEMBORER_EARLY_STAGE_1980S",
            "diagnosis": False,
        }
    if days_after_sowing <= 21:
        status = "EARLY_STAGE_SURVEILLANCE_WINDOW_REPORTED"
    else:
        status = "OUTSIDE_PUBLISHED_EARLY_STAGE_WINDOW"
    verified = species in allowed_species and reference is not None
    return {
        "status": "VERIFIED_PEST_OBSERVATION_REQUIRES_REFERRAL" if verified else status,
        "model_id": "YEM_SORGHUM_SHOOTFLY_STEMBORER_EARLY_STAGE_1980S",
        "crop_code": "SORGHUM",
        "region_code": region,
        "days_after_sowing": days_after_sowing,
        "surveillance_window_days": [0, 21],
        "observed_species": species,
        "field_observation_reference": reference,
        "referral_required": verified,
        "diagnosis": False,
        "limitations": [
            "The study is historical and specific to former PDR Yemen trial conditions.",
            "The first-three-week period is a surveillance window, not a diagnosis or treatment threshold.",
            "No pesticide or crop-loss recommendation is generated.",
        ],
    }
