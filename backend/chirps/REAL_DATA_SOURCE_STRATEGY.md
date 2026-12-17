# RootPulse rainfall data sources

## Primary historical rainfall source: direct CHIRPS v3

RootPulse uses the Climate Hazards Center's official CHIRPS v3 daily-final GeoTIFF archive as its primary historical rainfall source when daily rainfall is required.

- Official directory pattern: https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/{rnl|sat}/{year}/
- Official filename pattern: chirps-v3.0.{rnl|sat}.{YYYY.MM.DD}.tif
- rnl daily allocation uses ECMWF ERA5 daily precipitation to partition CHIRPS v3 pentadal totals.
- sat daily allocation uses NASA IMERG Late V07 daily precipitation to partition the same pentadal totals.
- The two daily products share pentadal totals but can allocate rainfall differently among days.
- CHIRPS v3 is fundamentally a pentadal/monthly product; daily values are disaggregated, not independent daily gauge-blended observations.
- Direct remote reads use GDAL/Rasterio byte-range access. A successful request validates transport and extraction for the tested point/date only; it does not establish field-gauge accuracy.

The implementation must follow the official .tif directory and filename pattern. Do not add undocumented /cogs/ path segments or .cog extensions to the v3 daily-final URL.

## Separate comparison sources

### ClimateSERV legacy

ClimateSERV is maintained as a separate legacy comparison source with CHIRPS v2 lineage. It is not a fallback for CHIRPS v3 and its records must never be relabelled as v3.

### Open-Meteo

Open-Meteo historical/reanalysis data is queried separately as an independent model comparison. It is not CHIRPS and must not be substituted into CHIRPS records. Non-commercial free API mode and CC BY 4.0 attribution requirements remain explicit.

## Scientific and operational controls

- Preserve provider, dataset/version, product lineage, dates, coordinates, units, missing values, raster metadata and request provenance.
- Preserve NoData as missing; never convert it to zero rainfall.
- Reject non-finite and negative rainfall values, except documented NoData sentinels.
- Require complete daily date coverage before reporting a complete series.
- Do not treat different rainfall products as identical observations.
- Raw precipitation is not effective rainfall and is not an irrigation recommendation.
- The current live integration smoke test validates one Hadramout point and a short historical interval. It does not validate all of Hadramout, polygon-wide statistics, all CHIRPS dates, or field-gauge accuracy.
- Sentinel catalogue checks validate metadata discovery only; they do not validate satellite image downloads or index processing.
- No Google Earth Engine credentials are required for direct CHIRPS access.

## GitHub Actions

The chirps-real-data.yml workflow runs deterministic adapter tests and the direct CHIRPS v3 live point extraction, with ClimateSERV and Open-Meteo kept as separately labelled comparisons. It uploads a provenance report. A failed primary CHIRPS v3 check fails the workflow; optional comparison outages do not silently replace the primary source.