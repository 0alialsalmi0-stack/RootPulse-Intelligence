# RootPulse Rainfall Data Sources

## Primary CHIRPS v3 access without Google

The primary direct rainfall integration reads the Climate Hazards Center
(CHC) CHIRPS v3 daily-final raster archive using GDAL /vsicurl/ range reads.
The official daily archive layout is:

`daily/final/{rnl|sat}/{year}/chirps-v3.0.{product}.{YYYY.MM.DD}.tif`

The .tif files are Cloud Optimized GeoTIFFs. There is no `cogs/` path segment
in the official daily-final URL layout.

The two daily allocation products are kept separate:
- `rnl`: ERA5-based allocation of CHIRPS v3 pentadal totals.
- `sat`: IMERG Late V07-based allocation of CHIRPS v3 pentadal totals.

CHIRPS v3 daily values are disaggregated from pentadal totals and are not
independent daily gauge-blended observations. Prefer pentadal or monthly
aggregations where the scientific question permits.

## Independent comparison sources

ClimateSERV is retained as a separate legacy CHIRPS v2-lineage provider.
Open-Meteo Historical is a separate gridded weather/reanalysis comparison
source, not CHIRPS.

Neither provider is silently substituted for CHIRPS v3. A comparison provider
passing does not make the direct CHIRPS v3 integration pass.

## Scientific and operational controls

- Preserve provider, dataset, endpoint lineage, date range, coordinates, units,
  missing values, and request identifier.
- Preserve missing values as null.
- Never convert NoData into zero rainfall.
- Reject non-finite and negative rainfall values, except documented NoData sentinels.
- Require complete daily date coverage.
- Do not treat different rainfall products as identical observations.
- The live smoke test validates only the specific location and period it requests.
- It does not validate all of Hadramout, polygon aggregation, or field-gauge accuracy.
- CHIRPS v3 catalogue access does not prove that every requested daily asset is published.
- No Google Earth Engine credentials are required.

## GitHub Actions

The real-data workflow first runs the full deterministic unit/adapter suite,
then performs independent live checks for CHIRPS v3, ClimateSERV v2,
Open-Meteo, and Copernicus STAC. The generated JSON report preserves the
status of each source separately.
