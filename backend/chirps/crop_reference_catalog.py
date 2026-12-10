"""Read and validate the versioned FAO-56 crop reference catalogue."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


CATALOG_PATH = (
    Path(__file__).resolve().parents[2]
    / "android"
    / "rootpulse"
    / "src"
    / "main"
    / "assets"
    / "crop_reference_catalog.json"
)
VALID_STAGES = {"INITIAL", "DEVELOPMENT", "MID_SEASON", "LATE_SEASON"}


class CropReferenceError(ValueError):
    """Raised when crop or management context is not supported by the catalogue."""


@lru_cache(maxsize=1)
def load_crop_catalog() -> dict:
    try:
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CropReferenceError("The versioned crop reference catalogue is unavailable or invalid.") from exc
    if not isinstance(catalog.get("crops"), list):
        raise CropReferenceError("Crop catalogue does not contain a crops list.")
    return catalog


def validate_crop_context(
    crop_code: str,
    growth_stage_code: str,
    management_scenario_id: str = "",
    management_context: dict | None = None,
) -> dict:
    if not isinstance(crop_code, str) or not crop_code.strip():
        raise CropReferenceError("crop_code is required.")
    code = crop_code.strip().upper()
    if not isinstance(growth_stage_code, str) or growth_stage_code.strip().upper() not in VALID_STAGES:
        raise CropReferenceError("growth_stage_code must be INITIAL, DEVELOPMENT, MID_SEASON or LATE_SEASON.")

    catalog = load_crop_catalog()
    crop = next((item for item in catalog["crops"] if item.get("code") == code), None)
    if crop is None:
        raise CropReferenceError(f"Crop code {code} is not present in the versioned reference catalogue.")

    scenarios = crop.get("management_scenarios") or []
    selected = None
    if scenarios:
        if not management_scenario_id:
            raise CropReferenceError("This crop requires an explicit management_scenario_id.")
        selected = next(
            (item for item in scenarios if item.get("id") == management_scenario_id),
            None,
        )
        if selected is None:
            raise CropReferenceError("The management scenario does not match the selected crop.")
        context = management_context or {}
        for key in ("plant_age_years", "ground_cover_fraction", "crop_height_m", "plant_density_per_ha"):
            bounds = selected.get(key)
            if bounds is None:
                continue
            if not isinstance(bounds, dict):
                continue
            value = context.get(key)
            if value is None:
                raise CropReferenceError(f"management_context.{key} is required for this scenario.")
            try:
                number = float(value)
                minimum = float(bounds.get("min", number))
                maximum = float(bounds.get("max", number))
            except (TypeError, ValueError) as exc:
                raise CropReferenceError(f"management_context.{key} must be numeric.") from exc
            if not minimum <= number <= maximum:
                raise CropReferenceError(
                    f"management_context.{key} is outside the selected scenario range."
                )
    elif management_scenario_id:
        raise CropReferenceError("This crop has no management scenarios; omit management_scenario_id.")

    return {
        "catalog_id": catalog.get("catalog_id"),
        "catalog_version": catalog.get("schema_version"),
        "catalog_status": catalog.get("status"),
        "crop_code": code,
        "name_ar": crop.get("name_ar"),
        "name_en": crop.get("name_en"),
        "growth_stage_code": growth_stage_code.strip().upper(),
        "management_scenario_id": selected.get("id") if selected else None,
        "management_scenario_label": selected.get("label") if selected else None,
        "reference_only": True,
        "locally_calibrated": False,
        "sources": crop.get("sources", []),
        "note": crop.get("notes", ""),
    }


def list_crop_references() -> dict:
    catalog = load_crop_catalog()
    return {
        "catalog_id": catalog.get("catalog_id"),
        "schema_version": catalog.get("schema_version"),
        "region": catalog.get("region"),
        "status": catalog.get("status"),
        "operational_use_allowed": catalog.get("operational_use_allowed", False),
        "sources": catalog.get("sources", []),
        "crops": [
            {
                "code": crop.get("code"),
                "name_ar": crop.get("name_ar"),
                "name_en": crop.get("name_en"),
                "kc_ini": crop.get("kc_ini"),
                "kc_mid": crop.get("kc_mid"),
                "kc_end": crop.get("kc_end"),
                "root_depth_m": crop.get("root_depth_m"),
                "p_at_etc_5": crop.get("p_at_etc_5"),
                "management_scenarios": crop.get("management_scenarios", []),
                "stage_durations_days": crop.get("stage_durations_days"),
                "sources": crop.get("sources", []),
                "notes": crop.get("notes", ""),
            }
            for crop in catalog["crops"]
        ],
    }
