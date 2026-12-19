from pathlib import Path

from agronomic_reference_resolver import (
    load_yemen_crop_reference_catalog,
    resolve_yemen_crop_references,
)


def test_yemen_sorghum_coastal_phenology_requires_exact_scope():
    result = resolve_yemen_crop_references(
        crop_code="sorghum",
        region_code="YEMEN_COASTAL_AREAS",
        season_code="RAIN_SEASON_DEPENDENT",
        cultivar_scope="LOCAL_EARLY_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
    )
    assert result["status"] == "REFERENCE_FOUND"
    reference = result["references"][0]
    assert reference["reference_values"]["maturity_duration_days"] == [100, 120]
    assert reference["operational_threshold_allowed"] is False
    assert reference["cultivar_specific_use_allowed"] is False


def test_yemen_sorghum_reference_is_not_transferred_to_highlands():
    result = resolve_yemen_crop_references(
        crop_code="SORGHUM",
        region_code="YEMEN_HIGHLANDS",
        season_code="RAIN_SEASON_DEPENDENT",
        cultivar_scope="LOCAL_EARLY_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
    )
    assert result["status"] == "REFERENCE_FOUND"
    assert result["references"][0]["resolution_status"] == "REFERENCE_FOUND_CULTIVAR_SCOPE_NOT_MATCHED"
    assert result["references"][0]["cultivar_specific_use_allowed"] is False
    assert result["operational_thresholds_available"] is False


def test_world_bank_seasonal_suitability_is_not_winter_wheat_stress_threshold():
    result = resolve_yemen_crop_references(
        crop_code="WHEAT",
        region_code="YEMEN_NATIONAL_BROAD_SUITABILITY",
        season_code="WINTER_WHEAT",
        cultivar_scope="NOT_RESOLVED_IN_SOURCE",
    )
    assert result["status"] == "NOT_ASSESSED_NO_SCOPE_MATCH"
    assert result["operational_thresholds_available"] is False


def test_catalog_is_cited_and_has_no_operational_rules():
    catalog = load_yemen_crop_reference_catalog()
    assert catalog["policy"]["active_operational_rules"] == []
    for group in (
        "seasonal_land_suitability_references",
        "local_phenology_references",
        "perennial_crop_management_references",
    ):
        for reference in catalog[group]:
            assert reference["source"]["url"].startswith("https://")
            assert reference["source"].get("title")



def test_yemen_crop_reference_is_not_transferred_to_an_unstudied_region():
    result = resolve_yemen_crop_references(
        crop_code="SORGHUM",
        region_code="YEMEN_SOUTHERN_HIGHLANDS",
        season_code="RAIN_SEASON_DEPENDENT",
        cultivar_scope="LOCAL_EARLY_MATURING_POPULATIONS_NOT_NAMED_GENETIC_CULTIVARS",
    )
    assert result["status"] == "NOT_ASSESSED_NO_SCOPE_MATCH"
    assert any(
        item["reason"] == "REGION_OR_SEASON_MISMATCH"
        for item in result["rejected_scope_candidates"]
    )
