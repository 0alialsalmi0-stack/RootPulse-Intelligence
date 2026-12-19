"""Copernicus Data Space STAC catalogue client for RootPulse.

This module discovers satellite acquisitions and preserves their STAC lineage.
It does not download imagery, calculate vegetation indices, or infer crop water
status. Those operations require separate, explicitly validated processing.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

import requests

from provider_resilience import request_with_retries
from shapely.geometry import shape


STAC_SEARCH_URL = "https://stac.dataspace.copernicus.eu/v1/search"
ALLOWED_COLLECTIONS = {
    "sentinel-2-l2a",
    "sentinel-1-grd",
}
CONNECT_TIMEOUT_SECONDS = 15
READ_TIMEOUT_SECONDS = 60
MAX_ITEMS_HARD_LIMIT = 50


class CopernicusStacError(RuntimeError):
    """Raised when the Copernicus STAC catalogue cannot return valid results."""


def _parse_datetime(value: str, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required as an ISO-8601 datetime.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid ISO-8601 datetime.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _validate_geometry(geometry: dict) -> dict:
    if not isinstance(geometry, dict):
        raise ValueError("intersects must be a GeoJSON Polygon or MultiPolygon.")
    if geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("Only GeoJSON Polygon and MultiPolygon are supported.")
    try:
        parsed = shape(geometry)
    except Exception as exc:
        raise ValueError("Invalid GeoJSON geometry.") from exc
    if parsed.is_empty or not parsed.is_valid or parsed.area <= 0:
        raise ValueError("GeoJSON geometry must be non-empty, valid, and have area.")
    min_x, min_y, max_x, max_y = parsed.bounds
    if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
        raise ValueError("GeoJSON coordinates must use WGS84 longitude/latitude.")
    return geometry


def _optional_finite_number(value, name, minimum=None, maximum=None):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CopernicusStacError(f"STAC item has invalid {name}.") from exc
    if not math.isfinite(number):
        raise CopernicusStacError(f"STAC item has non-finite {name}.")
    if minimum is not None and number < minimum:
        raise CopernicusStacError(f"STAC item has out-of-range {name}.")
    if maximum is not None and number > maximum:
        raise CopernicusStacError(f"STAC item has out-of-range {name}.")
    return number


def _normalize_item(item: dict, requested_collection: str) -> dict:
    if not isinstance(item, dict):
        raise CopernicusStacError("Copernicus returned a malformed STAC item.")
    item_id = item.get("id")
    collection = item.get("collection")
    properties = item.get("properties")
    assets = item.get("assets")
    if not isinstance(item_id, str) or not item_id.strip():
        raise CopernicusStacError("STAC item is missing its identifier.")
    if collection != requested_collection:
        raise CopernicusStacError("STAC item collection does not match the request.")
    if not isinstance(properties, dict) or not isinstance(assets, dict):
        raise CopernicusStacError("STAC item is missing properties or assets.")
    acquired = properties.get("datetime")
    try:
        acquired_dt = _parse_datetime(acquired, "STAC item datetime")
    except ValueError as exc:
        raise CopernicusStacError(str(exc)) from exc

    geometry = item.get("geometry")
    if geometry is not None:
        try:
            _validate_geometry(geometry)
        except ValueError as exc:
            raise CopernicusStacError("STAC item has invalid WGS84 geometry.") from exc

    cloud_cover = _optional_finite_number(
        properties.get("eo:cloud_cover"),
        "eo:cloud_cover",
        0,
        100,
    )
    gsd = _optional_finite_number(properties.get("gsd"), "gsd", 0)
    bbox = item.get("bbox")
    if bbox is not None:
        if not isinstance(bbox, list) or len(bbox) not in (4, 6):
            raise CopernicusStacError("STAC item has invalid bbox.")
        try:
            bbox = [float(value) for value in bbox]
        except (TypeError, ValueError) as exc:
            raise CopernicusStacError("STAC item has invalid bbox.") from exc
        if not all(math.isfinite(value) for value in bbox):
            raise CopernicusStacError("STAC item bbox contains non-finite values.")
        if len(bbox) == 4:
            west, south, east, north = bbox
        else:
            west, south, min_z, east, north, max_z = bbox
            if min_z > max_z:
                raise CopernicusStacError("STAC item bbox vertical bounds are reversed.")
        if (
            west < -180 or west > 180 or east < -180 or east > 180
            or south < -90 or south > 90 or north < -90 or north > 90
            or west > east or south > north
        ):
            raise CopernicusStacError(
                "STAC item bbox must be ordered within WGS84 longitude/latitude bounds."
            )

    self_link = None
    links = item.get("links", [])
    if isinstance(links, list):
        for link in links:
            if isinstance(link, dict) and link.get("rel") == "self":
                self_link = link.get("href")
                break

    return {
        "item_id": item_id,
        "collection": collection,
        "acquired_at": acquired_dt.isoformat().replace("+00:00", "Z"),
        "cloud_cover_percent": cloud_cover,
        "ground_sample_distance_m": gsd,
        "platform": properties.get("platform"),
        "constellation": properties.get("constellation"),
        "processing_level": properties.get("processing:level"),
        "instrument": properties.get("instruments"),
        "relative_orbit": properties.get("sat:relative_orbit"),
        "orbit_state": properties.get("sat:orbit_state"),
        "bbox_wgs84": bbox,
        "asset_keys": sorted(
            key for key in assets.keys() if isinstance(key, str)
        ),
        "assets": {
            key: {
                "href": value.get("href"),
                "type": value.get("type"),
                "roles": value.get("roles"),
                "title": value.get("title"),
                "gsd": value.get("gsd"),
                "raster:bands": value.get("raster:bands"),
                "eo:bands": value.get("eo:bands"),
                "alternate": value.get("alternate"),
            }
            for key, value in assets.items()
            if isinstance(key, str) and isinstance(value, dict)
        },
        "item_url": self_link,
    }


def search_items(
    geometry: dict,
    start_datetime: str,
    end_datetime: str,
    collection: str = "sentinel-2-l2a",
    limit: int = 20,
    cloud_cover_max: float | None = None,
    session=None,
) -> dict:
    """Search one supported Copernicus collection by area and UTC interval.

    The response is catalogue metadata only. No imagery is downloaded and no
    cloud masking, NDVI, NDMI, soil-moisture, or irrigation inference occurs.
    """
    if collection not in ALLOWED_COLLECTIONS:
        raise ValueError(
            "Unsupported collection. Use sentinel-2-l2a or sentinel-1-grd."
        )
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_ITEMS_HARD_LIMIT:
        raise ValueError(f"limit must be an integer from 1 to {MAX_ITEMS_HARD_LIMIT}.")
    if cloud_cover_max is not None:
        if collection != "sentinel-2-l2a":
            raise ValueError("Cloud-cover filtering is supported only for Sentinel-2 L2A.")
        cloud_cover_max = float(cloud_cover_max)
        if not math.isfinite(cloud_cover_max) or not 0 <= cloud_cover_max <= 100:
            raise ValueError("cloud_cover_max must be between 0 and 100.")

    checked_geometry = _validate_geometry(geometry)
    start = _parse_datetime(start_datetime, "start_datetime")
    end = _parse_datetime(end_datetime, "end_datetime")
    if end <= start:
        raise ValueError("end_datetime must be later than start_datetime.")

    payload = {
        "collections": [collection],
        "intersects": checked_geometry,
        "datetime": (
            start.isoformat().replace("+00:00", "Z")
            + "/"
            + end.isoformat().replace("+00:00", "Z")
        ),
        "limit": limit,
    }
    if cloud_cover_max is not None:
        payload["query"] = {
            "eo:cloud_cover": {"lte": cloud_cover_max}
        }

    http = session or requests.Session()
    try:
        response = request_with_retries(
            http,
            "post",
            STAC_SEARCH_URL,
            max_attempts=3,
            base_delay_seconds=0.5,
            max_delay_seconds=4.0,
            json=payload,
            timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
            allow_redirects=False,
            headers={
                "Accept": "application/geo+json, application/json",
                "Content-Type": "application/json",
                "User-Agent": "RootPulse-Intelligence/0.2",
            },
        )
        if 300 <= response.status_code < 400:
            raise CopernicusStacError("Copernicus STAC search returned a redirect; refusing to follow it.")
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise CopernicusStacError(
            f"Copernicus STAC search failed: {exc}"
        ) from exc

    if not isinstance(body, dict) or body.get("type") != "FeatureCollection":
        raise CopernicusStacError("Copernicus returned an invalid STAC FeatureCollection.")
    features = body.get("features")
    if not isinstance(features, list):
        raise CopernicusStacError("Copernicus STAC response lacks a features array.")

    if len(features) > limit:
        raise CopernicusStacError(
            "Copernicus returned more STAC items than the requested limit."
        )
    normalized = [
        _normalize_item(item, collection)
        for item in features
    ]
    for normalized_item in normalized:
        acquired = _parse_datetime(
            normalized_item["acquired_at"], "STAC item datetime"
        )
        if acquired < start or acquired > end:
            raise CopernicusStacError(
                "Copernicus returned an item outside the requested datetime interval."
            )
        item_cloud = normalized_item["cloud_cover_percent"]
        if (
            cloud_cover_max is not None
            and item_cloud is not None
            and item_cloud > cloud_cover_max
        ):
            raise CopernicusStacError(
                "Copernicus returned an item above the requested cloud-cover limit."
            )
    next_link = None
    next_link_method = None
    next_link_body = None
    links = body.get("links", [])
    if isinstance(links, list):
        for link in links:
            if isinstance(link, dict) and link.get("rel") == "next":
                next_link = link.get("href")
                next_link_method = str(link.get("method", "GET")).upper()
                next_link_body = link.get("body")
                break

    return {
        "provider": "Copernicus Data Space Ecosystem",
        "catalogue": "Copernicus STAC API",
        "catalogue_url": STAC_SEARCH_URL,
        "collection": collection,
        "collection_url": (
            "https://stac.dataspace.copernicus.eu/v1/collections/"
            + collection
        ),
        "query": {
            "start_datetime": start.isoformat().replace("+00:00", "Z"),
            "end_datetime": end.isoformat().replace("+00:00", "Z"),
            "cloud_cover_max_percent": cloud_cover_max,
            "limit": limit,
        },
        "returned_items": len(normalized),
        "items": normalized,
        "has_more_results": next_link is not None,
        "next_link": next_link,
        "next_link_method": next_link_method,
        "next_link_body": next_link_body,
        "scientific_limitations": [
            "This response is acquisition metadata, not processed imagery.",
            "Cloud-cover percentage is a scene-level metadata field, not a per-field cloud mask.",
            "Sentinel-2 vegetation indices require calibrated surface-reflectance bands and quality masking.",
            "Sentinel-1 backscatter is not direct root-zone soil moisture.",
            "Satellite indicators must not be converted directly into irrigation quantities.",
        ],
    }



def _validate_pagination_url(value: str) -> str:
    """Accept only the official Copernicus STAC search endpoint for paging."""
    from urllib.parse import urlparse

    if not isinstance(value, str) or not value.strip():
        raise CopernicusStacError("Copernicus pagination link is missing.")
    parsed = urlparse(value.strip())
    if (
        parsed.scheme != "https"
        or parsed.hostname != "stac.dataspace.copernicus.eu"
        or parsed.port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.path.rstrip("/") != "/v1/search"
    ):
        raise CopernicusStacError(
            "Copernicus pagination link is outside the trusted STAC search endpoint."
        )
    return value.strip()


def search_items_all_pages(
    geometry: dict,
    start_datetime: str,
    end_datetime: str,
    collection: str = "sentinel-2-l2a",
    limit: int = 50,
    cloud_cover_max: float | None = None,
    max_pages: int = 10,
    session=None,
) -> dict:
    """Collect bounded STAC pages while following only trusted Copernicus links.

    Pagination is bounded by max_pages and the page-size limit. Every item is
    normalized and checked against the original geometry/time/cloud query.
    """
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= 20:
        raise ValueError("max_pages must be an integer from 1 to 20.")
    http = session or requests.Session()
    first = search_items(
        geometry,
        start_datetime,
        end_datetime,
        collection=collection,
        limit=limit,
        cloud_cover_max=cloud_cover_max,
        session=http,
    )
    start = _parse_datetime(start_datetime, "start_datetime")
    end = _parse_datetime(end_datetime, "end_datetime")
    items = list(first["items"])
    seen = {item["item_id"] for item in items}
    next_url = first.get("next_link")
    next_method = first.get("next_link_method") or "GET"
    next_body = first.get("next_link_body")
    pages = 1

    while next_url and pages < max_pages:
        url = _validate_pagination_url(next_url)
        method = str(next_method or "GET").upper()
        try:
            if method == "GET":
                response = http.get(
                    url,
                    timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                    allow_redirects=False,
                    headers={"Accept": "application/geo+json, application/json"},
                )
            elif method == "POST":
                if not isinstance(next_body, dict):
                    raise CopernicusStacError(
                        "Copernicus POST pagination link lacks a valid body."
                    )
                response = http.post(
                    url,
                    json=next_body,
                    timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                    allow_redirects=False,
                    headers={
                        "Accept": "application/geo+json, application/json",
                        "Content-Type": "application/json",
                    },
                )
            else:
                raise CopernicusStacError(
                    "Copernicus pagination method must be GET or POST."
                )
            if 300 <= response.status_code < 400:
                raise CopernicusStacError(
                    "Copernicus pagination returned a redirect; refusing to follow it."
                )
            response.raise_for_status()
            body = response.json()
        except CopernicusStacError:
            raise
        except (requests.RequestException, ValueError) as exc:
            raise CopernicusStacError(
                "Copernicus STAC pagination request failed."
            ) from exc

        if not isinstance(body, dict) or body.get("type") != "FeatureCollection":
            raise CopernicusStacError(
                "Copernicus pagination returned an invalid STAC FeatureCollection."
            )
        features = body.get("features")
        if not isinstance(features, list) or len(features) > limit:
            raise CopernicusStacError(
                "Copernicus pagination returned an invalid feature page."
            )
        normalized = [_normalize_item(item, collection) for item in features]
        for item in normalized:
            acquired = _parse_datetime(item["acquired_at"], "STAC item datetime")
            if acquired < start or acquired > end:
                raise CopernicusStacError(
                    "Copernicus returned an item outside the requested datetime interval."
                )
            cloud = item["cloud_cover_percent"]
            if cloud_cover_max is not None and cloud is not None and cloud > cloud_cover_max:
                raise CopernicusStacError(
                    "Copernicus returned an item above the requested cloud-cover limit."
                )
            if item["item_id"] in seen:
                raise CopernicusStacError(
                    "Copernicus pagination returned a duplicate STAC item identifier."
                )
            seen.add(item["item_id"])
            items.append(item)

        next_link = None
        next_method = None
        next_body = None
        page_links = body.get("links", [])
        if isinstance(page_links, list):
            for link in page_links:
                if isinstance(link, dict) and link.get("rel") == "next":
                    next_link = link.get("href")
                    next_method = str(link.get("method", "GET")).upper()
                    next_body = link.get("body")
                    break
        next_url = next_link
        pages += 1

    return {
        **first,
        "items": items,
        "returned_items": len(items),
        "page_count": pages,
        "has_more_results": next_url is not None,
        "next_link": next_url,
        "pagination_truncated": next_url is not None,
    }
