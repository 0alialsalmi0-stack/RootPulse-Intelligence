# RootPulse Intelligence

## Smart Irrigation and Agricultural Intelligence — Hadramout, Yemen

RootPulse is an independent, Arabic-first agricultural intelligence application. Its intended architecture combines farm records, documented crop and soil references, meteorological inputs, satellite observations, and traceable crop-water calculations. It is being developed for Hadramout first, with a region-independent scientific core.

The application is not yet a field-validated irrigation advisory service. Software tests, successful data retrieval, scientific reference values, and field validation are distinct forms of evidence and must never be conflated.

## Verified implementation status

The current stabilization and science-integration work is being developed on `fix/rootpulse-science-ci-2026-12-10` through [PR #6](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/pull/6). The PR remains open as a draft and has not been merged into `main`.

### Android application

Implemented on the development branch:

- Installable Android application module and Arabic right-to-left home screen.
- Farm creation form with crop selection from the bundled Arabic/English reference catalogue and local SQLite persistence.
- Create, read, list, and delete operations in the local farm repository.
- Schema version 2 migration that preserves legacy soil values as unverified.
- Explicit missing-value handling and provenance for user-entered soil water-retention values.
- Java unit tests and Android instrumentation tests for local persistence.

Current boundary: farm records are not yet connected end-to-end to live weather, satellite-derived indicators, daily water-balance updates, or farmer-facing irrigation advice. Editing farms, multiple field polygons, GPS capture, mapping, import/export, event history, and secure synchronization remain outstanding.

### Scientific calculation layer

Implemented components include FAO-56 Penman–Monteith reference evapotranspiration, crop evapotranspiration, crop coefficient and depletion-fraction resolvers, root-zone water-balance calculations, and a reference-driven assessment layer.

The reference-driven assessment deliberately does not authorize operational irrigation recommendations. Soil water-retention values, selected root depth, crop stage, crop management scenario, and rainfall semantics must be supported by evidence. A value entered by a user remains unverified unless a separate verification process proves otherwise.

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

The most recent inspected run for PR #6 is [48455326637](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/48455326637). It was cancelled during Android SDK setup, before Gradle unit tests, APK assembly, or Gradle verification began. Therefore this run provides no passing build/test evidence.

The workflow has since been changed to use the maintained Android SDK setup action and install the exact compile SDK/build-tools packages before running:
- Java unit tests, including Robolectric-backed SQLite repository tests.
- Debug APK assembly.
- Gradle verification.
- Debug APK artifact upload.

These steps must complete successfully on the current PR head before the Android branch can be marked CI-verified. A successful Debug APK build does not mean the application is release-signed, production-ready, or field-validated.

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

1. Finish and verify Android emulator persistence tests.
2. Complete farm/field data workflows, validation, editing, mapping, and offline export/import.
3. Implement a typed, provenance-preserving weather ingestion and cache layer.
4. Connect weather inputs to ET0 and the scientific assessment through explicit quality gates.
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
./gradlew :android:rootpulse:connectedDebugAndroidTest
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
