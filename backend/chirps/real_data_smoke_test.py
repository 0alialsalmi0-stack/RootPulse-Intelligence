
from __future__ import annotations

import csv
import hashlib
import json
import time
import urllib.request

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio

from processor import process_manifest


BASE_URL = (
    "https://data.chc.ucsb.edu/products/"
    "CHIRPS/v3.0/daily/final"
)

DATES = [
    date(2025, 11, 1),
    date(2025, 11, 2),
    date(2025, 11, 3),
]

PRODUCTS = ["sat", "rnl"]

LONGITUDE = 49.124
LATITUDE = 14.543

REPORT_PATH = Path("real_data_report.json")


def sha256_file(path: Path) -> str:

    digest = hashlib.sha256()

    with path.open("rb") as stream:

        for chunk in iter(
            lambda: stream.read(1024 * 1024),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def download_file(
    url: str,
    destination: Path,
) -> None:

    last_error = None

    for attempt in range(3):

        temporary = destination.with_suffix(".download")

        try:

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "RootPulse-Intelligence/1.0"
                },
            )

            with urllib.request.urlopen(
                request,
                timeout=90,
            ) as response:

                status = getattr(response, "status", 200)

                if status != 200:
                    raise RuntimeError(
                        f"Unexpected HTTP status: {status}"
                    )

                with temporary.open("wb") as output:

                    while True:

                        chunk = response.read(
                            1024 * 1024
                        )

                        if not chunk:
                            break

                        output.write(chunk)

            if not temporary.is_file():
                raise RuntimeError(
                    "Downloaded file is missing."
                )

            if temporary.stat().st_size < 10_000:
                raise RuntimeError(
                    "Downloaded file is unexpectedly small."
                )

            temporary.replace(destination)

            return

        except Exception as exc:

            last_error = exc

            if temporary.exists():
                temporary.unlink()

            if attempt < 2:
                time.sleep(2 ** attempt)

    raise RuntimeError(
        f"Download failed: {url}"
    ) from last_error


def inspect_raster(path: Path) -> dict:

    with rasterio.open(path) as dataset:

        if dataset.count != 1:
            raise AssertionError(
                f"Expected one raster band: {path.name}"
            )

        if dataset.crs is None:
            raise AssertionError(
                f"Raster CRS is missing: {path.name}"
            )

        if dataset.crs.to_epsg() != 4326:
            raise AssertionError(
                f"Expected EPSG:4326, got {dataset.crs}"
            )

        resolution_x = abs(dataset.transform.a)
        resolution_y = abs(dataset.transform.e)

        if not (
            0.045 <= resolution_x <= 0.055
            and 0.045 <= resolution_y <= 0.055
        ):
            raise AssertionError(
                "Unexpected CHIRPS grid resolution: "
                f"{resolution_x}, {resolution_y}"
            )

        if not (
            dataset.bounds.left <= LONGITUDE
            <= dataset.bounds.right
            and dataset.bounds.bottom <= LATITUDE
            <= dataset.bounds.top
        ):
            raise AssertionError(
                "Test coordinate is outside raster bounds."
            )

        sample = next(
            dataset.sample(
                [(LONGITUDE, LATITUDE)],
                indexes=1,
                masked=True,
            )
        )

        sample_value = sample[0]

        # Handles both scalar and array-style masks.
        if np.ma.is_masked(sample_value):
            raise AssertionError(
                f"NoData at test coordinate: {path.name}"
            )

        value = float(sample_value)

        if not np.isfinite(value):
            raise AssertionError(
                f"Non-finite precipitation: {path.name}"
            )

        if value < 0:
            raise AssertionError(
                f"Negative precipitation: {path.name}"
            )

        return {
            "crs": dataset.crs.to_string(),
            "resolution_degrees": [
                resolution_x,
                resolution_y,
            ],
            "bounds": [
                dataset.bounds.left,
                dataset.bounds.bottom,
                dataset.bounds.right,
                dataset.bounds.top,
            ],
            "nodata": dataset.nodata,
            "width": dataset.width,
            "height": dataset.height,
            "sample_precipitation_mm": value,
            "sha256": sha256_file(path),
            "file_size_bytes": path.stat().st_size,
        }


def main() -> None:

    report = {
        "dataset": "CHIRPS",
        "version": "3.0",
        "stage": "final",
        "test_coordinate": {
            "longitude": LONGITUDE,
            "latitude": LATITUDE,
        },
        "daily_interpretation": (
            "Daily values are pentad-disaggregated estimates, "
            "not independent daily station observations."
        ),
        "records": [],
    }

    with TemporaryDirectory(
        prefix="rootpulse-chirps-"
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

        for product in PRODUCTS:

            for day in DATES:

                year = day.strftime("%Y")

                filename = (
                    f"chirps-v3.0.{product}."
                    f"{day.strftime('%Y.%m.%d')}.tif"
                )

                relative_path = (
                    f"{product}/{year}/{filename}"
                )

                destination = root / relative_path

                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                url = (
                    f"{BASE_URL}/{product}/"
                    f"{year}/{filename}"
                )

                print(f"Downloading: {url}")

                download_file(
                    url,
                    destination,
                )

                raster_metadata = inspect_raster(
                    destination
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
                    "download_url": url,
                    "metadata": raster_metadata,
                })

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
                f"Expected 6 processed records, got {len(processed)}"
            )

        for record in processed:

            if record["valid_pixel_count"] != 1:
                raise AssertionError(
                    "Expected one valid pixel for point extraction."
                )

            if record["precipitation_mean_mm"] is None:
                raise AssertionError(
                    "Precipitation result is unexpectedly null."
                )

            if record["precipitation_mean_mm"] < 0:
                raise AssertionError(
                    "Negative precipitation result."
                )

        report["processor_validation"] = {
            "status": "passed",
            "processed_record_count": len(processed),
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
        "CHIRPS original-data integration test passed."
    )

    print(
        f"Report: {REPORT_PATH.resolve()}"
    )


if __name__ == "__main__":
    main()
