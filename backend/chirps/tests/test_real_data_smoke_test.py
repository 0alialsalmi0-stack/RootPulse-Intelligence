from real_data_smoke_test import _is_external_transport_outage


def test_transient_remote_provider_connection_failures_are_classified_as_degraded():
    assert _is_external_transport_outage(
        "RasterioIOError: CURL error: Failed to connect to data.chc.ucsb.edu port 443"
    )
    assert _is_external_transport_outage(
        "HTTP response code: 503 Service Unavailable"
    )
    assert _is_external_transport_outage(
        "Temporary failure in name resolution"
    )


def test_data_validation_and_authentication_failures_are_not_misclassified_as_outages():
    assert not _is_external_transport_outage(
        "CHIRPS dataset version 3.1 was returned instead of 3.0"
    )
    assert not _is_external_transport_outage(
        "HTTP response code: 403 Forbidden"
    )
    assert _is_external_transport_outage(
        "Source host data.chc.ucsb.edu. RasterioIOError: HTTP response code: 403"
    )
    assert not _is_external_transport_outage(
        "SMAP root-zone value is outside physical range"
    )



def test_json_safe_converts_geospatial_and_unknown_library_objects():
    from real_data_smoke_test import _json_safe

    class GeoValue:
        __geo_interface__ = {"type": "Point", "coordinates": [1.0, 2.0]}

    class ProviderReference:
        def __str__(self):
            return "provider-reference"

    normalized = _json_safe({
        "geometry": GeoValue(),
        "provider": ProviderReference(),
        "finite": 2.5,
        "non_finite": float("nan"),
    })
    assert normalized["geometry"] == {
        "type": "Point",
        "coordinates": [1.0, 2.0],
    }
    assert normalized["provider"]["__type__"].endswith(".ProviderReference")
    assert normalized["provider"]["representation"] == "provider-reference"
    assert normalized["finite"] == 2.5
    assert normalized["non_finite"] is None


def test_json_safe_preserves_nested_arrays_and_dates():
    from datetime import date
    from real_data_smoke_test import _json_safe

    assert _json_safe({
        "records": (1, 2.0),
        "date": date(2025, 9, 30),
    }) == {
        "records": [1, 2.0],
        "date": "2025-09-30",
    }



def test_public_chirps_archive_http_403_is_classified_as_external_unavailability():
    assert _is_external_transport_outage(
        "Source host data.chc.ucsb.edu. RasterioIOError: HTTP response code: 403"
    )


def test_scientific_or_payload_validation_errors_are_not_external_outages():
    assert not _is_external_transport_outage(
        "AssertionError: CHIRPS v3 daily lineage was not preserved"
    )
