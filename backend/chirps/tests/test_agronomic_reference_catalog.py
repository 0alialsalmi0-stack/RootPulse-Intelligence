import json
import math
from pathlib import Path


CATALOG_PATH = (
    Path(__file__).resolve().parents[3]
    / "android"
    / "rootpulse"
    / "src"
    / "main"
    / "assets"
    / "crop_reference_catalog.json"
)


def _parameter_numbers(value):
    if value is None:
        return []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    if isinstance(value, list):
        return [
            float(item)
            for item in value
            if isinstance(item, (int, float)) and not isinstance(item, bool)
        ]
    if isinstance(value, dict):
        result = []
        if isinstance(value.get("value"), (int, float)):
            result.append(float(value["value"]))
        if isinstance(value.get("range"), list):
            result.extend(float(x) for x in value["range"])
        if isinstance(value.get("values"), list):
            result.extend(float(x) for x in value["values"])
        if "min" in value and "max" in value:
            result.extend([float(value["min"]), float(value["max"])])
        return result
    raise AssertionError(f"Unsupported reference parameter: {value!r}")


def test_crop_catalog_is_valid_and_explicitly_non_operational():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.1.0"
    assert data["catalog_id"] == "ROOTPULSE_FAO56_REV1_2025_REFERENCE"
    assert data["operational_use_allowed"] is False
    assert data["status"] == "REFERENCE_ONLY_NOT_LOCALLY_CALIBRATED"
    assert len(data["crops"]) == 21


def test_all_crop_source_references_resolve():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    source_ids = {source["id"] for source in data["sources"]}
    assert "FAO56_REV1_2025" in source_ids

    crop_codes = set()
    for crop in data["crops"]:
        assert crop["code"] not in crop_codes
        crop_codes.add(crop["code"])
        for source_id in crop.get("sources", []):
            assert source_id in source_ids
        for scenario in crop.get("management_scenarios", []):
            assert scenario["source_id"] in source_ids


def test_all_numeric_crop_parameters_are_finite_and_in_physical_ranges():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    for crop in data["crops"]:
        for field in ("kc_ini", "kc_mid", "kc_end", "p_at_etc_5", "crop_height_m"):
            for number in _parameter_numbers(crop.get(field)):
                assert math.isfinite(number)
                if field.startswith("kc_"):
                    assert 0 <= number <= 2.5
                if field == "p_at_etc_5":
                    assert 0.1 <= number <= 0.8
                if field == "crop_height_m":
                    assert number >= 0

        root_depth = crop.get("root_depth_m")
        if root_depth is not None:
            assert 0 < root_depth["min"] <= root_depth["max"] <= 20

        for scenario in crop.get("management_scenarios", []):
            assert scenario["id"]
            assert scenario["conditions"]
            assert scenario["source_id"]
            for field in ("kc_ini", "kc_mid", "kc_end"):
                values = _parameter_numbers(scenario.get(field))
                assert values
                assert all(math.isfinite(v) and 0 <= v <= 2.5 for v in values)
            cover = scenario.get("ground_cover_fraction")
            if cover is not None:
                assert 0 <= cover["min"] <= cover["max"] <= 1


def test_known_fao56_revised_2025_values_are_recorded():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    crops = {crop["code"]: crop for crop in data["crops"]}

    assert crops["MAIZE_GRAIN"]["kc_mid"]["value"] == 1.20
    assert crops["MAIZE_GRAIN"]["p_at_etc_5"] == 0.50
    assert crops["SORGHUM_GRAIN"]["kc_mid"]["value"] == 1.05
    assert crops["WHEAT_SPRING"]["kc_mid"]["value"] == 1.15
    assert crops["SESAME"]["kc_mid"]["value"] == 1.05
    assert crops["POTATO"]["p_at_etc_5"] == 0.40
    assert crops["GARLIC"]["kc_mid"]["value"] == 1.05
    assert crops["WATERMELON"]["kc_mid"]["value"] == 1.05


def test_orchard_coefficients_are_scenarios_not_single_defaults():
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    crops = {crop["code"]: crop for crop in data["crops"]}

    for code in (
        "DATE_PALM",
        "COCONUT",
        "MANGO",
        "PAPAYA",
        "LEMON",
        "POMEGRANATE",
        "GUAVA",
    ):
        crop = crops[code]
        assert crop["kc_ini"] is None
        assert crop["kc_mid"] is None
        assert crop["kc_end"] is None
        assert len(crop["management_scenarios"]) >= 3

    for code in ("SIDR", "SAMAR", "QARADH"):
        assert crops[code]["kc_ini"] is None
        assert crops[code]["kc_mid"] is None
        assert crops[code]["kc_end"] is None
