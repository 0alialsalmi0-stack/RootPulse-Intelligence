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
    if not isinstance(records, list) or not records or len(records) > 400:
        raise CropHealthScreeningError("records must contain 1 to 400 daily observations.")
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
        normalized = cultivar.casefold()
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
            referrals.append({
                "observation_type": kind,
                "observed_on": observed_on,
                "source_reference": source,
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
