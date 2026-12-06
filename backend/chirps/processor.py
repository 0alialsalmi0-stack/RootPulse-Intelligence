
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.features import geometry_mask, geometry_window
from rasterio.errors import WindowError
from rasterio.windows import Window
from rasterio.warp import transform_geom
from shapely.geometry import shape, mapping
from shapely.validation import explain_validity


class ChirpsProcessingError(Exception):
    pass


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
            "Raster path escapes data directory."
        )

    if not candidate.is_file():
        raise ChirpsProcessingError(
            f"Raster not found: {relative_path}"
        )

    return candidate


def load_geometry(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise ChirpsProcessingError(
            "Invalid GeoJSON file."
        ) from exc

    if document.get("type") == "Feature":
        geometry = document.get("geometry")

    elif document.get("type") == "FeatureCollection":
        features = document.get("features", [])

        if len(features) != 1:
            raise ChirpsProcessingError(
                "FeatureCollection must contain exactly one feature."
            )

        geometry = features[0].get("geometry")

    else:
        geometry = document

    if not isinstance(geometry, dict):
        raise ChirpsProcessingError(
            "Geometry is missing."
        )

    if geometry.get("type") not in {
        "Point",
        "Polygon",
        "MultiPolygon",
    }:
        raise ChirpsProcessingError(
            "Supported geometries: Point, Polygon, MultiPolygon."
        )

    try:
        parsed = shape(geometry)
    except Exception as exc:
        raise ChirpsProcessingError(
            "Invalid geometry."
        ) from exc

    if parsed.is_empty or not parsed.is_valid:
        raise ChirpsProcessingError(
            f"Invalid geometry: {explain_validity(parsed)}"
        )

    min_x, min_y, max_x, max_y = parsed.bounds

    if (
        min_x < -180
        or max_x > 180
        or min_y < -90
        or max_y > 90
    ):
        raise ChirpsProcessingError(
            "GeoJSON coordinates must use WGS84 longitude/latitude."
        )

    return mapping(parsed)


def validate_manifest_row(row: dict[str, str]) -> None:
    try:
        date.fromisoformat(row["date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ChirpsProcessingError(
            "Date must use YYYY-MM-DD."
        ) from exc

    if row.get("product") not in {"sat", "rnl"}:
        raise ChirpsProcessingError(
            "Product must be sat or rnl."
        )

    if row.get("stage") not in {
        "preliminary",
        "final",
    }:
        raise ChirpsProcessingError(
            "Stage must be preliminary or final."
        )

    if not row.get("raster_path"):
        raise ChirpsProcessingError(
            "raster_path is required."
        )


def extract_raster(
    raster_path: Path,
    geometry_wgs84: dict[str, Any],
) -> dict[str, Any]:

    try:
        with rasterio.open(raster_path) as dataset:

            if dataset.count < 1:
                raise ChirpsProcessingError(
                    "Raster has no bands."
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
                    dataset.sample(
                        [coordinates],
                        indexes=1,
                        masked=True,
                    ),
                    None,
                )

                pixel_count = 1
                values = []

                if sample is not None:

                    sample_value = sample[0]

                    # Rasterio may return a scalar mask
                    # or a masked scalar depending on the raster.
                    if not np.ma.is_masked(sample_value):

                        value = float(sample_value)

                        if math.isfinite(value):

                            if value < 0:
                                raise ChirpsProcessingError(
                                    "Negative precipitation value."
                                )

                            values = [value]

                method = "containing_pixel"

            else:

                # Read only the raster window intersecting the requested
                # geometry. This is critical for global rasters and remote COGs:
                # loading the complete world grid for one farm is unnecessary.
                try:
                    window = geometry_window(
                        dataset,
                        [raster_geometry],
                    ).intersection(
                        Window(
                            0,
                            0,
                            dataset.width,
                            dataset.height,
                        )
                    )
                except WindowError as exc:
                    raise ChirpsProcessingError(
                        "Requested geometry does not overlap the raster."
                    ) from exc

                if window.width <= 0 or window.height <= 0:
                    raise ChirpsProcessingError(
                        "Requested geometry does not overlap the raster."
                    )

                window_transform = dataset.window_transform(window)
                window_height = int(window.height)
                window_width = int(window.width)

                selected_mask = geometry_mask(
                    [raster_geometry],
                    out_shape=(
                        window_height,
                        window_width,
                    ),
                    transform=window_transform,
                    all_touched=False,
                    invert=True,
                )

                pixel_count = int(selected_mask.sum())

                raster_data = dataset.read(
                    1,
                    window=window,
                    masked=True,
                )

                valid_mask = (
                    selected_mask
                    & ~np.ma.getmaskarray(raster_data)
                )

                values = []

                for value in raster_data.data[valid_mask]:

                    number = float(value)

                    if not math.isfinite(number):
                        continue

                    if number < 0:
                        raise ChirpsProcessingError(
                            "Negative precipitation value."
                        )

                    values.append(number)

                method = "pixel_centers_inside_polygon"

            if values:
                mean_value = sum(values) / len(values)
                maximum_value = max(values)
            else:
                mean_value = None
                maximum_value = None

            return {
                "pixel_count": pixel_count,
                "valid_pixel_count": len(values),
                "precipitation_mean_mm": mean_value,
                "precipitation_max_mm": maximum_value,
                "spatial_aggregation": (
                    "unweighted_mean_of_valid_pixel_centers"
                    if geometry_type != "Point"
                    else "single_containing_pixel"
                ),
                "sampling_method": method,
                "raster_crs": dataset.crs.to_string(),
                "raster_resolution": [
                    abs(dataset.transform.a),
                    abs(dataset.transform.e),
                ],
                "raster_nodata": dataset.nodata,
                "raster_width": dataset.width,
                "raster_height": dataset.height,
            }

    except ChirpsProcessingError:
        raise

    except Exception as exc:
        raster_name = Path(str(raster_path)).name
        raise ChirpsProcessingError(
            f"Raster processing failed: {raster_name}"
        ) from exc


def process_manifest(
    data_root: Path,
    manifest_path: Path,
    geojson_path: Path,
) -> list[dict[str, Any]]:

    geometry = load_geometry(geojson_path)

    output = []
    seen = set()

    try:
        with manifest_path.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as stream:

            reader = csv.DictReader(stream)

            required = {
                "date",
                "product",
                "stage",
                "raster_path",
            }

            if not required.issubset(
                set(reader.fieldnames or [])
            ):
                raise ChirpsProcessingError(
                    "Manifest columns required: "
                    "date,product,stage,raster_path"
                )

            for row in reader:

                validate_manifest_row(row)

                identity = (
                    row["date"],
                    row["product"],
                    row["stage"],
                )

                if identity in seen:
                    raise ChirpsProcessingError(
                        f"Duplicate manifest record: {identity}"
                    )

                seen.add(identity)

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
                    "date_convention": "CHIRPS_UTC_DATE_LABEL",
                    "source": "CHIRPS",
                    "version": "3.0",
                    "product": row["product"],
                    "stage": row["stage"],
                    "precipitation_unit": "mm",
                    "daily_interpretation": (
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

    return sorted(
        output,
        key=lambda item: (
            item["date"],
            item["product"],
            item["stage"],
        ),
    )


def main() -> None:

    parser = argparse.ArgumentParser(
        description=(
            "Extract CHIRPS v3 rainfall for a GeoJSON geometry."
        )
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

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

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

    print(f"Processed {len(records)} records.")
    print(f"Output: {output_path}")


if __name__ == "__main__":
    main()
