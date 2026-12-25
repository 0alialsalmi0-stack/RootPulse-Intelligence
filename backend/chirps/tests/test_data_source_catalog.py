import json

import pytest

from data_source_catalog import (
    DataSourceCatalogError,
    list_data_sources,
    load_data_source_catalog,
)


def test_registry_has_unique_sources_and_explicit_limits():
    catalog = load_data_source_catalog()
    sources = catalog["sources"]

    ids = [source["id"] for source in sources]
    assert len(ids) == len(set(ids))
    assert catalog["policy"]["free_only"] is True
    assert catalog["policy"]["preserve_provider_lineage"] is True
    assert catalog["policy"]["automatic_cross_provider_substitution"] is False
    assert catalog["policy"]["automatic_compatible_product_failover"] is True
    assert catalog["policy"]["cross_provider_substitution_requires_exact_semantic_contract"] is True

    for source in sources:
        assert source["variables"]
        assert source["limitations"]
        assert source["url"].startswith("https://")
        assert source["status"]


def test_wapor_level_one_connector_is_implemented_but_not_field_validated():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "fao_wapor_v3_l1"
    )

    assert source["status"] == "implemented_initial_processing"
    assert "relative_soil_moisture" in source["variables"]
    assert any(
        "not a direct volumetric root-zone measurement" in limitation
        for limitation in source["limitations"]
    )


def test_soilgrids_registry_exposes_wcs_integration_and_paused_rest_api():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "soilgrids_v2"
    )

    assert source["status"] == "implemented_backend"
    assert "volumetric_water_content_at_33_kpa" in source["variables"]
    assert "volumetric_water_content_at_1500_kpa" in source["variables"]
    assert "WCS" in source["access"]
    assert any("REST API v2 is paused" in limitation for limitation in source["limitations"])


def test_ifs_historical_forecast_is_registered_as_separate_non_operational_model_evidence():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "open_meteo_ecmwf_ifs_historical_forecast"
    )

    assert source["status"] == "implemented_backend"
    assert source["domain"] == "weather"
    assert "2022-11-07" in source["coverage"]
    assert "44 km" in source["spatial_resolution"]
    assert "not reanalysis" in " ".join(source["limitations"]).lower()
    assert any("never averaged with ERA5" in limitation for limitation in source["limitations"])
    assert "not used to extend root-zone state" in source["role"]


def test_nasa_smap_native_connector_and_nasa_usda_candidate_are_distinguished():
    sources = {item["id"]: item for item in list_data_sources()}
    smap = sources["nasa_smap_l4_soil_moisture"]
    nasa_usda = sources["nasa_usda_global_soil_moisture"]

    assert smap["status"] == "implemented_backend_auth_required"
    assert smap["domain"] == "soil_moisture"
    assert "root_zone_soil_moisture" in smap["variables"]
    assert any("9 km" in limitation for limitation in smap["limitations"])
    assert nasa_usda["status"] == "candidate"
    assert "soil_moisture_profile_percent" in nasa_usda["variables"]
    assert any("not be counted as statistically independent" in limitation for limitation in nasa_usda["limitations"])


def test_domain_and_status_filters_are_exact():
    soil_sources = list_data_sources(domain="soil_moisture")
    assert soil_sources
    assert all(item["domain"] == "soil_moisture" for item in soil_sources)

    candidates = list_data_sources(status="candidate")
    assert candidates
    assert all(item["status"] == "candidate" for item in candidates)


def test_api_exposes_registry_without_provider_credentials(monkeypatch):
    from fastapi.testclient import TestClient
    import api

    monkeypatch.delenv("ROOTPULSE_API_TOKEN", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ROOTPULSE_ALLOW_UNAUTHENTICATED_DEV", raising=False)

    response = TestClient(api.app).get("/v1/data-sources")

    assert response.status_code == 200
    body = response.json()
    assert body["source_count"] >= 15
    assert body["policy"]["automatic_cross_provider_substitution"] is False
    assert body["policy"]["automatic_compatible_product_failover"] is True
    assert body["schema_version"] == "1.0.0"
    assert body["updated_at"]
    assert "implemented_backend_auth_required" in body["status_definitions"]
    assert any(item["id"] == "fao_wapor_v3_l1" for item in body["sources"])
    assert all("api_key" not in json.dumps(item).lower() for item in body["sources"])


def test_catalog_loader_rejects_missing_registry_fields(monkeypatch, tmp_path):
    import data_source_catalog as catalog_module

    malformed = {
        "schema_version": "1.0.0",
        "catalog_id": "BROKEN",
        "policy": {},
        "sources": [{
            "id": "missing-fields",
            "status": "candidate",
        }],
    }
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(malformed), encoding="utf-8")
    monkeypatch.setattr(catalog_module, "CATALOG_PATH", path)
    catalog_module.load_data_source_catalog.cache_clear()

    with pytest.raises(DataSourceCatalogError):
        catalog_module.load_data_source_catalog()

    catalog_module.load_data_source_catalog.cache_clear()


def test_chirps_product_failover_contract_preserves_distinct_daily_lineage():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "chirps_v3"
    )
    contract = source["product_failover"]

    assert contract["primary_product"] == "rnl"
    assert contract["alternate_product"] == "sat"
    assert "1998-01-01" in contract["eligibility"]
    assert "daily allocation algorithm is explicitly different" in contract["compatibility"]
    assert "ERA5" in contract["lineage"]["rnl"]
    assert "IMERG Late V07" in contract["lineage"]["sat"]
    assert any("Never average" in item for item in contract["restrictions"])


def test_nasa_power_daily_connector_is_registered_as_independent_model_evidence():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "nasa_power_daily"
    )
    assert source["status"] == "implemented_backend"
    assert source["domain"] == "weather"
    assert "ET0" not in source["variables"]
    assert any("not an in-field weather-station" in item for item in source["limitations"])
    assert any("does not provide the ET0" in item for item in source["limitations"])


def test_nasa_power_smap_daily_and_gpm_imerg_are_registered_with_access_limits():
    sources = {item["id"]: item for item in list_data_sources()}
    power_smap = sources["nasa_power_smap_l4_daily"]
    imerg = sources["gpm_imerg"]

    assert power_smap["status"] == "implemented_backend_unvalidated"
    assert "root_zone_soil_moisture" in power_smap["variables"]
    assert "no API key or Earthdata account" in power_smap["access"]
    assert imerg["status"] == "implemented_backend_auth_required"
    assert "NASA Earthdata" in imerg["access"]
    assert any("multi-month" in item for item in imerg["limitations"])


def test_copernicus_swi_connector_is_registered_as_index_not_rootzone_moisture():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "copernicus_swi_1km"
    )
    assert source["status"] == "implemented_backend_auth_required"
    assert "Sentinel Hub" in source["access"]
    assert any("not volumetric water content" in item for item in source["limitations"])
    assert any("temporal response" in item for item in source["limitations"])


def test_nasa_srtm_is_registered_as_open_terrain_candidate_not_live_connector():
    source = next(
        item for item in list_data_sources()
        if item["id"] == "nasa_srtm_gl1_v003"
    )
    assert source["status"] == "implemented_backend_unvalidated"
    assert source["domain"] == "terrain"
    assert "elevation" in source["variables"]
    assert any("CMR tile discovery" in item for item in source["limitations"])
    assert any("cannot predict flash floods" in item for item in source["limitations"])



def test_catalog_loader_rejects_invalid_policy_types_and_date(monkeypatch, tmp_path):
    import data_source_catalog as catalog_module

    original = json.loads(catalog_module.CATALOG_PATH.read_text(encoding="utf-8"))
    original["policy"]["preserve_missing_values"] = "true"
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(catalog_module, "CATALOG_PATH", path)
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="must be boolean"):
        catalog_module.load_data_source_catalog()

    original["policy"]["preserve_missing_values"] = True
    original["updated_at"] = "2026-99-99"
    path.write_text(json.dumps(original), encoding="utf-8")
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="ISO calendar date"):
        catalog_module.load_data_source_catalog()
    catalog_module.load_data_source_catalog.cache_clear()


def test_catalog_loader_rejects_invalid_source_types_and_unsafe_urls(monkeypatch, tmp_path):
    import data_source_catalog as catalog_module

    original = json.loads(catalog_module.CATALOG_PATH.read_text(encoding="utf-8"))
    original["sources"][0]["variables"] = "ET0"
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(catalog_module, "CATALOG_PATH", path)
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="variables"):
        catalog_module.load_data_source_catalog()

    original["sources"][0]["variables"] = ["ET0"]
    original["sources"][0]["url"] = "http://example.com"
    path.write_text(json.dumps(original), encoding="utf-8")
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="HTTPS"):
        catalog_module.load_data_source_catalog()
    catalog_module.load_data_source_catalog.cache_clear()


def test_catalog_failover_contract_requires_both_lineages(monkeypatch, tmp_path):
    import data_source_catalog as catalog_module

    original = json.loads(catalog_module.CATALOG_PATH.read_text(encoding="utf-8"))
    chirps = next(item for item in original["sources"] if item["id"] == "chirps_v3")
    chirps["product_failover"]["lineage"].pop("sat")
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(catalog_module, "CATALOG_PATH", path)
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="lineage"):
        catalog_module.load_data_source_catalog()
    catalog_module.load_data_source_catalog.cache_clear()


def test_list_data_sources_returns_deep_copies_not_cached_mutable_objects():
    first = list_data_sources()
    original_limitations = list_data_sources()[0]["limitations"]
    first[0]["limitations"].append("caller mutation")
    first[0]["variables"].append("invented_variable")

    second = list_data_sources()
    assert "caller mutation" not in second[0]["limitations"]
    assert "invented_variable" not in second[0]["variables"]
    assert second[0]["limitations"] == original_limitations



def test_catalog_loader_rejects_non_string_source_status(monkeypatch, tmp_path):
    import data_source_catalog as catalog_module

    original = json.loads(catalog_module.CATALOG_PATH.read_text(encoding="utf-8"))
    original["sources"][0]["status"] = ["implemented"]
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(catalog_module, "CATALOG_PATH", path)
    catalog_module.load_data_source_catalog.cache_clear()
    with pytest.raises(DataSourceCatalogError, match="status must be a non-empty string"):
        catalog_module.load_data_source_catalog()
    catalog_module.load_data_source_catalog.cache_clear()
