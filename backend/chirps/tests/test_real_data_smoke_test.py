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
    assert not _is_external_transport_outage(
        "SMAP root-zone value is outside physical range"
    )
