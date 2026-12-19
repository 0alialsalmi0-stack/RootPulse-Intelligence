"""Strict resolver for Yemen crop-specific reference values.

Reference values are returned with their exact evidence scope. This resolver
never promotes suitability or observed-practice ranges to operational stress
thresholds, irrigation recommendations or cultivar-specific rules.
"""
from __future__ import annotations

import json
from pathlib import Path


class AgronomicReferenceResolutionError(ValueError):
    """Raised when a crop reference request is malformed."""


CATALOG_PATH = Path(__file__).with_name("yemen_crop_thresholds_catalog.json")


def load_yemen_crop_reference_catalog(path: str | Path = CATALOG_PATH) -> dict:
    try:
        catalog = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AgronomicReferenceResolutionError("Yemen crop reference catalog cannot be loaded.") from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get("policy"), dict):
        raise AgronomicReferenceResolutionError("Yemen crop reference catalog has an invalid schema.")
    return catalog


def resolve_yemen_crop_references(
    *,
    crop_code: str,
    region_code: str,
    season_code: str,
    cultivar_scope: str | None = None,
    catalog: dict | None = None,
) -> dict:
    """Return references only when crop, region, season and cultivar scope match."""
    for value, name in (
        (crop_code, "crop_code"),
        (region_code, "region_code"),
        (season_code, "season_code"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise AgronomicReferenceResolutionError(f"{name} must be a non-empty string.")
    crop = crop_code.strip().upper()
    region = region_code.strip().upper()
    season = season_code.strip().upper()
    cultivar = cultivar_scope.strip().upper() if isinstance(cultivar_scope, str) and cultivar_scope.strip() else None
    catalog = catalog or load_yemen_crop_reference_catalog()
    references = (
        catalog.get("seasonal_land_suitability_references", [])
        + catalog.get("local_phenology_references", [])
        + catalog.get("perennial_crop_management_references", [])
    )
    matched = []
    rejected_scope = []
    for item in references:
        if item.get("crop_code") != crop:
            continue
        if item.get("region_code") != region or item.get("season_code") != season:
            rejected_scope.append({
                "reference_id": item.get("reference_id"),
                "reason": "REGION_OR_SEASON_MISMATCH",
                "reference_region": item.get("region_code"),
                "reference_season": item.get("season_code"),
            })
            continue
        required_cultivar_scope = item.get("cultivar_scope")
        if required_cultivar_scope != cultivar:
            matched.append({
                **item,
                "resolution_status": "REFERENCE_FOUND_CULTIVAR_SCOPE_NOT_MATCHED",
                "cultivar_specific_use_allowed": False,
                "operational_threshold_allowed": False,
            })
            continue
        matched.append({
            **item,
            "resolution_status": "REFERENCE_SCOPE_MATCHED",
            "cultivar_specific_use_allowed": required_cultivar_scope not in {
                "NOT_RESOLVED_IN_SOURCE",
                "MULTIPLE_LOCAL_NAMES_NOT_GENETICALLY_RESOLVED",
                "LOCAL_EARLY_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
                "LOCAL_LATE_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
            },
            "operational_threshold_allowed": False,
        })
    return {
        "status": "REFERENCE_FOUND" if matched else "NOT_ASSESSED_NO_SCOPE_MATCH",
        "request": {
            "crop_code": crop,
            "region_code": region,
            "season_code": season,
            "cultivar_scope": cultivar,
        },
        "references": matched,
        "rejected_scope_candidates": rejected_scope,
        "operational_thresholds_available": False,
        "policy": catalog["policy"],
        "limitations": [
            "The catalog currently contains literature references and seasonal suitability/phenology context, not locally validated daily stress thresholds.",
            "A scope match does not establish cultivar-specific calibration or authorize irrigation, disease or emergency warnings.",
            "Missing cultivar, region or season evidence remains NOT_ASSESSED; no nearby region or cultivar is substituted.",
        ],
    }
