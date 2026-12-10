"""Structural audit of the bundled agricultural reference catalogues.

This checks schema integrity and safety flags. It does not verify the truth of
citations, local suitability, or field calibration.
"""
from __future__ import annotations

import json
import math
from pathlib import Path


def _load(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _numeric_values(value, label):
    if isinstance(value, bool):
        raise ValueError(f"{label} must not be boolean.")
    if isinstance(value, (int, float)):
        values = [float(value)]
    elif isinstance(value, dict):
        values = []
        if "value" in value:
            values.append(float(value["value"]))
        if "values" in value:
            values.extend(float(item) for item in value["values"])
        if "range" in value:
            values.extend(float(item) for item in value["range"])
        if "min" in value:
            values.append(float(value["min"]))
        if "max" in value:
            values.append(float(value["max"]))
    else:
        raise ValueError(f"{label} has an unsupported numeric representation.")
    if not values or not all(math.isfinite(item) for item in values):
        raise ValueError(f"{label} contains missing or non-finite numeric values.")
    return values


def audit_reference_catalogues(asset_directory: str | Path | None = None) -> dict:
    if asset_directory is None:
        asset_directory = (
            Path(__file__).resolve().parents[2]
            / "android" / "rootpulse" / "src" / "main" / "assets"
        )
    root = Path(asset_directory)
    crop = _load(root / "crop_reference_catalog.json")
    soil = _load(root / "soil_reference_catalog.json")
    irrigation = _load(root / "irrigation_reference_catalog.json")

    errors = []
    warnings = []

    if crop.get("operational_use_allowed") is not False:
        errors.append("Crop catalogue must remain non-operational.")
    if soil.get("operational_use_allowed") is not False:
        errors.append("Soil catalogue must remain non-operational.")
    if irrigation.get("operational_use_allowed") is not False:
        errors.append("Irrigation catalogue must remain non-operational.")

    source_ids = {
        source.get("id")
        for source in crop.get("sources", [])
        if isinstance(source, dict) and source.get("id")
    }
    crops = crop.get("crops")
    if not isinstance(crops, list) or not crops:
        errors.append("Crop catalogue has no crop records.")
        crops = []

    seen_codes = set()
    for item in crops:
        code = item.get("code")
        if not isinstance(code, str) or not code.strip() or code in seen_codes:
            errors.append(f"Missing or duplicate crop code: {code!r}")
            continue
        seen_codes.add(code)
        scenarios = item.get("management_scenarios") or []
        refs = item.get("sources")
        if not isinstance(refs, list) or not refs:
            if scenarios:
                errors.append(f"{code}: scenario-backed crop is missing source references.")
            elif all(item.get(field) is None for field in ("kc_ini", "kc_mid", "kc_end")):
                warnings.append(
                    f"{code}: local crop coefficients and source remain intentionally unresolved."
                )
            else:
                errors.append(f"{code}: source references are missing for populated crop values.")
        elif any(reference not in source_ids for reference in refs):
            errors.append(f"{code}: one or more source IDs are unresolved.")
        for field in ("kc_ini", "kc_mid", "kc_end"):
            raw = item.get(field)
            if raw is None:
                # Explicit null is permitted where a management-specific
                # scenario is required or no defensible reference exists.
                if scenarios:
                    continue
                warnings.append(f"{code}.{field}: intentionally unresolved (null).")
                continue
            try:
                values = _numeric_values(raw, f"{code}.{field}")
                if any(value < 0 or value > 2 for value in values):
                    errors.append(f"{code}.{field}: Kc value is outside [0, 2].")
            except (TypeError, ValueError, KeyError) as exc:
                errors.append(str(exc))

        if scenarios:
            scenario_ids = set()
            for scenario in scenarios:
                scenario_id = scenario.get("id")
                if not scenario_id or scenario_id in scenario_ids:
                    errors.append(f"{code}: missing or duplicate management scenario ID.")
                scenario_ids.add(scenario_id)
                if scenario.get("source_id") not in source_ids:
                    errors.append(f"{code}.{scenario_id}: unresolved source_id.")
                for field in ("kc_ini", "kc_mid", "kc_end"):
                    try:
                        values = _numeric_values(
                            scenario.get(field),
                            f"{code}.{scenario_id}.{field}",
                        )
                        if any(value < 0 or value > 2 for value in values):
                            errors.append(
                                f"{code}.{scenario_id}.{field}: Kc value is outside [0, 2]."
                            )
                    except (TypeError, ValueError, KeyError) as exc:
                        errors.append(str(exc))

        try:
            root_depth = item.get("root_depth_m")
            if root_depth is not None:
                values = _numeric_values(root_depth, f"{code}.root_depth_m")
                if any(value <= 0 or value > 5 for value in values):
                    errors.append(f"{code}: root depth is outside (0, 5] m.")
                if isinstance(root_depth, dict) and (
                    root_depth.get("min", 0) > root_depth.get("max", float("inf"))
                ):
                    errors.append(f"{code}: root-depth range is inverted.")
            else:
                warnings.append(f"{code}: effective root depth remains unknown.")
        except (TypeError, ValueError, KeyError) as exc:
            errors.append(str(exc))
        p = item.get("p_at_etc_5")
        if p is not None and (
            isinstance(p, bool) or not isinstance(p, (int, float))
            or not math.isfinite(float(p)) or not 0 <= float(p) <= 1
        ):
            errors.append(f"{code}: depletion fraction p is outside [0, 1].")
        elif p is None:
            warnings.append(f"{code}: depletion fraction p remains unknown.")

    if soil.get("policy", {}).get("no_default_field_capacity") is not True:
        errors.append("Soil catalogue must not define a default field capacity.")
    if soil.get("policy", {}).get("no_default_wilting_point") is not True:
        errors.append("Soil catalogue must not define a default wilting point.")
    required_soil_codes = {
        item.get("code")
        for item in soil.get("field_or_laboratory_required_properties", [])
        if isinstance(item, dict)
    }
    for required in ("FIELD_CAPACITY", "WILTING_POINT", "INFILTRATION_RATE"):
        if required not in required_soil_codes:
            errors.append(f"Soil catalogue is missing required field evidence: {required}.")

    policy = irrigation.get("policy", {})
    for key in (
        "no_default_application_efficiency",
        "no_default_pump_flow_rate",
        "no_default_irrigation_duration",
    ):
        if policy.get(key) is not True:
            errors.append(f"Irrigation catalogue must keep {key}=true.")
    methods = irrigation.get("irrigation_methods", [])
    for method in methods:
        if method.get("efficiency") is not None or method.get("flow_rate_m3_hour") is not None:
            warnings.append(
                f"{method.get('code')}: check that any efficiency/flow value has farm-specific evidence."
            )

    return {
        "status": "PASS_STRUCTURAL_AUDIT" if not errors else "FAIL_STRUCTURAL_AUDIT",
        "operational_use_allowed": False,
        "crop_count": len(crops),
        "crop_source_count": len(source_ids),
        "soil_required_property_count": len(required_soil_codes),
        "irrigation_method_count": len(methods),
        "errors": errors,
        "warnings": warnings,
        "scope_note": (
            "Structural checks only. This report does not verify source citations, "
            "Hadramout representativeness, field calibration, or operational suitability."
        ),
    }
