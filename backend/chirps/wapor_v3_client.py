"""FAO WaPOR v3 catalogue discovery and polygon raster summaries.

The client uses the public WaPOR v3 catalogue (no API token) and reads only
allow-listed FAO-hosted COG assets. Unknown units/scaling and unsupported
spatial coverage fail closed; no physical quantity is inferred from a label.
"""
from __future__ import annotations

import calendar
import math
import re
from datetime import date
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import numpy as np
import rasterio
import requests

from provider_resilience import request_with_retries
from rasterio.mask import mask
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from shapely.geometry import box, shape


WAPOR_BASE_URL = (
    "https://data.apps.fao.org/gismgr/api/v2/catalog/"
    "workspaces/WAPOR-3/mapsets"
)
WAPOR_API_HOST = "data.apps.fao.org"
WAPOR_RASTER_HOST = "storage.googleapis.com"
ALLOWED_MAPSET_PATTERN = re.compile(r"^L[12]-[A-Z0-9]+-[A-Z]$")
MAX_CATALOG_PAGES = 50
REQUEST_TIMEOUT_SECONDS = 25


class WaPORClientError(RuntimeError):
    """Base error for WaPOR v3 access and processing."""


class WaPORUnavailableError(WaPORClientError):
    """Raised when a product, date, or usable pixel is unavailable."""


class WaPORMetadataError(WaPORClientError):
    """Raised when raster units, scale, or provenance cannot be trusted."""


@dataclass(frozen=True)
class WaPORRaster:
    mapset_code: str
    raster_code: str
    download_url: str
    metadata: dict[str, Any]


def _is_allowed_api_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == WAPOR_API_HOST
        and parsed.path.startswith("/gismgr/api/v2/catalog/workspaces/WAPOR-3/")
    )


def _is_allowed_raster_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == WAPOR_RASTER_HOST
        and parsed.path.endswith(".tif")
    )


def _first_metadata_value(metadata: dict[str, Any], keys: tuple[str, ...]):
    for key in keys:
        value = metadata.get(key)
        if value is not None and value != "":
            return value
    return None


def _normalise_scaled_values(
    values: np.ndarray,
    mapset_code: str,
    metadata: dict[str, Any],
    source_unit: str,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Convert WaPOR RSM's scaled 0..1 fraction to the advertised percent unit.

    WaPOR's RSM COG metadata advertises '%' with a 0.001 scale, but the
    resulting physical values are fractions from 0 to 1 (wilting point to
    field capacity). Convert those fractions to 0..100 percent explicitly.
    Never apply this conversion to other WaPOR variables.
    """
    values = np.asarray(values, dtype="float64")
    if mapset_code not in {"L1-RSM-D", "L2-RSM-D"}:
        return values, {
            "unit": source_unit.strip(),
            "source_metadata_unit": source_unit.strip(),
            "post_scale_multiplier": 1.0,
            "unit_conversion": "NONE",
            "relative_root_zone_moisture_estimate": False,
            "not_volumetric_soil_moisture": False,
        }

    caption = metadata.get("measureCaption")
    if not isinstance(caption, str) or "relative soil moisture" not in caption.lower():
        raise WaPORMetadataError(
            "WaPOR RSM mapset does not identify Relative Soil Moisture in metadata."
        )
    if source_unit.strip().lower() not in {"%", "percent", "percentage"}:
        raise WaPORMetadataError(
            "WaPOR RSM catalogue unit is not a recognized percent label."
        )
    if (
        not np.all(np.isfinite(values))
        or np.any(values < -1e-6)
        or np.any(values > 1.0 + 1e-6)
    ):
        raise WaPORMetadataError(
            "Scaled WaPOR RSM values must be fractions within [0, 1] before percent conversion."
        )
    return values * 100.0, {
        "unit": "%",
        "source_metadata_unit": source_unit.strip(),
        "post_scale_multiplier": 100.0,
        "unit_conversion": "SCALED_FRACTION_0_1_TO_PERCENT_X100",
        "relative_root_zone_moisture_estimate": True,
        "not_volumetric_soil_moisture": True,
        "relative_moisture_semantics": (
            "0% = wilting point; 100% = field capacity"
        ),
    }


class WaPORV3Client:
    """Small, bounded client for public WaPOR v3 mapsets and COG rasters."""

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
        max_pages: int = MAX_CATALOG_PAGES,
    ):
        if timeout_seconds < 1 or max_pages < 1 or max_pages > 100:
            raise ValueError("Invalid WaPOR request bounds.")
        self.session = session or requests.Session()
        self.timeout_seconds = timeout_seconds
        self.max_pages = max_pages

    def _collect_items(self, url: str) -> list[dict[str, Any]]:
        if not _is_allowed_api_url(url):
            raise WaPORClientError("WaPOR catalogue URL is not allow-listed.")

        next_url = url
        items: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for _ in range(self.max_pages):
            if next_url in seen_urls:
                raise WaPORClientError("WaPOR catalogue pagination loop detected.")
            if not _is_allowed_api_url(next_url):
                raise WaPORClientError("WaPOR pagination link is not allow-listed.")
            seen_urls.add(next_url)

            try:
                response = request_with_retries(
                    self.session,
                    "get",
                    next_url,
                    max_attempts=3,
                    base_delay_seconds=0.5,
                    max_delay_seconds=4.0,
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
            except (requests.RequestException, ValueError) as exc:
                raise WaPORUnavailableError(
                    "Unable to retrieve WaPOR v3 catalogue metadata."
                ) from exc

            envelope = payload.get("response") if isinstance(payload, dict) else None
            if not isinstance(envelope, dict):
                raise WaPORMetadataError("WaPOR catalogue response has no response object.")
            page_items = envelope.get("items", [])
            if not isinstance(page_items, list):
                raise WaPORMetadataError("WaPOR catalogue items are malformed.")
            for item in page_items:
                if not isinstance(item, dict):
                    raise WaPORMetadataError("WaPOR catalogue contains a malformed item.")
                items.append(item)

            links = envelope.get("links", [])
            if not isinstance(links, list):
                raise WaPORMetadataError("WaPOR pagination links are malformed.")
            next_links = [
                link.get("href")
                for link in links
                if isinstance(link, dict) and link.get("rel") == "next"
            ]
            if not next_links:
                return items
            if len(next_links) != 1 or not isinstance(next_links[0], str):
                raise WaPORMetadataError("WaPOR next-page link is ambiguous.")
            next_url = next_links[0]

        raise WaPORClientError("WaPOR catalogue exceeded the configured page limit.")

    def list_mapsets(self) -> list[dict[str, str]]:
        records = self._collect_items(WAPOR_BASE_URL)
        output = []
        for record in records:
            code = record.get("code")
            if isinstance(code, str) and ALLOWED_MAPSET_PATTERN.fullmatch(code):
                output.append({
                    "code": code,
                    "caption": str(record.get("caption") or code),
                })
        return sorted(output, key=lambda item: item["code"])

    def list_rasters(self, mapset_code: str) -> list[WaPORRaster]:
        if not isinstance(mapset_code, str) or not ALLOWED_MAPSET_PATTERN.fullmatch(mapset_code):
            raise ValueError("Unsupported WaPOR mapset code.")
        url = f"{WAPOR_BASE_URL}/{mapset_code}/rasters"
        records = self._collect_items(url)
        output = []
        for record in records:
            code = record.get("code")
            download_url = record.get("downloadUrl")
            if not isinstance(code, str) or not code:
                continue
            if not isinstance(download_url, str) or not _is_allowed_raster_url(download_url):
                continue
            output.append(WaPORRaster(
                mapset_code=mapset_code,
                raster_code=code,
                download_url=download_url,
                metadata=dict(record),
            ))
        return sorted(output, key=lambda item: item.raster_code)

    @staticmethod
    def _raster_temporal_support(raster_code: str) -> dict[str, str] | None:
        match = re.search(r"\.(\d{4})-(\d{2})-D([123])$", raster_code)
        if not match:
            return None
        year, month, dekad = (int(value) for value in match.groups())
        if not 1 <= month <= 12:
            return None
        start_day = {1: 1, 2: 11, 3: 21}[dekad]
        end_day = {
            1: 10,
            2: 20,
            3: calendar.monthrange(year, month)[1],
        }[dekad]
        return {
            "start_date": date(year, month, start_day).isoformat(),
            "end_date": date(year, month, end_day).isoformat(),
            "period_code": f"{year:04d}-{month:02d}-D{dekad}",
        }

    @staticmethod
    def _normalise_as_of_date(as_of_date: date | str | None) -> date | None:
        if as_of_date is None:
            return None
        if isinstance(as_of_date, date):
            return as_of_date
        if isinstance(as_of_date, str):
            try:
                return date.fromisoformat(as_of_date)
            except ValueError as exc:
                raise ValueError("WaPOR as_of_date must be an ISO YYYY-MM-DD date.") from exc
        raise ValueError("WaPOR as_of_date must be a date or ISO YYYY-MM-DD string.")

    def select_raster(
        self,
        mapset_code: str,
        raster_code: str | None = None,
        *,
        as_of_date: date | str | None = None,
    ) -> WaPORRaster:
        rasters = self.list_rasters(mapset_code)
        if not rasters:
            raise WaPORUnavailableError(
                f"No public rasters are currently listed for {mapset_code}."
            )
        cutoff = self._normalise_as_of_date(as_of_date)
        if raster_code is not None:
            selected = next(
                (item for item in rasters if item.raster_code == raster_code), None
            )
            if selected is None:
                raise WaPORUnavailableError(
                    "The requested WaPOR raster code is not available in this mapset."
                )
            if cutoff is not None:
                support = self._raster_temporal_support(selected.raster_code)
                if support is None:
                    raise WaPORUnavailableError(
                        "The selected WaPOR raster has no verifiable dekadal period."
                    )
                if date.fromisoformat(support["end_date"]) > cutoff:
                    raise WaPORUnavailableError(
                        "The selected WaPOR raster period ends after the assessment date."
                    )
            return selected

        if cutoff is None:
            return rasters[-1]

        eligible = []
        for item in rasters:
            support = self._raster_temporal_support(item.raster_code)
            if support and date.fromisoformat(support["end_date"]) <= cutoff:
                eligible.append((date.fromisoformat(support["end_date"]), item))
        if not eligible:
            raise WaPORUnavailableError(
                f"No WaPOR raster period is complete on or before {cutoff.isoformat()}."
            )
        return max(eligible, key=lambda pair: pair[0])[1]

    def sample_point(
        self,
        mapset_code: str,
        point_wgs84: dict[str, Any],
        raster_code: str | None = None,
    ) -> dict[str, Any]:
        """Sample one WaPOR pixel at a saved farm coordinate.

        This is location-context evidence only. A single pixel is never
        described as a parcel average or direct root-zone measurement.
        """
        if not isinstance(point_wgs84, dict) or point_wgs84.get("type") != "Point":
            raise ValueError("point_wgs84 must be a GeoJSON Point.")
        try:
            point = shape(point_wgs84)
        except Exception as exc:
            raise ValueError("Farm point is not valid GeoJSON.") from exc
        if point.is_empty or point.geom_type != "Point":
            raise ValueError("Farm point must be a non-empty GeoJSON Point.")
        longitude, latitude = point.x, point.y
        if (
            not math.isfinite(longitude) or not -180 <= longitude <= 180
            or not math.isfinite(latitude) or not -90 <= latitude <= 90
        ):
            raise ValueError("Farm point must use finite WGS84 longitude/latitude.")

        raster = (
            self.select_raster(mapset_code, raster_code)
            if as_of_date is None
            else self.select_raster(mapset_code, raster_code, as_of_date=as_of_date)
        )
        raster_path = f"/vsicurl/{raster.download_url}"

        try:
            with rasterio.Env(
                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                GDAL_HTTP_MULTIRANGE="YES",
            ):
                with rasterio.open(raster_path) as dataset:
                    if dataset.crs is None:
                        raise WaPORMetadataError("WaPOR raster CRS is missing.")
                    transformed = transform_geom(
                        "EPSG:4326",
                        dataset.crs,
                        point_wgs84,
                        precision=9,
                    )
                    x, y = transformed["coordinates"]
                    row, column = dataset.index(x, y)
                    if (
                        row < 0 or row >= dataset.height
                        or column < 0 or column >= dataset.width
                    ):
                        raise WaPORUnavailableError(
                            "The farm coordinate is outside the selected WaPOR raster footprint."
                        )
                    sample = next(
                        dataset.sample([(x, y)], indexes=1, masked=True),
                        None,
                    )
                    if sample is None or np.ma.is_masked(sample[0]):
                        raise WaPORUnavailableError(
                            "The selected WaPOR raster has no valid pixel at the farm coordinate."
                        )
                    raw_value = float(sample[0])
                    if not math.isfinite(raw_value):
                        raise WaPORUnavailableError(
                            "The selected WaPOR pixel is not a finite value."
                        )

                    band_tags = dataset.tags(1)
                    metadata = dict(raster.metadata)
                    scale_value = _first_metadata_value(
                        metadata, ("scale", "scaleFactor", "scale_factor")
                    )
                    offset_value = _first_metadata_value(
                        metadata, ("offset", "addOffset", "add_offset")
                    )
                    unit_value = _first_metadata_value(
                        metadata, ("unit", "units", "unitOfMeasure", "unit_of_measure", "measureUnit", "measure_unit")
                    )
                    if scale_value is None:
                        scale_value = _first_metadata_value(
                            band_tags, ("scale", "scale_factor", "SCALE")
                        )
                    if scale_value is None and dataset.scales:
                        band_scale = float(dataset.scales[0])
                        if band_scale != 1.0:
                            scale_value = band_scale
                    if offset_value is None:
                        offset_value = _first_metadata_value(
                            band_tags, ("offset", "add_offset", "OFFSET")
                        )
                    if offset_value is None and dataset.offsets:
                        band_offset = float(dataset.offsets[0])
                        if band_offset != 0.0:
                            offset_value = band_offset
                    if unit_value is None:
                        unit_value = _first_metadata_value(
                            band_tags, ("unit", "units", "UNIT", "measureUnit", "measure_unit")
                        )
                    if unit_value is None and dataset.units:
                        unit_value = dataset.units[0]

                    dtype = np.dtype(dataset.dtypes[0])
                    if scale_value is None:
                        if np.issubdtype(dtype, np.integer):
                            raise WaPORMetadataError(
                                "Integer WaPOR raster has no explicit scale factor."
                            )
                        scale = 1.0
                        scale_provenance = "floating raster; identity scale"
                    else:
                        try:
                            scale = float(scale_value)
                        except (TypeError, ValueError) as exc:
                            raise WaPORMetadataError("WaPOR scale factor is invalid.") from exc
                        scale_provenance = "WaPOR raster/mapset metadata"
                    try:
                        offset = float(offset_value) if offset_value is not None else 0.0
                    except (TypeError, ValueError) as exc:
                        raise WaPORMetadataError("WaPOR offset is invalid.") from exc
                    if (
                        not math.isfinite(scale) or scale == 0.0
                        or not math.isfinite(offset)
                    ):
                        raise WaPORMetadataError(
                            "WaPOR scale/offset must be finite and non-zero."
                        )
                    if not isinstance(unit_value, str) or not unit_value.strip():
                        raise WaPORMetadataError("WaPOR physical unit is missing.")

                    value = raw_value * scale + offset
                    if not math.isfinite(value):
                        raise WaPORMetadataError(
                            "Scaled WaPOR point value is not finite."
                        )
                    normalised, value_semantics = _normalise_scaled_values(
                        np.asarray([value], dtype="float64"),
                        raster.mapset_code,
                        metadata,
                        unit_value,
                    )
                    value = float(normalised[0])

                    dimensions = metadata.get("dimensions")
                    time_dimension = None
                    if isinstance(dimensions, list):
                        time_dimension = next(
                            (
                                item for item in dimensions
                                if isinstance(item, dict)
                                and item.get("type") == "TIME"
                            ),
                            None,
                        )
                    time_member = (
                        time_dimension.get("member")
                        if isinstance(time_dimension, dict) else None
                    )
                    temporal_support = (
                        {
                            "start_date": time_member.get("startDate"),
                            "end_date": time_member.get("endDate"),
                            "period_code": time_member.get("code"),
                            "period_caption": time_member.get("caption"),
                        }
                        if isinstance(time_member, dict) else None
                    )

                    return {
                        "provider": "FAO",
                        "dataset": "WaPOR v3",
                        "mapset_code": raster.mapset_code,
                        "raster_code": raster.raster_code,
                        "source_id": (
                            "fao_wapor_v3_l1"
                            if raster.mapset_code.startswith("L1-")
                            else "fao_wapor_v3_l2"
                        ),
                        "variable": raster.mapset_code.split("-")[1],
                        "unit": value_semantics["unit"],
                        "source_metadata_unit": value_semantics["source_metadata_unit"],
                        "measure_caption": metadata.get("measureCaption"),
                        "value": value,
                        "scale_factor": scale,
                        "scale_offset": offset,
                        "post_scale_multiplier": value_semantics["post_scale_multiplier"],
                        "effective_scale_factor": scale * value_semantics["post_scale_multiplier"],
                        "unit_conversion": value_semantics["unit_conversion"],
                        "relative_root_zone_moisture_estimate": value_semantics["relative_root_zone_moisture_estimate"],
                        "not_volumetric_soil_moisture": value_semantics["not_volumetric_soil_moisture"],
                        "relative_moisture_semantics": value_semantics.get("relative_moisture_semantics"),
                        "scale_provenance": scale_provenance,
                        "temporal_support": temporal_support,
                        "sampled_coordinate_wgs84": {
                            "longitude": longitude,
                            "latitude": latitude,
                        },
                        "sampling_method": "CONTAINING_PIXEL",
                        "spatial_support": (
                            "ONE_PIXEL_AT_FARM_COORDINATE_NOT_PARCEL_MEAN"
                        ),
                        "quality_status": "POINT_PIXEL_CONTEXT_ONLY",
                        "valid_pixel_count": 1,
                        "crs": dataset.crs.to_string(),
                        "pixel_size_in_crs_units": [
                            abs(float(dataset.res[0])),
                            abs(float(dataset.res[1])),
                        ],
                        "evidence_class": "REMOTE_SENSING_ESTIMATE",
                        "not_field_measurement": True,
                        "not_direct_root_zone_measurement": True,
                        "operational_recommendation_allowed": False,
                    }
        except (rasterio.errors.RasterioError, OSError) as exc:
            raise WaPORUnavailableError(
                "Unable to read the selected WaPOR cloud-optimized GeoTIFF."
            ) from exc

    def summarize_polygon(
        self,
        mapset_code: str,
        geometry_wgs84: dict[str, Any],
        raster_code: str | None = None,
        *,
        as_of_date: date | str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(geometry_wgs84, dict):
            raise ValueError("A GeoJSON Polygon or MultiPolygon is required.")
        try:
            polygon = shape(geometry_wgs84)
        except Exception as exc:
            raise ValueError("Farm geometry is not valid GeoJSON.") from exc
        if polygon.geom_type not in {"Polygon", "MultiPolygon"}:
            raise ValueError("Farm geometry must be a Polygon or MultiPolygon.")
        if polygon.is_empty or not polygon.is_valid:
            raise ValueError("Farm geometry must be non-empty and topologically valid.")
        min_x, min_y, max_x, max_y = polygon.bounds
        if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
            raise ValueError("Farm geometry must use WGS84 longitude/latitude.")

        raster = self.select_raster(mapset_code, raster_code)
        raster_path = f"/vsicurl/{raster.download_url}"

        try:
            with rasterio.Env(
                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                GDAL_HTTP_MULTIRANGE="YES",
            ):
                with rasterio.open(raster_path) as dataset:
                    if dataset.crs is None:
                        raise WaPORMetadataError("WaPOR raster CRS is missing.")
                    transformed = transform_geom(
                        "EPSG:4326",
                        dataset.crs,
                        geometry_wgs84,
                        precision=7,
                    )
                    raster_polygon = shape(transformed)
                    raster_footprint = box(*dataset.bounds)
                    geometry_area = raster_polygon.area
                    if geometry_area <= 0.0:
                        raise ValueError("Farm geometry has no area in the WaPOR raster CRS.")
                    coverage_fraction = (
                        raster_polygon.intersection(raster_footprint).area / geometry_area
                    )
                    data, out_transform = mask(
                        dataset,
                        [transformed],
                        crop=True,
                        all_touched=False,
                        filled=False,
                    )
                    if data.ndim != 3 or data.shape[0] != 1:
                        raise WaPORMetadataError(
                            "WaPOR raster must contain exactly one data band."
                        )

                    band_tags = dataset.tags(1)
                    metadata = dict(raster.metadata)
                    scale_value = _first_metadata_value(
                        metadata, ("scale", "scaleFactor", "scale_factor")
                    )
                    offset_value = _first_metadata_value(
                        metadata, ("offset", "addOffset", "add_offset")
                    )
                    unit_value = _first_metadata_value(
                        metadata, ("unit", "units", "unitOfMeasure", "unit_of_measure", "measureUnit", "measure_unit")
                    )
                    if scale_value is None:
                        scale_value = _first_metadata_value(
                            band_tags, ("scale", "scale_factor", "SCALE")
                        )
                    if scale_value is None and dataset.scales:
                        band_scale = float(dataset.scales[0])
                        if band_scale != 1.0:
                            scale_value = band_scale
                    if offset_value is None:
                        offset_value = _first_metadata_value(
                            band_tags, ("offset", "add_offset", "OFFSET")
                        )
                    if offset_value is None and dataset.offsets:
                        band_offset = float(dataset.offsets[0])
                        if band_offset != 0.0:
                            offset_value = band_offset
                    if unit_value is None:
                        unit_value = _first_metadata_value(
                            band_tags, ("unit", "units", "UNIT", "measureUnit", "measure_unit")
                        )
                    if unit_value is None and dataset.units:
                        unit_value = dataset.units[0]

                    dtype = np.dtype(dataset.dtypes[0])
                    if scale_value is None:
                        if np.issubdtype(dtype, np.integer):
                            raise WaPORMetadataError(
                                "Integer WaPOR raster has no explicit scale factor."
                            )
                        scale = 1.0
                        scale_provenance = "floating raster; identity scale"
                    else:
                        try:
                            scale = float(scale_value)
                        except (TypeError, ValueError) as exc:
                            raise WaPORMetadataError("WaPOR scale factor is invalid.") from exc
                        scale_provenance = "WaPOR raster/mapset metadata"
                    try:
                        offset = float(offset_value) if offset_value is not None else 0.0
                    except (TypeError, ValueError) as exc:
                        raise WaPORMetadataError("WaPOR offset is invalid.") from exc
                    if not math.isfinite(scale) or scale == 0.0 or not math.isfinite(offset):
                        raise WaPORMetadataError("WaPOR scale/offset must be finite and non-zero.")
                    if not isinstance(unit_value, str) or not unit_value.strip():
                        raise WaPORMetadataError("WaPOR physical unit is missing.")

                    band = data[0]
                    raw_values = np.ma.asarray(band, dtype="float64")
                    raw_values = np.ma.masked_invalid(raw_values)
                    values = raw_values * scale + offset
                    valid = np.asarray(values.compressed(), dtype="float64")
                    valid = valid[np.isfinite(valid)]
                    valid, value_semantics = _normalise_scaled_values(
                        valid, raster.mapset_code, metadata, unit_value
                    )
                    inside_polygon = geometry_mask(
                        [transformed],
                        out_shape=values.shape,
                        transform=out_transform,
                        invert=True,
                        all_touched=False,
                    )
                    total_pixels = int(np.count_nonzero(inside_polygon))
                    valid_pixels = int(valid.size)
                    if valid_pixels == 0:
                        raise WaPORUnavailableError(
                            "The selected WaPOR raster has no valid pixels inside this farm."
                        )
                    valid_fraction = valid_pixels / total_pixels if total_pixels else 0.0
                    quality = (
                        "INSUFFICIENT_SPATIAL_SUPPORT"
                        if valid_pixels < 3
                        or valid_fraction < 0.5
                        or coverage_fraction < 0.9
                        else "SPATIAL_SUPPORT_AVAILABLE"
                    )

                    dimensions = metadata.get("dimensions")
                    time_dimension = None
                    if isinstance(dimensions, list):
                        time_dimension = next(
                            (
                                item for item in dimensions
                                if isinstance(item, dict) and item.get("type") == "TIME"
                            ),
                            None,
                        )
                    time_member = (
                        time_dimension.get("member")
                        if isinstance(time_dimension, dict) else None
                    )
                    temporal_support = (
                        {
                            "start_date": time_member.get("startDate"),
                            "end_date": time_member.get("endDate"),
                            "period_code": time_member.get("code"),
                            "period_caption": time_member.get("caption"),
                        }
                        if isinstance(time_member, dict) else None
                    )

                    return {
                        "provider": "FAO",
                        "dataset": "WaPOR v3",
                        "mapset_code": raster.mapset_code,
                        "raster_code": raster.raster_code,
                        "source_id": (
                            "fao_wapor_v3_l1"
                            if raster.mapset_code.startswith("L1-")
                            else "fao_wapor_v3_l2"
                        ),
                        "period_code": raster.raster_code.rsplit(".", 1)[-1],
                        "temporal_support": temporal_support,
                        "variable": raster.mapset_code.split("-")[1],
                        "unit": value_semantics["unit"],
                        "source_metadata_unit": value_semantics["source_metadata_unit"],
                        "measure_caption": metadata.get("measureCaption"),
                        "scale_factor": scale,
                        "scale_offset": offset,
                        "post_scale_multiplier": value_semantics["post_scale_multiplier"],
                        "effective_scale_factor": scale * value_semantics["post_scale_multiplier"],
                        "unit_conversion": value_semantics["unit_conversion"],
                        "relative_root_zone_moisture_estimate": value_semantics["relative_root_zone_moisture_estimate"],
                        "not_volumetric_soil_moisture": value_semantics["not_volumetric_soil_moisture"],
                        "relative_moisture_semantics": value_semantics.get("relative_moisture_semantics"),
                        "scale_provenance": scale_provenance,
                        "statistics": {
                            "mean": float(np.mean(valid)),
                            "median": float(np.median(valid)),
                            "minimum": float(np.min(valid)),
                            "maximum": float(np.max(valid)),
                        },
                        "valid_pixel_count": valid_pixels,
                        "pixels_inside_polygon": total_pixels,
                        "valid_pixel_fraction": valid_fraction,
                        "geometry_coverage_fraction": coverage_fraction,
                        "quality_status": quality,
                        "evidence_class": "REMOTE_SENSING_ESTIMATE",
                        "not_field_measurement": True,
                        "not_direct_root_zone_measurement": True,
                        "crs": dataset.crs.to_string(),
                        "pixel_size_in_crs_units": [
                            abs(float(dataset.res[0])),
                            abs(float(dataset.res[1])),
                        ],
                    }
        except (rasterio.errors.RasterioError, OSError) as exc:
            raise WaPORUnavailableError(
                "Unable to read the selected WaPOR cloud-optimized GeoTIFF."
            ) from exc
