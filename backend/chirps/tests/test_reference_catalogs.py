from reference_catalogs import (
    get_irrigation_reference_catalog,
    get_soil_reference_catalog,
)


def test_soil_catalog_is_reference_only_and_declares_lab_requirements():
    data = get_soil_reference_catalog()
    assert data["catalog_id"] == "ROOTPULSE_HADRAMOUT_SOIL_REFERENCE"
    assert data["operational_use_allowed"] is False
    assert data["field_or_laboratory_required_properties"]


def test_irrigation_catalog_includes_hadramout_historical_source_as_non_operational():
    data = get_irrigation_reference_catalog()
    assert data["catalog_id"] == "ROOTPULSE_HADRAMOUT_IRRIGATION_REFERENCE"
    assert data["operational_use_allowed"] is False
    assert any(
        source["id"] == "HADRAMOUT_TRADITIONAL_IRRIGATION_2011"
        for source in data["sources"]
    )
    assert all(
        item["evidence_status"] == "HISTORICAL_DOCUMENTED_PRACTICE_NOT_A_RECOMMENDATION"
        for item in data["historical_observed_intervals"]
    )
