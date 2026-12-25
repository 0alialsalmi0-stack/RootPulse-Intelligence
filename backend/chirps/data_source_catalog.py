"""Validated registry of public agricultural data products.

The registry is a versioned product contract, not proof of live availability.
Provider data must retain its own lineage and quality flags.
"""
from __future__ import annotations

import copy
import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


CATALOG_PATH = Path(__file__).with_name("data_sources_catalog.json")
REQUIRED_SOURCE_FIELDS = {
    "id", "provider", "dataset", "domain", "variables", "coverage",
    "spatial_resolution", "temporal_resolution", "access", "license_or_terms",
    "status", "role", "limitations", "url",
}
REQUIRED_POLICY_FIELDS = {
    "free_only", "credentials_must_not_be_embedded_in_android",
    "preserve_provider_lineage", "preserve_missing_values",
    "automatic_cross_provider_substitution",
    "operational_recommendations_require_quality_gates",
    "automatic_compatible_product_failover",
    "cross_provider_substitution_requires_exact_semantic_contract",
}
ALLOWED_STATUSES = {
    "implemented", "implemented_separate_provider", "implemented_backend",
    "implemented_backend_auth_required", "implemented_backend_unvalidated",
    "implemented_initial_processing", "metadata_and_quality_gate_only",
    "candidate", "candidate_for_integration", "candidate_check_yemen_coverage",
    "candidate_api_paused", "candidate_manual_digitization",
    "candidate_country_coverage_check", "candidate_coverage_check",
    "candidate_model_evaluation", "reference_model",
}


SOURCE_STATUS_DEFINITIONS = {
    "implemented": "Provider connector is implemented; live coverage remains bounded by tested evidence.",
    "implemented_separate_provider": "Implemented as a separately identified provider; never silently merged with another provider.",
    "implemented_backend": "Backend connector/processing exists; do not infer universal live availability or field validation.",
    "implemented_backend_auth_required": "Backend connector exists but requires credentials before it can be used.",
    "implemented_backend_unvalidated": "Backend implementation exists but has not passed the required live validation.",
    "implemented_initial_processing": "Initial processing exists; coverage, completeness, or operational validation remains open.",
    "metadata_and_quality_gate_only": "Metadata discovery and/or quality gating only; full data processing is not implemented.",
    "candidate": "Research candidate; not an operational connector.",
    "candidate_for_integration": "Candidate selected for integration work; not yet an operational connector.",
    "candidate_check_yemen_coverage": "Candidate requiring explicit Yemen/Hadramout coverage verification.",
    "candidate_api_paused": "Candidate whose provider API is paused or unavailable.",
    "candidate_manual_digitization": "Candidate requiring manual digitization or structured extraction.",
    "candidate_country_coverage_check": "Candidate requiring country-level coverage verification.",
    "candidate_coverage_check": "Candidate requiring spatial/temporal coverage verification.",
    "candidate_model_evaluation": "Candidate model requiring independent performance evaluation.",
    "reference_model": "Scientific/reference model or publication; not a live data connector.",
}


class DataSourceCatalogError(ValueError):
    """Raised when the data-source registry is malformed or unsafe."""


def _require_nonempty_string(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise DataSourceCatalogError(f"{label} must be a non-empty string.")


def _validate_catalog(payload: Any) -> None:
    if not isinstance(payload, dict):
        raise DataSourceCatalogError("Data-source registry must be an object.")
    if payload.get("schema_version") != "1.0.0":
        raise DataSourceCatalogError("Unsupported data-source registry version.")
    _require_nonempty_string(payload.get("catalog_id"), "catalog_id")
    try:
        date.fromisoformat(payload.get("updated_at", ""))
    except (TypeError, ValueError) as exc:
        raise DataSourceCatalogError("updated_at must be an ISO calendar date.") from exc

    policy = payload.get("policy")
    if not isinstance(policy, dict):
        raise DataSourceCatalogError("Data-source registry policy is required.")
    missing_policy = REQUIRED_POLICY_FIELDS.difference(policy)
    if missing_policy:
        raise DataSourceCatalogError(
            f"Registry policy is missing fields: {sorted(missing_policy)}"
        )
    for key in REQUIRED_POLICY_FIELDS:
        if not isinstance(policy[key], bool):
            raise DataSourceCatalogError(f"Registry policy {key} must be boolean.")
    if policy["automatic_cross_provider_substitution"] and policy[
        "cross_provider_substitution_requires_exact_semantic_contract"
    ] is not True:
        raise DataSourceCatalogError(
            "Cross-provider substitution requires an exact semantic contract."
        )
    if policy["automatic_compatible_product_failover"] and not policy[
        "preserve_provider_lineage"
    ]:
        raise DataSourceCatalogError(
            "Compatible product failover requires provider lineage preservation."
        )

    sources = payload.get("sources")
    if not isinstance(sources, list) or not sources:
        raise DataSourceCatalogError("At least one data source is required.")

    seen_ids: set[str] = set()
    for index, source in enumerate(sources):
        label = f"Source at index {index}"
        if not isinstance(source, dict):
            raise DataSourceCatalogError(f"{label} must be an object.")
        missing = REQUIRED_SOURCE_FIELDS.difference(source)
        if missing:
            raise DataSourceCatalogError(
                f"{label} is missing fields: {sorted(missing)}"
            )
        source_id = source["id"]
        _require_nonempty_string(source_id, f"{label} id")
        if source_id in seen_ids:
            raise DataSourceCatalogError(f"Duplicate data source id: {source_id}")
        seen_ids.add(source_id)

        for field in REQUIRED_SOURCE_FIELDS - {"variables", "limitations", "url", "status"}:
            _require_nonempty_string(source[field], f"Source {source_id} {field}")
        _require_nonempty_string(source["status"], f"Source {source_id} status")
        if source["status"] not in ALLOWED_STATUSES:
            raise DataSourceCatalogError(
                f"Source {source_id} has an unsupported implementation status."
            )
        if not isinstance(source["variables"], list) or not source["variables"] or any(
            not isinstance(item, str) or not item.strip() for item in source["variables"]
        ):
            raise DataSourceCatalogError(
                f"Source {source_id} must declare non-empty string variables."
            )
        if len(source["variables"]) != len(set(source["variables"])):
            raise DataSourceCatalogError(f"Source {source_id} has duplicate variables.")
        if not isinstance(source["limitations"], list) or not source["limitations"] or any(
            not isinstance(item, str) or not item.strip() for item in source["limitations"]
        ):
            raise DataSourceCatalogError(
                f"Source {source_id} must declare non-empty string limitations."
            )
        parsed_url = urlparse(source["url"])
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise DataSourceCatalogError(
                f"Source {source_id} must use an absolute HTTPS reference URL."
            )

        failover = source.get("product_failover")
        if failover is not None:
            required_failover = {
                "primary_product", "alternate_product", "eligibility",
                "compatibility", "lineage", "restrictions",
            }
            if not isinstance(failover, dict) or required_failover.difference(failover):
                raise DataSourceCatalogError(
                    f"Source {source_id} has an incomplete product_failover contract."
                )
            for field in required_failover - {"lineage", "restrictions"}:
                _require_nonempty_string(
                    failover[field], f"Source {source_id} product_failover {field}"
                )
            lineage = failover["lineage"]
            if not isinstance(lineage, dict) or not {
                failover["primary_product"], failover["alternate_product"]
            }.issubset(lineage):
                raise DataSourceCatalogError(
                    f"Source {source_id} failover lineage must identify both products."
                )
            if any(not isinstance(v, str) or not v.strip() for v in lineage.values()):
                raise DataSourceCatalogError(
                    f"Source {source_id} failover lineage entries must be non-empty."
                )
            restrictions = failover["restrictions"]
            if not isinstance(restrictions, list) or not restrictions or any(
                not isinstance(v, str) or not v.strip() for v in restrictions
            ):
                raise DataSourceCatalogError(
                    f"Source {source_id} failover restrictions must be non-empty strings."
                )


@lru_cache(maxsize=1)
def load_data_source_catalog() -> dict[str, Any]:
    try:
        payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataSourceCatalogError(
            "Unable to load the RootPulse data-source registry."
        ) from exc
    _validate_catalog(payload)
    return payload


def list_data_sources(
    domain: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """Return deep copies so callers cannot mutate the cached registry."""
    sources = load_data_source_catalog()["sources"]
    result = []
    for source in sources:
        if domain is not None and source["domain"] != domain:
            continue
        if status is not None and source["status"] != status:
            continue
        result.append(copy.deepcopy(source))
    return result
