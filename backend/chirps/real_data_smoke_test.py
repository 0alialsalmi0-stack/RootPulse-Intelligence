
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import ee
import numpy as np
import rasterio
from rasterio.transform import Affine

from processor import process_manifest


DATES = [
    date(2025, 11, 1),
    date(2025, 11, 2),
    date(2025, 11, 3),
]

PRODUCTS = {
    "sat": "UCSB-CHC/CHIRPS/V3/DAILY_SAT",
    "rnl": "UCSB-CHC/CHIRPS/V3/DAILY_RNL",
}

LONGITUDE = 49.124
LATITUDE = 14.543

REPORT_PATH = Path("real_data_report.json")
CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(CHUNK_SIZE),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def initialize_earth_engine() -> None:
    raw_credentials = os.environ.get(
        "GEE_SERVICE_ACCOUNT_JSON"
    )

    project_id = os.environ.get("GEE_PROJECT_ID")

    if not raw_credentials:
        raise RuntimeError(
            "Missing GitHub secret: GEE_SERVICE_ACCOUNT_JSON"
        )

    if not project_id:
        raise RuntimeError(
            "Missing GitHub secret: GEE_PROJECT_ID"
        )

    try:
        key_data = json.loads(raw_credentials)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "GEE_SERVICE_ACCOUNT_JSON is not valid JSON."
        ) from exc

    email = key_data.get("client_email")
    private_key = key_data.get("private_key")

    if not email or not private_key:
        raise RuntimeError(
            "Service account JSON must contain "
            "client_email and private_key."
        )

    credentials = ee.ServiceAccountCredentials(
        email,
        key_data=private_key,
    )

    ee.Initialize(
        credentials,
        project=project_id,
    )

    print(
        "Google Earth Engine authentication succeeded.",
        flush=True,
    )


def get_real_pixel(
    asset_id: str,
    day: date,
) -> dict:

    start = day.isoformat()
    end = (day + timedelta(days=1)).isoformat()

    point = ee.Geometry.Point([
        LONGITUDE,
        LATITUDE,
    ])

    collection = (
        ee.ImageCollection(asset_id)
        .filterDate(start, end)
        .filterBounds(point)
        .select("precipitation")
    )

    image_count = collection.size().getInfo()

    if image_count != 1:
        raise RuntimeError(
            f"Expected one image for {asset_id} on {start}; "
            f"received {image_count}."
        )

    image = ee.Image(collection.first())
    projection = image.select("precipitation").projection()

    projection_info = projection.getInfo()

    crs = projection_info.get("crs")
    transform_values = projection_info.get("transform")

    if (
        not crs
        or not isinstance(transform_values, list)
        or len(transform_values) != 6
    ):
        raise RuntimeError(
            f"Invalid native projection metadata for {asset_id}."
        )

    pixel_coordinates = ee.Image.pixelCoordinates(
        projection
    )

    sampled_image = image.addBands(pixel_coordinates)

    feature = (
        sampled_image
        .sample(
            region=point,
            projection=projection,
            numPixels=1,
            geometries=True,
        )
        .first()
        .getInfo()
    )

    if not feature or not feature.get("properties"):
        raise RuntimeError(
            f"No CHIRPS pixel returned for {asset_id} on {start}."
        )

    properties = feature["properties"]

    value = properties.get("precipitation")
    pixel_x = properties.get("x")
    pixel_y = properties.get("y")

    if value is None or pixel_x is None or pixel_y is None:
        raise RuntimeError(
            f"Missing precipitation or pixel coordinates "
            f"for {asset_id} on {start}."
        )

    value = float(value)
    pixel_x = int(round(float(pixel_x)))
    pixel_y = int(round(float(pixel_y)))

    if not math.isfinite(value) or value < 0:
        raise RuntimeError(
            f"Invalid CHIRPS precipitation value: {value}"
        )

    a, b, c, d, e, f = [
        float(number)
        for number in transform_values
    ]

    native_transform = Affine(
        a, b, c,
        d, e, f,
    )

    left, top = native_transform * (
        pixel_x,
        pixel_y,
    )

    one_pixel_transform = Affine(
        a, b, left,
        d, e, top,
    )

    return {
        "value_mm": value,
        "crs": crs,
        "native_transform": transform_values,
        "pixel_x": pixel_x,
        "pixel_y": pixel_y,
        "one_pixel_transform": list(
            one_pixel_transform
        )[:6],
        "asset_id": asset_id,
        "date": start,
    }


def write_one_pixel_geotiff(
    path: Path,
    pixel: dict,
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    transform = Affine(
        *pixel["one_pixel_transform"]
    )

    profile = {
        "driver": "GTiff",
        "width": 1,
        "height": 1,
        "count": 1,
        "dtype": "float64",
        "crs": pixel["crs"],
        "transform": transform,
        "compress": "deflate",
    }

    with rasterio.open(
        path,
        "w",
        **profile,
    ) as dataset:

        dataset.write(
            np.array(
                [[pixel["value_mm"]]],
                dtype=np.float64,
            ),
            1,
        )

    with rasterio.open(path) as dataset:

        if dataset.count != 1:
            raise AssertionError(
                "Generated GeoTIFF must contain one band."
            )

        if dataset.crs is None:
            raise AssertionError(
                "Generated GeoTIFF has no CRS."
            )

        sample = next(
            dataset.sample(
                [(LONGITUDE, LATITUDE)],
                indexes=1,
                masked=True,
            ),
            None,
        )

        if sample is None:
            raise AssertionError(
                "Generated GeoTIFF returned no point sample."
            )

        sampled_value = sample[0]

        if np.ma.is_masked(sampled_value):
            raise AssertionError(
                "Generated GeoTIFF point is NoData."
            )

        if not math.isclose(
            float(sampled_value),
            pixel["value_mm"],
            rel_tol=0.0,
            abs_tol=1e-9,
        ):
            raise AssertionError(
                "GeoTIFF value differs from Earth Engine value."
            )


def main() -> None:

    initialize_earth_engine()

    report = {
        "dataset": "CHIRPS",
        "version": "3.0",
        "source_provider": "UCSB Climate Hazards Center",
        "access_method": (
            "Google Earth Engine public CHIRPS v3 catalog"
        ),
        "materialization": (
            "One-cell GeoTIFF created from the actual "
            "Earth Engine CHIRPS pixel value."
        ),
        "original_chc_binary_downloaded": False,
        "test_coordinate": {
            "longitude": LONGITUDE,
            "latitude": LATITUDE,
        },
        "daily_interpretation": (
            "Daily CHIRPS values are derived daily products; "
            "they are not independent daily station observations."
        ),
        "product_interpretation": {
            "sat": (
                "CHIRPS v3 DAILY_SAT, IMERG-based daily product."
            ),
            "rnl": (
                "CHIRPS v3 DAILY_RNL, ERA5-based daily product."
            ),
            "note": (
                "SAT and RNL are alternative daily distributions "
                "of pentad totals, not independent observations."
            ),
        },
        "records": [],
    }

    with TemporaryDirectory(
        prefix="rootpulse-chirps-gee-"
    ) as temporary_directory:

        root = Path(temporary_directory)

        manifest_path = root / "manifest.csv"
        geometry_path = root / "test_point.geojson"

        geometry_path.write_text(
            json.dumps({
                "type": "Point",
                "coordinates": [
                    LONGITUDE,
                    LATITUDE,
                ],
            }),
            encoding="utf-8",
        )

        manifest_rows = []

        for product, asset_id in PRODUCTS.items():

            for day in DATES:

                print(
                    f"\nReading {product} for {day.isoformat()}",
                    flush=True,
                )

                pixel = get_real_pixel(
                    asset_id,
                    day,
                )

                filename = (
                    f"chirps-v3-{product}-"
                    f"{day.strftime('%Y%m%d')}.tif"
                )

                relative_path = (
                    f"{product}/{day.year}/{filename}"
                )

                raster_path = root / relative_path

                write_one_pixel_geotiff(
                    raster_path,
                    pixel,
                )

                manifest_rows.append({
                    "date": day.isoformat(),
                    "product": product,
                    "stage": "final",
                    "raster_path": relative_path,
                })

                report["records"].append({
                    "date": day.isoformat(),
                    "product": product,
                    "asset_id": asset_id,
                    "earth_engine_pixel_value_mm": (
                        pixel["value_mm"]
                    ),
                    "native_crs": pixel["crs"],
                    "native_transform": (
                        pixel["native_transform"]
                    ),
                    "pixel_coordinates": {
                        "x": pixel["pixel_x"],
                        "y": pixel["pixel_y"],
                    },
                    "materialized_geotiff": relative_path,
                    "materialized_geotiff_sha256": (
                        sha256_file(raster_path)
                    ),
                    "materialized_geotiff_size_bytes": (
                        raster_path.stat().st_size
                    ),
                })

                print(
                    f"Pixel value: {pixel['value_mm']} mm",
                    flush=True,
                )

        if len(report["records"]) != 6:
            raise AssertionError(
                "Expected six CHIRPS pixel records."
            )

        with manifest_path.open(
            "w",
            encoding="utf-8",
            newline="",
        ) as stream:

            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    "date",
                    "product",
                    "stage",
                    "raster_path",
                ],
            )

            writer.writeheader()
            writer.writerows(manifest_rows)

        processed = process_manifest(
            root,
            manifest_path,
            geometry_path,
        )

        if len(processed) != 6:
            raise AssertionError(
                f"Expected 6 processed records, got {len(processed)}."
            )

        expected_values = {
            (
                item["date"],
                item["product"],
            ): item["earth_engine_pixel_value_mm"]
            for item in report["records"]
        }

        for record in processed:

            if record["valid_pixel_count"] != 1:
                raise AssertionError(
                    "Expected one valid pixel for "
                    f"{record['date']} {record['product']}."
                )

            actual = record["precipitation_mean_mm"]

            if actual is None or not math.isfinite(actual):
                raise AssertionError(
                    "Invalid processor precipitation result."
                )

            expected = expected_values[
                (
                    record["date"],
                    record["product"],
                )
            ]

            if not math.isclose(
                actual,
                expected,
                rel_tol=0.0,
                abs_tol=1e-9,
            ):
                raise AssertionError(
                    "Processor output does not match "
                    "Earth Engine source pixel."
                )

        report["processor_validation"] = {
            "status": "passed",
            "processed_record_count": len(processed),
            "source_to_processor_value_check": "passed",
            "results": processed,
        }

    REPORT_PATH.write_text(
        json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )

    print(
        "\nCHIRPS v3 Earth Engine integration test passed.",
        flush=True,
    )

    print(
        f"Report: {REPORT_PATH.resolve()}",
        flush=True,
    )


if __name__ == "__main__":
    main()
