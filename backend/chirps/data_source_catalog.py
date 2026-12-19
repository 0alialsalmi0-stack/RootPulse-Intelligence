"""Validated registry of public agricultural data products.

This registry describes candidates and their limitations. It does not claim
that every listed provider has been integrated or that a product covers every
farm. Provider data must retain its own lineage and quality flags.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


CATALOG_PATH = Path(__file__).with_name("data_sources_catalog.json")
REQUIRED_SOURCE_FIELDS = {
    "id",
    "provider",
    "dataset",
    "domain",
    "variables",
    "coverage",
    "spatial_resolution",
    "temporal_resolution",
    "access",
    "license_or_terms",
    "status",
    "role",
    "limitations",
    "url",
}
ALLOWED_STATUSES = {
    "implemented",
    "implemented_separate_provider",
    "implemented_backend",
    "implemented_backend_auth_required",
    "implemented_backend_unvalidated",
    "implemented_initial_processing",
    "metadata_and_quality_gate_only",
    "candidate",
    "candidate_for_integration",
    "candidate_check_yemen_coverage",
    "candidate_api_paused",
    "candidate_manual_digitization",
    "candidate_country_coverage_check",
    "candidate_coverage_check",
    "candidate_model_evaluation",
    "reference_model",
}


class DataSourceCatalogError(ValueError):
    """Raised when the data-source registry is malformed or unsafe."""


@lru_cache(maxsize=1)
def load_data_source_catalog() -> dict[str, Any]:
    try:
        payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataSourceCatalogError(
            "Unable to load the RootPulse data-source registry."
        ) from exc

    if not isinstance(payload, dict):
        raise DataSourceCatalogError("Data-source registry must be an object.")
    if payload.get("schema_version") != "1.0.0":
        raise DataSourceCatalogError("Unsupported data-source registry version.")
    if not isinstance(payload.get("catalog_id"), str) or not payload["catalog_id"]:
        raise DataSourceCatalogError("Data-source registry identifier is required.")
    if not isinstance(payload.get("policy"), dict):
        raise DataSourceCatalogError("Data-source registry policy is required.")

    sources = payload.get("sources")
    if not isinstance(sources, list) or not sources:
        raise DataSourceCatalogError("At least one data source is required.")

    seen_ids: set[str] = set()
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise DataSourceCatalogError(f"Source at index {index} must be an object.")
        missing = REQUIRED_SOURCE_FIELDS.difference(source)
        if missing:
            raise DataSourceCatalogError(
                f"Source at index {index} is missing fields: {sorted(missing)}"
            )
        source_id = source["id"]
        if not isinstance(source_id, str) or not source_id.strip():
            raise DataSourceCatalogError(f"Source at index {index} has an invalid id.")
        if source_id in seen_ids:
            raise DataSourceCatalogError(f"Duplicate data source id: {source_id}")
        seen_ids.add(source_id)

        if source["status"] not in ALLOWED_STATUSES:
            raise DataSourceCatalogError(
                f"Source {source_id} has an unsupported implementation status."
            )
        if not isinstance(source["variables"], list) or not source["variables"]:
            raise DataSourceCatalogError(
                f"Source {source_id} must declare its variables."
            )
        if not isinstance(source["limitations"], list) or not source["limitations"]:
            raise DataSourceCatalogError(
                f"Source {source_id} must declare limitations."
            )
        if not isinstance(source["url"], str) or not source["url"].startswith("https://"):
            raise DataSourceCatalogError(
                f"Source {source_id} must use an HTTPS reference URL."
            )

    return payload


def list_data_sources(
    domain: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Return shallow copies of source records, optionally filtered."""
    sources = load_data_source_catalog()["sources"]
    result = []
    for source in sources:
        if domain is not None and source["domain"] != domain:
            continue
        if status is not None and source["status"] != status:
            continue
        result.append(dict(source))
    return result
