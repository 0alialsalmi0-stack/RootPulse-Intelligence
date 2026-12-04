
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import transform_geom
from shapely.geometry import shape, mapping
from shapely.validation import explain_validity


ALLOWED_PRODUCTS = {"sat", "rnl"}
ALLOWED_STAGES = {"preliminary", "final"}
ALLOWED_GEOMETRIES = {"Point", "Polygon", "MultiPolygon"}


class ChirpsProcessingError(Exception):
    """Raised when a CHIRPS input cannot be safely processed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_raster_path(root: Path, relative_path: str) -> Path:
    root = root.resolve()
    candidate = (root / relative_path).resolve()

    if candidate != root and root not in candidate.parents:
        raise ChirpsProcessingError(
            "Raster path escapes the configured data directory."
        )

    if not candidate.is_file():
        raise ChirpsProcessingError(
            f"Raster file does not exist: {relative_path}"
        )

    return candidate


def load_geometry(geojson_path: Path) -> dict[str, Any]:
    try:
        document = json.loads(geojson_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChirpsProcessingError(
            "Unable to read the GeoJSON geometry file."
        ) from exc

    if document.get("type") == "Feature":
        geometry = document.get("geometry")
    elif document.get("type") == "FeatureCollection":
        features = document.get("features", [])
        if len(features) != 1:
            raise ChirpsProcessingError(
                "GeoJSON FeatureCollection must contain exactly one feature."
            )
        geometry = features[0].get("geometry")
    else:
        geometry = document

    if not isinstance(geometry, dict):
        raise ChirpsProcessingError("GeoJSON geometry is missing.")

    if geometry.get("type") not in ALLOWED_GEOMETRIES:
        raise ChirpsProcessingError(
            "Only Point, Polygon and MultiPolygon are supported."
        )

    try:
        parsed = shape(geometry)
    except Exception as exc:
        raise ChirpsProcessingError(
            "Invalid GeoJSON geometry."
        ) from exc

    if parsed.is_empty:
        raise ChirpsProcessingError("Geometry is empty.")

    if not parsed.is_valid:
        raise ChirpsProcessingError(
            f"Invalid geometry: {explain_validity(parsed)}"
        )

    if parsed.bounds[0] < -180 or parsed.bounds[2] > 180:
        raise ChirpsProcessingError(
            "GeoJSON longitude is outside WGS84 bounds."
        )

    if parsed.bounds[1] < -90 or parsed.bounds[3] > 90:
        raise ChirpsProcessingError(
            "GeoJSON latitude is outside WGS84 bounds."
        )

    return mapping(parsed)


def validate_manifest_row(row: dict[str, str]) -> None:
    try:
        date.fromisoformat(row["date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ChirpsProcessingError(
            "Manifest date must use YYYY-MM-DD."
        ) from exc

    if row.get("product") not in ALLOWED_PRODUCTS:
        raise ChirpsProcessingError(
            "Product must be sat or rnl."
        )

    if row.get("stage") not in ALLOWED_STAGES:
        raise ChirpsProcessingError(
            "Stage must be preliminary or final."
        )

    if not row.get("raster_path"):
        raise ChirpsProcessingError(
            "Manifest raster_path is required."
        )


def _valid_values(array, mask) -> list[float]:
    values = []

    for value, selected in zip(array.reshape(-1), mask.reshape(-1)):
        if not selected:
            continue

        number = float(value)

        if not math.isfinite(number):
            continue

        if number < 0:
            raise ChirpsProcessingError(
                "CHIRPS precipitation contains a negative value."
            )

        values.append(number)

    return values


def extract_raster(
    raster_path: Path,
    geometry_wgs84: dict[str, Any],
) -> dict[str, Any]:
    try:
        with rasterio.open(raster_path) as dataset:
            if dataset.count < 1:
                raise ChirpsProcessingError(
                    "Raster has no data bands."
                )

            if dataset.crs is None:
                raise ChirpsProcessingError(
                    "Raster CRS is missing."
                )

            raster_geometry = transform_geom(
                "EPSG:4326",
                dataset.crs,
                geometry_wgs84,
                precision=8,
            )

            geometry_type = geometry_wgs84["type"]

            if geometry_type == "Point":
                coordinates = raster_geometry["coordinates"]
                sample = next(
                    dataset.sample([coordinates], indexes=1, masked=True),
                    None,
                )

                if sample is None or bool(sample.mask[0]):
                    values = []
                else:
                    value = float(sample[0])
                    values = (
                        [value]
                        if math.isfinite(value) and value >= 0
                        else []
                    )

                    if math.isfinite(value) and value < 0:
                        raise ChirpsProcessingError(
                            "CHIRPS point value is negative."
                        )

                pixel_count = 1

            else:
                selected_mask = geometry_mask(
                    [raster_geometry],
                    out_shape=(dataset.height, dataset.width),
                    transform=dataset.transform,
                    all_touched=False,
                    invert=True,
                )

                raster_data = dataset.read(1, masked=True)
                valid_mask = selected_mask & ~raster_data.mask

                values = _valid_values(
                    raster_data.data,
                    valid_mask,
                )
                pixel_count = len(values)

            if not values:
                statistics = {
                    "pixel_count": pixel_count,
                    "valid_pixel_count": 0,
                    "precipitation_mean_mm": None,
                    "precipitation_sum_mm": None,
                    "precipitation_max_mm": None,
                }
            else:
                statistics = {
                    "pixel_count": pixel_count,
                    "valid_pixel_count": len(values),
                    "precipitation_mean_mm": sum(values) / len(values),
                    "precipitation_sum_mm": sum(values),
                    "precipitation_max_mm": max(values),
                }

            return {
                **statistics,
                "raster_crs": dataset.crs.to_string(),
                "raster_resolution": [
                    abs(dataset.transform.a),
                    abs(dataset.transform.e),
                ],
                "raster_nodata": dataset.nodata,
                "raster_width": dataset.width,
                "raster_height": dataset.height,
                "sampling_method": (
                    "containing_pixel"
                    if geometry_type == "Point"
                    else "pixel_centers_inside_polygon"
                ),
            }

    except ChirpsProcessingError:
        raise
    except Exception as exc:
        raise ChirpsProcessingError(
            f"Unable to process raster {raster_path.name}."
        ) from exc


def process_manifest(
    data_root: Path,
    manifest_path: Path,
    geojson_path: Path,
) -> list[dict[str, Any]]:
    geometry = load_geometry(geojson_path)
    output = []

    try:
        with manifest_path.open(
            "r", encoding="utf-8-sig", newline=""
        ) as stream:
            reader = csv.DictReader(stream)

            required = {
                "date",
                "product",
                "stage",
                "raster_path",
            }

            if not required.issubset(set(reader.fieldnames or [])):
                raise ChirpsProcessingError(
                    "Manifest requires columns: "
                    "date,product,stage,raster_path"
                )

            for row in reader:
                validate_manifest_row(row)

                raster_path = safe_raster_path(
                    data_root,
                    row["raster_path"],
                )

                extracted = extract_raster(
                    raster_path,
                    geometry,
                )

                output.append({
                    "date": row["date"],
                    "date_convention": "CHIRPS_UTC_LABEL",
                    "source": "CHIRPS",
                    "version": "3.0",
                    "product": row["product"],
                    "stage": row["stage"],
                    "precipitation_unit": "mm",
                    "daily_value_interpretation": (
                        "Daily disaggregation of CHIRPS pentad; "
                        "not an independent daily station observation."
                    ),
                    "source_file": row["raster_path"],
                    "source_sha256": sha256_file(raster_path),
                    **extracted,
                })

    except OSError as exc:
        raise ChirpsProcessingError(
            "Unable to read manifest."
        ) from exc

    output.sort(
        key=lambda item: (
            item["date"],
            item["product"],
            item["stage"],
        )
    )

    return output


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract CHIRPS v3 rainfall for a GeoJSON location."
    )
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--geometry", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    records = process_manifest(
        Path(args.data_root),
        Path(args.manifest),
        Path(args.geometry),
    )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.write_text(
        json.dumps(
            {
                "dataset": "CHIRPS",
                "version": "3.0",
                "record_count": len(records),
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )

    print(f"Processed {len(records)} raster records.")
    print(f"Output: {output_path}")


if __name__ == "__main__":
    main()
