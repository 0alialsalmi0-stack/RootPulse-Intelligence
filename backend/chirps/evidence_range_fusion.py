"""Conservative, context-validated fusion of scientific parameter ranges.

Evidence classes are governance tiers, not probabilities. Only candidates
matching the parameter-specific farm/crop/stage/date/soil-layer context are
eligible. The strongest tier is retained; weaker tiers never shrink its range.
"""
from __future__ import annotations

import math
from collections import defaultdict


EVIDENCE_RANK = {
    "MEASURED": 4,
    "LOCALLY_VALIDATED": 3,
    "REFERENCE_PRIOR": 2,
    "MODEL_ESTIMATE": 1,
}

PARAMETER_UNITS = {
    "et0_mm_day": "mm/day",
    "kc": "dimensionless",
    "p_at_et0_5": "dimensionless",
    "field_capacity": "m3/m3",
    "wilting_point": "m3/m3",
    "effective_root_depth_m": "m",
    "effective_soil_depth_m": "m",
    "previous_depletion_mm": "mm",
    "effective_rainfall_mm": "mm",
    "net_irrigation_applied_mm": "mm",
}

# A candidate must identify the dimensions that determine whether its evidence
# is transferable. Irrelevant dimensions are deliberately not required.
PARAMETER_CONTEXT_KEYS = {
    "et0_mm_day": ("farm_id", "valid_date"),
    "kc": ("farm_id", "crop_code", "growth_stage_code"),
    "p_at_et0_5": ("farm_id", "crop_code", "growth_stage_code"),
    "field_capacity": ("farm_id", "soil_layer_top_cm", "soil_layer_bottom_cm"),
    "wilting_point": ("farm_id", "soil_layer_top_cm", "soil_layer_bottom_cm"),
    "effective_root_depth_m": (
        "farm_id", "crop_code", "growth_stage_code",
        "soil_layer_top_cm", "soil_layer_bottom_cm"
    ),
    "effective_soil_depth_m": (
        "farm_id", "soil_layer_top_cm", "soil_layer_bottom_cm"
    ),
    "previous_depletion_mm": ("farm_id", "valid_date"),
    "effective_rainfall_mm": ("farm_id", "valid_date"),
    "net_irrigation_applied_mm": ("farm_id", "valid_date"),
}


class EvidenceFusionError(ValueError):
    """Invalid or ambiguous scientific evidence candidate."""


def _finite(value, label: str) -> float:
    if isinstance(value, bool):
        raise EvidenceFusionError(f"{label} must be numeric, not boolean.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise EvidenceFusionError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise EvidenceFusionError(f"{label} must be finite.")
    return result


def _valid_context_value(value, label: str):
    if isinstance(value, bool) or value is None:
        raise EvidenceFusionError(f"{label} must be a non-empty string or finite number.")
    if isinstance(value, str):
        if not value.strip():
            raise EvidenceFusionError(f"{label} must not be empty.")
        return value.strip()
    if isinstance(value, (int, float)):
        return _finite(value, label)
    raise EvidenceFusionError(f"{label} has an unsupported context value type.")


def fuse_parameter_ranges(evidence_records: list, *, expected_context: dict) -> dict:
    """Resolve candidate ranges after checking their scientific context.

    Each record contains parameter, unit, lower, upper, evidence_class,
    source_id and a context object. Context requirements vary by parameter:
    crop coefficients are crop/stage-specific; soil values are layer-specific;
    weather and daily water-state evidence are date-specific.
    """
    if not isinstance(evidence_records, list) or not evidence_records:
        raise EvidenceFusionError("evidence_records must be a non-empty list.")
    if not isinstance(expected_context, dict) or not expected_context:
        raise EvidenceFusionError("expected_context must be a non-empty object.")

    normalized_expected = {
        key: _valid_context_value(value, f"expected_context.{key}")
        for key, value in expected_context.items()
    }

    grouped = defaultdict(list)
    excluded = []
    for index, record in enumerate(evidence_records):
        if not isinstance(record, dict):
            raise EvidenceFusionError(f"evidence_records[{index}] must be an object.")
        parameter = record.get("parameter")
        if parameter not in PARAMETER_UNITS:
            raise EvidenceFusionError(f"Unknown or unsupported parameter at index {index}.")
        expected_unit = PARAMETER_UNITS[parameter]
        if record.get("unit") != expected_unit:
            raise EvidenceFusionError(
                f"{parameter} unit must be {expected_unit!r}; unit conversion must be explicit."
            )
        source_id = record.get("source_id")
        if not isinstance(source_id, str) or not source_id.strip():
            raise EvidenceFusionError(f"{parameter} requires a source_id.")
        evidence_class = record.get("evidence_class")
        if evidence_class not in EVIDENCE_RANK:
            raise EvidenceFusionError(
                f"{parameter} evidence_class must be one of {sorted(EVIDENCE_RANK)}."
            )
        lower = _finite(record.get("lower"), f"{parameter}.lower")
        upper = _finite(record.get("upper"), f"{parameter}.upper")
        if lower > upper:
            raise EvidenceFusionError(f"{parameter} lower bound exceeds upper bound.")

        candidate_context = record.get("context")
        if not isinstance(candidate_context, dict):
            raise EvidenceFusionError(f"{parameter}.context must be an object.")
        required_keys = PARAMETER_CONTEXT_KEYS[parameter]
        missing = [key for key in required_keys if key not in normalized_expected
                   or key not in candidate_context]
        if missing:
            excluded.append({
                "parameter": parameter,
                "source_id": source_id.strip(),
                "reason": "CONTEXT_FIELDS_MISSING",
                "missing_context_keys": sorted(missing),
            })
            continue

        normalized_candidate = {
            key: _valid_context_value(candidate_context[key],
                                      f"{parameter}.context.{key}")
            for key in required_keys
        }
        mismatched = [
            key for key in required_keys
            if normalized_candidate[key] != normalized_expected[key]
        ]
        if mismatched:
            excluded.append({
                "parameter": parameter,
                "source_id": source_id.strip(),
                "reason": "FARM_CROP_STAGE_DATE_OR_SOIL_LAYER_CONTEXT_MISMATCH",
                "mismatched_context_keys": sorted(mismatched),
            })
            continue

        grouped[parameter].append({
            "lower": lower,
            "upper": upper,
            "source_id": source_id.strip(),
            "evidence_class": evidence_class,
            "rank": EVIDENCE_RANK[evidence_class],
        })

    resolved = {}
    conflicts = []
    for parameter, candidates in grouped.items():
        highest_rank = max(candidate["rank"] for candidate in candidates)
        selected = [
            candidate for candidate in candidates
            if candidate["rank"] == highest_rank
        ]
        lower = min(candidate["lower"] for candidate in selected)
        upper = max(candidate["upper"] for candidate in selected)
        common_intersection = max(candidate["lower"] for candidate in selected) <= min(
            candidate["upper"] for candidate in selected
        )
        status = "RESOLVED_CONSERVATIVE_ENVELOPE" if common_intersection else "CONFLICTED"
        resolved[parameter] = {
            "min": lower,
            "max": upper,
            "source_ids": sorted({candidate["source_id"] for candidate in selected}),
            "evidence_class": selected[0]["evidence_class"],
            "unit": PARAMETER_UNITS[parameter],
            "status": status,
            "selected_candidate_count": len(selected),
            "lower_rank_candidate_count": len(candidates) - len(selected),
            "fusion_method": "HIGHEST_TIER_CONSERVATIVE_ENVELOPE_NO_AVERAGING",
        }
        if not common_intersection:
            conflicts.append(parameter)

    return {
        "status": (
            "CONFLICTED" if conflicts
            else "RESOLVED_WITH_GAPS" if excluded
            else "RESOLVED"
        ),
        "parameter_ranges": resolved,
        "conflicted_parameters": sorted(conflicts),
        "excluded_candidates": excluded,
        "operational_recommendation_allowed": False,
        "limitations": [
            "Evidence tiers are governance rules, not statistical probabilities.",
            "Context is checked against parameter-specific farm, crop, stage, date and soil-layer keys.",
            "The strongest tier is selected; weaker evidence never narrows its range.",
            "Same-tier ranges are combined as an envelope and are not averaged.",
            "A resolved range does not prove local validity; context and calibration remain necessary.",
            "This resolver does not resolve parameters that have no valid candidate.",
        ],
    }
