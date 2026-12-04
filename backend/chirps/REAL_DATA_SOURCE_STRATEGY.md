
# RootPulse Rainfall Data Sources

## Primary CHIRPS access without Google

The live integration test uses the SERVIR ClimateSERV
public API.

Its regular catalog identifies datatype 0 as UCSB
CHIRPS daily rainfall, available from 1981 to
near-present.

Requests are submitted asynchronously, progress is
polled, and daily records are retrieved by job ID.

ClimateSERV does not expose a dependable dataset
version field in every response.

The endpoint lineage is documented as CHIRPS v2.0.
RootPulse must not label these records as CHIRPS v3.

## Independent comparison source

Open-Meteo Historical Weather API is queried
separately for daily precipitation_sum.

It is gridded weather reanalysis/model data,
not CHIRPS.

It is retained as a comparison source and is never
silently substituted into a CHIRPS record.

## Scientific and operational controls

- Preserve provider, dataset, endpoint lineage,
  date range, coordinates, units, missing values,
  and request identifier.
- Preserve missing values as null.
- Never convert NoData into zero rainfall.
- Reject non-finite and negative rainfall values,
  except documented NoData sentinels.
- Require complete daily date coverage.
- Do not treat different rainfall products as
  identical observations.
- The current live test validates one Hadramout
  point and a short historical interval.
- It does not validate all of Hadramout, polygon
  aggregation, CHIRPS v3, or field-gauge accuracy.
- The existing GeoTIFF processor remains separate
  and unchanged.
- No Google Earth Engine credentials are required.

## GitHub Actions

No Google Cloud project, service account,
Earth Engine API, or GitHub Secrets are required.
