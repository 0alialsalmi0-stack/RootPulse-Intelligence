import json
from pathlib import Path


def load_catalog():
    path = Path(__file__).parent.parent / "yemen_agronomic_references.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_yemen_reference_catalog_keeps_sources_and_non_operational_policy():
    catalog = load_catalog()
    policy = catalog["reference_policy"]
    assert policy["national_calendar_is_not_farm_phenology"] is True
    assert policy["disease_environmental_suitability_is_not_diagnosis"] is True
    assert policy["no_numeric_threshold_without_explicit_source"] is True
    for entry in catalog["crop_calendars"] + catalog["yemen_local_cultivar_references"]:
        assert entry["source"]["url"].startswith("https://")
        assert entry["source"]["citation"]
        assert entry["evidence_class"]


def test_calendar_months_are_valid_and_versions_are_separate():
    catalog = load_catalog()
    ids = set()
    for entry in catalog["crop_calendars"]:
        assert entry["calendar_id"] not in ids
        ids.add(entry["calendar_id"])
        for field in ("planting_months", "growing_months", "harvest_months"):
            assert all(isinstance(month, int) and 1 <= month <= 12 for month in entry[field])
    assert len(ids) == len(catalog["crop_calendars"])


def test_date_palm_disease_model_is_limited_to_its_local_study_scope():
    catalog = load_catalog()
    model = next(x for x in catalog["crop_health_models"]
                 if x["model_id"] == "YEM_DATE_PALM_GRAPHIOLA_ENVIRONMENTAL_CONTEXT_2012")
    assert model["region_code"] == "YEMEN_SOUTHERN_COASTAL_PLAINS"
    assert model["status"] == "CONTEXT_ONLY_NO_CALIBRATED_THRESHOLD"
    assert "32–38" in model["limitations"][1] or "32-38" in model["limitations"][1]
    assert "infection probability" in " ".join(model["limitations"]).lower()


def test_red_palm_weevil_yemen_presence_is_not_inferred_from_ipcc_contact_page():
    catalog = load_catalog()
    model = next(x for x in catalog["crop_health_models"]
                 if x["model_id"] == "YEM_DATE_PALM_RED_PALM_WEEVIL_SURVEILLANCE")
    assert model["region_code"] == "YEMEN_STATUS_NOT_ESTABLISHED_BY_THIS_REFERENCE"
    assert "not the current distribution" in " ".join(model["limitations"])



def test_yemen_crop_health_models_are_pathogen_specific_and_cited():
    catalog = load_catalog()
    expected = {
        "YEM_DATE_PALM_GRAPHIOLA_ENVIRONMENTAL_CONTEXT_2012",
        "YEM_DATE_PALM_RPW_WADI_HADHRAMOUT_FIELD_SURVEY_2017",
        "YEM_DATE_PALM_RPW_SEASONAL_TRAP_ACTIVITY_WADI_HADHRAMOUT_2025",
        "YEM_MANGO_GUAVA_BACTROCERA_ZONATA_LAHEJ_2012",
        "YEM_COFFEE_BERRY_MOTH_SANA_A_IBB_DHAMAR_2021",
        "YEM_SORGHUM_SHOOTFLY_STEMBORER_EARLY_STAGE_1980S",
    }
    models = {item["model_id"]: item for item in catalog["crop_health_models"]}
    assert expected.issubset(models)
    for model_id in expected:
        assert models[model_id]["source"]["url"].startswith("https://")
        assert models[model_id]["limitations"]
