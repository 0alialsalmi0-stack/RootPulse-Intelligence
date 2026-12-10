# RootPulse Intelligence

## Smart Irrigation and Agricultural Intelligence — Hadramout, Yemen

RootPulse is an independent, Arabic-first agricultural intelligence application. Its intended architecture combines farm records, documented crop and soil references, meteorological inputs, satellite observations, and traceable crop-water calculations. It is being developed for Hadramout first, with a region-independent scientific core.

The application is not yet a field-validated irrigation advisory service. Software tests, successful data retrieval, scientific reference values, and field validation are distinct forms of evidence and must never be conflated.

## Verified implementation status

PR #6 ([merged](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/pull/6) on 2026-12-10) is now included in `main`. Its changes stabilize the Android JVM test/build workflow and add a validated Open-Meteo ET0 evidence adapter. Follow-on weather-to-crop assessment work is being developed on `feat/weather-irrigation-assessment-2026-12-10` through a separate pull request.

### Android application

Implemented on the development branch:

- Installable Android application module and Arabic right-to-left home screen.
- Farm creation form with crop selection from the bundled Arabic/English reference catalogue and local SQLite persistence.
- Create, read, list, and delete operations in the local farm repository.
- Schema version 2 migration that preserves legacy soil values as unverified.
- Explicit missing-value handling and provenance for user-entered soil water-retention values.
- Java unit tests and Robolectric-backed JVM tests for local persistence.

Current boundary: farm records are not yet connected end-to-end to live weather, satellite-derived indicators, daily water-balance updates, or farmer-facing irrigation advice. Editing farms, multiple field polygons, GPS capture, mapping, import/export, event history, and secure synchronization remain outstanding.

### Scientific calculation layer

Implemented components include FAO-56 Penman–Monteith reference evapotranspiration, crop evapotranspiration, crop coefficient and depletion-fraction resolvers, root-zone water-balance calculations, and a reference-driven assessment layer.

The reference-driven assessment deliberately does not authorize operational irrigation recommendations. `WeatherDrivenCropAssessment` now passes validated Open-Meteo forecast ET0 evidence into the existing ETc and root-zone balance engines when the caller separately supplies effective rainfall and net irrigation. It exposes raw precipitation for traceability but never substitutes it for effective rainfall. This is a calculation bridge only, not a farmer-facing recommendation or a field-validated workflow. Soil water-retention values, selected root depth, crop stage, crop management scenario, and rainfall semantics must be supported by evidence. A value entered by a user remains unverified unless a separate verification process proves otherwise.

### Agricultural reference data

The repository includes crop, soil, irrigation, data-source, and Hadramout agroecological reference catalogues. Catalog entries are not equivalent to locally calibrated measurements. Missing values must remain missing; crop-stage durations, root depth, Kc, soil hydraulic properties, and irrigation efficiency must not be filled with undocumented defaults.

### Weather, rainfall, and Earth observation

The backend contains separate integrations for:

- CHIRPS v3 final daily COG extraction (`rnl` and `sat` products).
- ClimateSERV CHIRPS v2.0 lineage.
- Open-Meteo Historical precipitation.
- Copernicus Data Space STAC discovery for Sentinel-1 GRD and Sentinel-2 L2A.

The Copernicus integration currently discovers acquisition metadata; it does not yet process Sentinel-2 bands into NDVI/NDMI or Sentinel-1 data into calibrated backscatter or soil-moisture proxies. Successful retrieval is not validation of the scientific accuracy of the product. Raw precipitation is not effective rainfall.

### Backend API

A FastAPI rainfall and Earth-observation API exists with documented request contracts, request identifiers, bounded date ranges, and bearer-token protection for protected endpoints. The service has not been deployed. A single static shared API token must not be embedded in the Android APK; secure app authentication and backend-mediated credentials are required before production connectivity.

## Current CI evidence

Latest merged-main CI evidence: [run 48456442409](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/48456442409), commit `18c3e4d0056dde31e42eb0f7b82285678cde9f85`, completed with conclusion `success` on 2026-12-10. The Android Unit Tests and APK Build check passed, including unit tests, Debug APK assembly, Gradle verification, and artifact upload. The emulator instrumentation job was removed from this workflow; SQLite repository coverage now runs with Robolectric on the JVM. A successful Debug APK build does not mean the application is release-signed, production-ready, or field-validated.

The backend test suite previously recorded 74 passing tests. Re-run it against the current branch before treating that count as current evidence.

## Architecture and data-quality rules

1. Keep Android, scientific calculations, provider adapters, and backend contracts separated.
2. Preserve source, retrieval/acquisition time, processing time, units, spatial/temporal resolution, and quality flags for external data.
3. Keep CHIRPS v2, CHIRPS v3, Open-Meteo, and other rainfall providers distinct; do not silently substitute or blend them.
4. Keep raw precipitation separate from effective rainfall. Effective rainfall stays unknown until a documented method and required inputs are available.
5. Distinguish measured, laboratory-derived, published-reference, remote-sensing-estimated, and user-entered-unverified values.
6. Never infer root-zone soil moisture directly from NDVI or a generic satellite vegetation signal.
7. Never recommend pump runtime without a verified total flow rate and consistent units.
8. Do not issue precise irrigation quantities when required crop, soil, weather, rooting-depth, or irrigation inputs are absent or unverified.
9. Run network work off the Android main thread and provide explicit stale/offline/error states.
10. Do not claim local validation without a documented field protocol and independent observations.

## Remaining implementation gates

The authoritative task-by-task register is [docs/IMPLEMENTATION_GAP_REGISTER_AR.md](docs/IMPLEMENTATION_GAP_REGISTER_AR.md). The major workstreams are:

1. Extend farm/field data workflows, validation, editing, mapping, and offline export/import.
2. Implement a typed, provenance-preserving weather ingestion and cache layer with caching, retries, and explicit offline/stale states.
3. Complete quality-gated integration from weather evidence through plot-level assessment; the Open-Meteo-to-ETc/root-zone calculation bridge is implemented on the active feature branch, but plot UI, full provenance bundle, and farmer workflow remain outstanding.
5. Implement documented Sentinel-2 band access, cloud/shadow masking, NDVI/NDMI, and quality-aware time series.
6. Implement Sentinel-1 processing only with a documented calibration, terrain-correction, and interpretation pipeline.
7. Review every crop/soil/irrigation reference entry and close unsupported or ambiguous values.
8. Deploy and secure the backend only after authentication, rate limits, privacy, and operational monitoring are designed.
9. Validate calculations and products against Hadramout field observations and qualified agronomic review.
10. Prepare signed release builds, privacy disclosures, backup policy, and operational documentation.

## Build and test

The CI workflow is the current authoritative build path. Typical local Gradle commands:

```bash
./gradlew :android:rootpulse:testDebugUnitTest
./gradlew :android:rootpulse:assembleDebug
./gradlew :android:rootpulse:check
./gradlew :android:rootpulse:testDebugUnitTest
```

Backend tests (from `backend/chirps`):

```bash
python -m pip install -r requirements.txt
pytest -q
```

## Repository

https://github.com/0alialsalmi0-stack/RootPulse-Intelligence

## Project status

Active development. Not production-ready. Not field-validated. No operational irrigation recommendations are currently authorized.
