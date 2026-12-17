# RootPulse rainfall data sources

## Primary historical rainfall source: direct CHIRPS v3

RootPulse uses the Climate Hazards Center's official CHIRPS v3 daily-final archive as its primary historical rainfall source when daily rainfall is required.

- For direct downloads, CHC publishes daily GeoTIFF files using the directory pattern daily/final/{rnl|sat}/{year}/ and the filename pattern chirps-v3.0.{rnl|sat}.{YYYY.MM.DD}.tif.
- For remote GDAL/Rasterio window reads, CHC documents a Cloud Optimized GeoTIFF variant under daily/final/{rnl|sat}/cogs/{year}/ with the filename chirps-v3.0.{rnl|sat}.{YYYY.MM.DD}.cog. RootPulse uses this remote-read COG endpoint.
- The remote COG reader sets GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR and CPL_VSIL_CURL_ALLOWED_EXTENSIONS=.tif,.cog before opening a raster to avoid unnecessary directory listings.
- The reader identifies itself with a project-specific GDAL HTTP User-Agent containing the repository contact URL.
- rnl daily allocation uses ECMWF ERA5 daily precipitation to partition CHIRPS v3 pentadal totals.
- sat daily allocation uses NASA IMERG Late V07 daily precipitation to partition the same pentadal totals.
- The two daily products share pentadal totals but can allocate rainfall differently among days.
- CHIRPS v3 is fundamentally a pentadal/monthly product; daily values are disaggregated, not independent daily gauge-blended observations.
- A successful request validates transport and extraction for the tested point/date only; it does not establish field-gauge accuracy.

Do not confuse the direct-download .tif archive with the separate remote-read COG path. Do not remove the /cogs/ segment or change the .cog extension when using the documented remote COG endpoint.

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