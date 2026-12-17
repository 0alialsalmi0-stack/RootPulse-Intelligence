import pytest
import requests

from copernicus_stac import (
    CopernicusStacError,
    search_items,
    search_items_all_pages,
)


POLYGON = {
    "type": "Polygon",
    "coordinates": [[
        [48.0, 14.0],
        [48.1, 14.0],
        [48.1, 14.1],
        [48.0, 14.1],
        [48.0, 14.0],
    ]],
}


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status
        self.status_code = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if hasattr(self.response, "raise_for_status"):
            return self.response
        return FakeResponse(self.response)


def valid_item():
    return {
        "type": "Feature",
        "id": "S2A_TEST_ITEM",
        "collection": "sentinel-2-l2a",
        "bbox": [48.0, 14.0, 48.1, 14.1],
        "properties": {
            "datetime": "2025-11-02T07:15:00Z",
            "eo:cloud_cover": 12.5,
            "gsd": 10,
            "platform": "sentinel-2a",
            "constellation": "sentinel-2",
            "processing:level": "L2A",
            "instruments": ["msi"],
        },
        "assets": {
            "B04": {"href": "https://example.invalid/red.tif"},
            "B08": {"href": "https://example.invalid/nir.tif"},
        },
        "links": [
            {"rel": "self", "href": "https://example.invalid/item.json"}
        ],
    }


def test_search_sends_geometry_interval_collection_and_cloud_filter():
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [valid_item()],
        "links": [],
    })

    result = search_items(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        collection="sentinel-2-l2a",
        limit=10,
        cloud_cover_max=20,
        session=session,
    )

    url, request = session.calls[0]
    assert url == "https://stac.dataspace.copernicus.eu/v1/search"
    assert request["json"]["collections"] == ["sentinel-2-l2a"]
    assert request["json"]["intersects"] == POLYGON
    assert request["json"]["query"]["eo:cloud_cover"]["lte"] == 20
    assert result["returned_items"] == 1
    assert result["items"][0]["item_id"] == "S2A_TEST_ITEM"
    assert result["items"][0]["cloud_cover_percent"] == 12.5
    assert result["items"][0]["ground_sample_distance_m"] == 10
    assert result["items"][0]["asset_keys"] == ["B04", "B08"]
    assert result["items"][0]["assets"]["B04"]["href"] == "https://example.invalid/red.tif"
    assert result["items"][0]["assets"]["B04"]["type"] is None
    assert result["items"][0]["item_url"] == "https://example.invalid/item.json"
    assert result["has_more_results"] is False


def test_sentinel_1_search_does_not_apply_cloud_cover_filter():
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [],
        "links": [],
    })
    result = search_items(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        collection="sentinel-1-grd",
        session=session,
    )
    assert "query" not in session.calls[0][1]["json"]
    assert result["collection"] == "sentinel-1-grd"


@pytest.mark.parametrize("collection", ["", "sentinel-2-l1c", "unknown"])
def test_rejects_unsupported_collection(collection):
    with pytest.raises(ValueError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            collection=collection,
        )


@pytest.mark.parametrize("geometry", [
    None,
    {"type": "Point", "coordinates": [48.0, 14.0]},
    {"type": "Polygon", "coordinates": []},
    {
        "type": "Polygon",
        "coordinates": [[
            [181, 14], [182, 14], [182, 15], [181, 15], [181, 14]
        ]],
    },
])
def test_rejects_invalid_or_unsupported_geometry(geometry):
    with pytest.raises(ValueError):
        search_items(
            geometry,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
        )


@pytest.mark.parametrize("start,end", [
    ("2025-11-01", "2025-11-30T23:59:59Z"),
    ("2025-11-30T00:00:00Z", "2025-11-01T00:00:00Z"),
])
def test_rejects_invalid_or_timezone_naive_interval(start, end):
    with pytest.raises(ValueError):
        search_items(POLYGON, start, end)


def test_rejects_cloud_filter_for_sentinel_1():
    with pytest.raises(ValueError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            collection="sentinel-1-grd",
            cloud_cover_max=10,
        )


def test_rejects_malformed_stac_feature_collection():
    session = FakeSession({"type": "FeatureCollection", "features": [None]})
    with pytest.raises(CopernicusStacError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


def test_rejects_cloud_cover_outside_valid_range():
    item = valid_item()
    item["properties"]["eo:cloud_cover"] = 101
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


def test_exposes_pagination_without_following_untrusted_next_link():
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [],
        "links": [{"rel": "next", "href": "https://untrusted.invalid/next"}],
    })
    result = search_items(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        session=session,
    )
    assert result["has_more_results"] is True
    assert result["next_link"] == "https://untrusted.invalid/next"
    assert len(session.calls) == 1


@pytest.mark.parametrize("bbox", [
    [48.0, 14.0, 181.0, 14.1],
    [48.0, -91.0, 48.1, 14.1],
    [49.0, 14.0, 48.0, 14.1],
    [48.0, 15.0, 48.1, 14.0],
    [48.0, 14.0, 48.1, 14.1, 20.0, 10.0],
    [48.0, 14.0, float("nan"), 14.1],
])
def test_rejects_invalid_wgs84_item_bbox(bbox):
    item = valid_item()
    item["bbox"] = bbox
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


@pytest.mark.parametrize("acquired_at", [
    "not-a-date",
    "2025-11-02T07:15:00",
    "",
    None,
])
def test_rejects_invalid_or_timezone_naive_item_datetime(acquired_at):
    item = valid_item()
    item["properties"]["datetime"] = acquired_at
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


def test_normalizes_item_datetime_to_utc():
    item = valid_item()
    item["properties"]["datetime"] = "2025-11-02T10:15:00+03:00"
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    result = search_items(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        session=session,
    )
    assert result["items"][0]["acquired_at"] == "2025-11-02T07:15:00Z"


def test_rejects_item_outside_requested_datetime_interval():
    item = valid_item()
    item["properties"]["datetime"] = "2025-12-02T07:15:00Z"
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError, match="outside the requested"):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


def test_rejects_item_above_requested_cloud_cover_limit():
    item = valid_item()
    item["properties"]["eo:cloud_cover"] = 25
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError, match="above the requested"):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            cloud_cover_max=20,
            session=session,
        )


def test_rejects_response_larger_than_requested_limit():
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [valid_item(), valid_item()],
        "links": [],
    })
    with pytest.raises(CopernicusStacError, match="more STAC items"):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            limit=1,
            session=session,
        )


def test_rejects_invalid_item_geometry_when_present():
    item = valid_item()
    item["geometry"] = {
        "type": "Polygon",
        "coordinates": [[
            [181, 14], [182, 14], [182, 15], [181, 15], [181, 14]
        ]],
    }
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    with pytest.raises(CopernicusStacError, match="invalid WGS84 geometry"):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )


def test_accepts_valid_six_dimensional_wgs84_bbox():
    item = valid_item()
    item["bbox"] = [48.0, 14.0, 0.0, 48.1, 14.1, 100.0]
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [item],
        "links": [],
    })
    result = search_items(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        session=session,
    )
    assert result["items"][0]["bbox_wgs84"] == [
        48.0, 14.0, 0.0, 48.1, 14.1, 100.0
    ]



def test_search_items_all_pages_follows_only_trusted_copernicus_search_links():
    first_item = valid_item()
    second_item = valid_item()
    second_item["id"] = "S2A_SECOND_ITEM"
    second_item["properties"]["datetime"] = "2025-11-09T07:15:00Z"
    first_page = {
        "type": "FeatureCollection",
        "features": [first_item],
        "links": [{
            "rel": "next",
            "href": "https://stac.dataspace.copernicus.eu/v1/search?token=page2",
            "method": "GET",
        }],
    }
    second_page = {
        "type": "FeatureCollection",
        "features": [second_item],
        "links": [],
    }

    class PagedSession:
        def __init__(self):
            self.calls = []

        def post(self, url, **kwargs):
            self.calls.append(("POST", url))
            return FakeResponse(first_page)

        def get(self, url, **kwargs):
            self.calls.append(("GET", url))
            return FakeResponse(second_page)

    session = PagedSession()
    result = search_items_all_pages(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        session=session,
    )

    assert result["returned_items"] == 2
    assert result["page_count"] == 2
    assert result["has_more_results"] is False
    assert result["pagination_truncated"] is False
    assert [item["item_id"] for item in result["items"]] == [
        "S2A_TEST_ITEM", "S2A_SECOND_ITEM"
    ]
    assert [call[0] for call in session.calls] == ["POST", "GET"]


def test_search_items_all_pages_rejects_untrusted_pagination_before_following():
    session = FakeSession({
        "type": "FeatureCollection",
        "features": [],
        "links": [{
            "rel": "next",
            "href": "https://untrusted.invalid/next",
            "method": "GET",
        }],
    })

    with pytest.raises(CopernicusStacError, match="trusted STAC search endpoint"):
        search_items_all_pages(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )
    assert len(session.calls) == 1


def test_search_items_all_pages_reports_bounded_pagination_truncation():
    first_item = valid_item()
    second_item = valid_item()
    second_item["id"] = "S2A_SECOND_ITEM"
    second_item["properties"]["datetime"] = "2025-11-09T07:15:00Z"
    first_page = {
        "type": "FeatureCollection",
        "features": [first_item],
        "links": [{
            "rel": "next",
            "href": "https://stac.dataspace.copernicus.eu/v1/search?page=2",
            "method": "GET",
        }],
    }

    class OnePageSession:
        def post(self, url, **kwargs):
            return FakeResponse(first_page)

        def get(self, url, **kwargs):
            return FakeResponse({
                "type": "FeatureCollection",
                "features": [second_item],
                "links": [{
                    "rel": "next",
                    "href": "https://stac.dataspace.copernicus.eu/v1/search?page=3",
                    "method": "GET",
                }],
            })

    result = search_items_all_pages(
        POLYGON,
        "2025-11-01T00:00:00Z",
        "2025-11-30T23:59:59Z",
        max_pages=2,
        session=OnePageSession(),
    )
    assert result["page_count"] == 2
    assert result["returned_items"] == 2
    assert result["has_more_results"] is True
    assert result["pagination_truncated"] is True



def test_initial_stac_search_refuses_http_redirects():
    session = FakeSession(FakeResponse({}, status=302))
    with pytest.raises(CopernicusStacError, match="refusing to follow"):
        search_items(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )
    assert session.calls[0][1]["allow_redirects"] is False


def test_stac_pagination_refuses_redirects_even_from_trusted_search_host():
    first_page = {
        "type": "FeatureCollection",
        "features": [valid_item()],
        "links": [{
            "rel": "next",
            "href": "https://stac.dataspace.copernicus.eu/v1/search?page=2",
            "method": "GET",
        }],
    }

    class RedirectingSession:
        def __init__(self):
            self.calls = []

        def post(self, url, **kwargs):
            self.calls.append(("POST", kwargs))
            return FakeResponse(first_page)

        def get(self, url, **kwargs):
            self.calls.append(("GET", kwargs))
            return FakeResponse({}, status=302)

    session = RedirectingSession()
    with pytest.raises(CopernicusStacError, match="refusing to follow"):
        search_items_all_pages(
            POLYGON,
            "2025-11-01T00:00:00Z",
            "2025-11-30T23:59:59Z",
            session=session,
        )
    assert session.calls[1][1]["allow_redirects"] is False
