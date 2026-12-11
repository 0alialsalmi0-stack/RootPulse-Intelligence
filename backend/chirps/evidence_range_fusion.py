"""Conservative fusion of competing scientific parameter ranges.

Only candidates for the same physical parameter, unit and farm context are
compared. The strongest evidence tier is retained; weaker tiers never shrink
its range. Same-tier evidence is combined as a conservative envelope, not an
average. Disjoint same-tier intervals are flagged as a conflict.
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


def fuse_parameter_ranges(evidence_records: list) -> dict:
    """Resolve candidate ranges without averaging unlike evidence.

    Each record contains parameter, unit, lower, upper, evidence_class,
    source_id and context_match. Context-mismatched candidates are retained
    in the audit output but excluded from the resolved range.
    """
    if not isinstance(evidence_records, list) or not evidence_records:
        raise EvidenceFusionError("evidence_records must be a non-empty list.")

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
        if record.get("context_match") is not True:
            excluded.append({
                "parameter": parameter,
                "source_id": source_id,
                "reason": "FARM_CROP_STAGE_OR_DEPTH_CONTEXT_NOT_MATCHED",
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
        overlap = max(candidate["lower"] for candidate in selected) <= min(
            candidate["upper"] for candidate in selected
        )
        status = "RESOLVED_CONSERVATIVE_ENVELOPE" if overlap else "CONFLICTED"
        result = {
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
        resolved[parameter] = result
        if not overlap:
            conflicts.append(parameter)

    return {
        "status": "CONFLICTED" if conflicts else "RESOLVED_WITH_GAPS" if excluded else "RESOLVED",
        "parameter_ranges": resolved,
        "conflicted_parameters": sorted(conflicts),
        "excluded_candidates": excluded,
        "operational_recommendation_allowed": False,
        "limitations": [
            "Evidence tiers are governance rules, not statistical probabilities.",
            "The strongest tier is selected; weaker evidence never narrows its range.",
            "Same-tier ranges are combined as an envelope and are not averaged.",
            "A resolved range does not prove local validity; context and calibration remain necessary.",
            "This resolver does not resolve parameters that have no valid candidate.",
        ],
    }
