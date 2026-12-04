
from __future__ import annotations

import csv
import hashlib
import json
import random
import time
import urllib.error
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

DOWNLOAD_ATTEMPTS = 5
DOWNLOAD_TIMEOUT_SECONDS = 180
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


def download_file(url: str, destination: Path) -> None:
    """
    Download from the official CHC server.
    Retries transient connection and server errors.
    Keeps incomplete downloads out of the final path.
    """

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = destination.with_name(
        destination.name + ".download"
    )

    last_error = None

    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            if temporary.exists():
                temporary.unlink()

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": (
                        "RootPulse-Intelligence/1.1 "
                        "(CHIRPS v3 data validation)"
                    ),
                    "Accept": "image/tiff,application/octet-stream,*/*",
                    "Connection": "close",
                },
            )

            print(
                f"Download attempt {attempt}/"
                f"{DOWNLOAD_ATTEMPTS}: {url}",
                flush=True,
            )

            with urllib.request.urlopen(
                request,
                timeout=DOWNLOAD_TIMEOUT_SECONDS,
            ) as response:

                status = getattr(response, "status", 200)

                if status != 200:
                    raise RuntimeError(
                        f"Unexpected HTTP status: {status}"
                    )

                expected_size = response.headers.get(
                    "Content-Length"
                )

                expected_size = (
                    int(expected_size)
                    if expected_size and expected_size.isdigit()
                    else None
                )

                downloaded = 0

                with temporary.open("wb") as output:
                    while True:
                        chunk = response.read(CHUNK_SIZE)

                        if not chunk:
                            break

                        output.write(chunk)
                        downloaded += len(chunk)

                        if downloaded % (20 * CHUNK_SIZE) < CHUNK_SIZE:
                            print(
                                f"Downloaded {downloaded:,} bytes",
                                flush=True,
                            )

            if not temporary.is_file():
                raise RuntimeError(
                    "Temporary download file was not created."
                )

            actual_size = temporary.stat().st_size

            if actual_size < 10_000:
                raise RuntimeError(
                    f"File is too small: {actual_size} bytes"
                )

            if (
                expected_size is not None
                and actual_size != expected_size
            ):
                raise RuntimeError(
                    "Incomplete download: "
                    f"expected {expected_size} bytes, "
                    f"received {actual_size} bytes"
                )

            # Confirm that the downloaded file is a readable raster.
            with rasterio.open(temporary) as dataset:
                if dataset.count != 1:
                    raise RuntimeError(
                        "Downloaded raster has an unexpected band count."
                    )

                if dataset.crs is None:
                    raise RuntimeError(
                        "Downloaded raster has no CRS."
                    )

                if dataset.width <= 0 or dataset.height <= 0:
                    raise RuntimeError(
                        "Downloaded raster dimensions are invalid."
                    )

            temporary.replace(destination)

            print(
                f"Download completed: {destination.name} "
                f"({actual_size:,} bytes)",
                flush=True,
            )

            return

        except urllib.error.HTTPError as exc:
            last_error = exc

            # Do not retry permanent client errors.
            if 400 <= exc.code < 500 and exc.code not in {
                408, 425, 429
            }:
                raise RuntimeError(
                    f"Permanent HTTP error {exc.code}: {url}"
                ) from exc

            retry_after = exc.headers.get("Retry-After")
            delay = None

            if retry_after:
                try:
                    delay = min(float(retry_after), 180)
                except ValueError:
                    delay = None

            print(
                f"HTTP error {exc.code}: {exc.reason}",
                flush=True,
            )

        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            OSError,
            RuntimeError,
        ) as exc:
            last_error = exc
            delay = None

            print(
                f"Download error: {type(exc).__name__}: {exc}",
                flush=True,
            )

        except Exception as exc:
            last_error = exc
            delay = None

            print(
                f"Unexpected download error: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )

        finally:
            if temporary.exists():
                temporary.unlink()

        if attempt < DOWNLOAD_ATTEMPTS:
            if delay is None:
                delay = min(15 * (2 ** (attempt - 1)), 120)

            delay += random.uniform(0, 5)

            print(
                f"Retrying after {delay:.1f} seconds...",
                flush=True,
            )

            time.sleep(delay)

    raise RuntimeError(
        f"Download failed after {DOWNLOAD_ATTEMPTS} attempts: {url}"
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

        bounds = dataset.bounds

        if not (
            bounds.left <= LONGITUDE <= bounds.right
            and bounds.bottom <= LATITUDE <= bounds.top
        ):
            raise AssertionError(
                "Test coordinate is outside raster bounds."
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
                f"No raster sample returned: {path.name}"
            )

        sample_value = sample[0]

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
                bounds.left,
                bounds.bottom,
                bounds.right,
                bounds.top,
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
        "source": "Climate Hazards Center, UC Santa Barbara",
        "test_coordinate": {
            "longitude": LONGITUDE,
            "latitude": LATITUDE,
        },
        "daily_interpretation": (
            "Daily values are pentad-disaggregated estimates, "
            "not independent daily station observations."
        ),
        "product_interpretation": {
            "sat": "Daily disaggregation using IMERG Late V07.",
            "rnl": "Daily disaggregation using ERA5.",
            "note": (
                "sat and rnl are alternative daily distributions "
                "of pentad totals, not independent observations."
            ),
        },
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

                url = (
                    f"{BASE_URL}/{product}/"
                    f"{year}/{filename}"
                )

                print(
                    f"\nValidating {product} for {day.isoformat()}",
                    flush=True,
                )

                download_file(url, destination)

                raster_metadata = inspect_raster(destination)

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

        if len(report["records"]) != 6:
            raise AssertionError(
                "Expected six original CHIRPS files."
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
                f"Expected 6 processed records, got {len(processed)}"
            )

        for record in processed:

            if record["valid_pixel_count"] != 1:
                raise AssertionError(
                    "Expected one valid pixel for point extraction: "
                    f"{record['date']} {record['product']}"
                )

            value = record["precipitation_mean_mm"]

            if value is None:
                raise AssertionError(
                    "Precipitation result is null: "
                    f"{record['date']} {record['product']}"
                )

            if not np.isfinite(value) or value < 0:
                raise AssertionError(
                    "Invalid precipitation result: "
                    f"{record['date']} {record['product']}"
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
        "\nCHIRPS original-data integration test passed.",
        flush=True,
    )

    print(
        f"Report: {REPORT_PATH.resolve()}",
        flush=True,
    )


if __name__ == "__main__":
    main()
