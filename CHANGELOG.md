# Changelog

All notable changes to RootPulse Intelligence are documented here.

The project follows a staged development process. A feature is not considered complete until its implementation and relevant verification are recorded.

## [Unreleased]

### Step 23 — WaPOR Live Farm Polygon Acceptance Harness

Date: 2026-12-17

Status: Merged to `main` as `50f6529e6b466788d1743ebabaa51cd9d699c8a2`; backend and Android CI passed. The live polygon execution is recorded in Step 24 below.

- Added an opt-in live WaPOR v3 COG acceptance script requiring explicit GeoJSON, mapset and raster code.
- Independently recomputes zonal statistics through a separate Rasterio path and compares statistics, pixel counts, unit, scale, offset and geometry coverage.
- Requires temporal metadata and adequate spatial support; insufficient support fails acceptance.
- Does not treat WaPOR RSM as direct root-zone moisture or issue irrigation instructions.

### Step 24 — Public FTW Field Boundary and Live WaPOR Validation

Date: 2026-12-17

Status: Merged to `main` as `90016c633d54e4ace280dcfb9578a19a5f052de5`. The dedicated live workflow passed on the PR head (`5cc630513b36792f956c0c14f0e0c684e4adaf35`); the post-merge main-branch rerun is tracked separately.

- Downloaded and scanned the public Fields of The World Cambodia 2021 GeoParquet dataset (318,088 records); 318,081 valid Cambodia Polygon/MultiPolygon records passed geometry and geographic checks.
- Selected public research field `150484` (18.263 ha; boundary observation date 2021-08) for an explicit live WaPOR v3 polygon request. The dataset is CC BY 4.0 and is not a RootPulse farmer record or ownership evidence.
- L2 RSM daily returned no valid pixels for the tested candidates. The explicitly recorded L1 fallback selected `WAPOR-3.L1-RSM-D.2026-12-D1`, with temporal support 2026-12-01 through 2026-12-10.
- Three valid pixels intersected the selected polygon; valid-pixel fraction was 1.0 and geometry coverage was approximately 1.0. This is limited spatial support and must not be interpreted as field-calibrated accuracy.
- Independent Rasterio recomputation matched client mean (0.3836667), median (0.39), minimum (0.359), maximum (0.402), pixel counts, unit (%), scale factor (0.001), offset (0), and geometry coverage.
- WaPOR relative soil moisture remains a remote-sensing relative indicator, not direct volumetric root-zone moisture or field measurement. The result does not authorize irrigation recommendations.
- Evidence artifact: [rootpulse-ftw-wapor-live-acceptance](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/49965959463/artifacts/17075944554).

### Step 22 — Monthly Sentinel-2 Farm Time Series

Date: 2026-12-17

Status: Merged to `main` as `3fba9f00a81702d9711ef867cbc0074f806169a2`; Backend CI passed with 521 tests and Android CI passed including APK build and Gradle verification. Live multi-month farm-polygon processing remains a separate acceptance gate.

- Added bounded Copernicus STAC pagination restricted to the official HTTPS search endpoint, with duplicate-ID, date and cloud-cover validation.
- Added a farm Polygon/MultiPolygon endpoint selecting one lowest-cloud scene per calendar month, with newest-scene tie-break.
- Processes each Sentinel-2 L2A scene independently and preserves item ID, acquisition time, cloud metadata and NDVI/NDMI output.
- Missing months, failed scenes and catalogue truncation remain explicit; no cross-scene averaging or temporal gap filling.
- NDVI/NDMI are not root-zone moisture measurements and do not enable irrigation recommendations.

### Step 21 — Require Explicit Dated WaPOR Raster Selection

Date: 2026-12-17

Status: Merged to `main` as `2a64945c433890ea7e43a555de03476f1eed11e0`; Backend CI passed with 510 tests and Android CI passed.

- Made the raster code mandatory for farm-polygon summaries.
- Removed implicit selection of the last catalogue raster when the caller omits a dated raster identifier.
- Preserved temporal provenance and existing unit, scale, NoData and spatial-support safeguards.

### Step 20 — Preserve SoilGrids Quality Conflicts Through Root-zone Evidence

Date: 2026-12-17

Status: Merged to `main` as `b94a58a847bdf7c4e45092cd12c604596e29ba2b`; Backend and Android CI passed.

- Preserved conflicted depth-layer identity through crop/stage TAW, forecast sensitivity and historical spin-up.
- Excluded conflicted layers from TAW calculations and deferred when required root-depth evidence is conflicted.
- No substitution, interpolation, extrapolation or zero-filling was introduced.

### FAO-56 Stage-climate proposal superseded

Date: 2026-12-17

- Closed PR #44 because `main` already contains the newer FAO-56 Revised Edition 2025 climate-adjusted Kc implementation.
- The current implementation requires complete stage-period climate means; provisional stage-to-date means are not eligible for Kc adjustment.


### Step 19 — Correct WaPOR v3 Resolution and Coverage Metadata

Date: 2026-12-17

- Corrected WaPOR v3 Level 1 from the WaPOR v2 specification (250 m, Africa/Near East) to the current v3 specification: global coverage at 300 m.
- Recorded v3 temporal coverage from 2018 onward, with variable-dependent daily/dekadal/monthly/seasonal/annual products.
- Clarified Level 2 as 100 m selected national/river-basin coverage and added Level 3 as 20 m for selected irrigation schemes/sub-basins only.
- Kept all levels subject to live catalogue footprint checks before farm use.


### Step 18 — FAO WaPOR v3 Farm Polygon Connector (Initial Backend Implementation)

Date: 2026-12-17

Status: Implemented on `feat/wapor-v3-farm-water-observations`; backend CI and live Hadramaut acceptance remain pending.

- Added bounded WaPOR v3 mapset/raster catalogue discovery with HTTPS host allowlists and pagination limits.
- Added a farm Polygon/MultiPolygon summary processor for WaPOR COG rasters, including WGS84-to-raster CRS transformation and zonal statistics.
- Requires a trustworthy unit and scale/offset metadata; rejects integer rasters without an explicit scale.
- Returns valid-pixel coverage and spatial-support status and labels all outputs REMOTE_SENSING_ESTIMATE, not field or root-zone measurements.
- Added protected API endpoints for mapset discovery and per-farm polygon summaries.
- Added mocked catalogue tests and local GeoTIFF fixture tests. Live COG access and metadata interpretation for Hadramaut remain to be verified.
- No quantitative irrigation recommendation is enabled by this connector.


### Step 17 — Multi-source Agricultural Data Foundation

Date: 2026-12-17

Status: Implemented on `feat/multi-source-agro-intelligence-foundation`; awaiting backend CI and review.

- Added a versioned catalogue of free/open weather, rainfall, soil, evapotranspiration, satellite, crop-calendar, agroecological and crop-water-model sources.
- Recorded spatial/temporal coverage, access method, license/terms, integration status and scientific limitations for each source.
- Added a validated Python registry loader and public metadata endpoint `GET /v1/data-sources`.
- Added Arabic implementation plan and staged acceptance criteria.
- No new external data connector or irrigation recommendation is claimed by this foundation step. WaPOR v3 L1 is the next live integration target.

### Step 16 — Periodic Farm Weather Refresh and Farmer-facing Summary

Date: 2026-12-17

Status: Merged to `main` as `4628dec8f61818f48ff2f863ced68735e969a7eb`; user confirmed successful physical-device weather retrieval/refresh; final copy changes passed Android CI run `49916694774`.

- Added periodic six-hour WorkManager weather refresh and per-farm durable snapshots.
- Simplified farmer-facing weather text and update age labels; retained last valid cached data after refresh failure.
- No irrigation recommendations or hazard alerts were added.


#### Step 16 implementation details — Periodic Farm Weather Refresh and Durable Local Snapshots

Date: 2026-12-16

Status: Implemented on `feat/background-weather-refresh`; Android CI passed on commit `c630500f0a45c30f992c1049fde279df53cbbbd7` in run [49911131414](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/49911131414). Physical-device acceptance remains open.

- Added AndroidX WorkManager scheduling for a unique six-hour periodic refresh requiring a connected network.
- Added a background worker that refreshes forecasts only for farms with saved coordinates and preserves prior snapshots when a provider request fails.
- Added a versioned per-farm local snapshot cache with source identifier, retrieval timestamp, farm-local date/timezone, ET0 estimate, raw precipitation, and available temperature bounds.
- Updated the farm card to display the cached forecast and retrieval time, distinguish snapshots older than 24 hours, and avoid an unnecessary app-open request when the cache is recent.
- Kept raw precipitation distinct from effective rainfall and retained the ESTIMATED / WEATHER_MODEL_FORECAST classification.
- No notifications, risk alerts, irrigation volumes, or operational instructions are generated by this step.

Acceptance still requires successful Android CI and physical-device checks for background execution, network constraints, cache display, and deletion behavior.

## [Unreleased]

### Step 15 — Farmer Plot Boundary, GPS Recovery, and Weather Anchor

Date: 2026-12-16

Status: Implemented on `feat/sentinel2-processing-pipeline`; latest Android and backend CI verification is running. Physical-device acceptance is still required.

#### Technical changes

- Replaced the archived osmdroid map dependency with MapLibre Native 13.6.1 and the MapLibre Annotation Plugin 4.0.0, using the OpenFreeMap Liberty style and visible map attribution.
- Requests foreground location permission immediately on boundary-screen entry, without waiting for map style loading; retries location acquisition after permission grant or return from Android Location Settings.
- Keeps saved farm coordinates as the initial boundary proposal anchor; the handset's current location does not overwrite a saved farm position.
- Rejects stale, invalid, or worse-than-20-metre GPS samples during perimeter-walk capture.
- Adds map-style failure messaging and an in-app retry button; existing polygon vertices are preserved across style reloads.
- Saves plot geometry and a missing farm weather anchor in one SQLite transaction. The polygon centroid becomes the weather anchor only if the farm previously had no coordinates; existing farm coordinates and metadata are preserved.
- Draws the farm weather icon with Canvas to avoid device emoji-font rendering differences.
- Adds regression tests for weather icon visibility and atomic boundary/anchor persistence, including rollback and preservation of existing coordinates.

#### Known limitations

- OpenFreeMap requires network access for first-time style/tile retrieval; managed offline-region downloads are not yet implemented.
- GPS and hand-drawn polygons are not survey-grade boundaries. The suggested rectangle is an editable sketch, not satellite parcel detection.
- Map rendering, runtime permission dialogs, GPS provider behavior, touch/drag interaction, and weather retrieval still require acceptance on a physical Android device.
- Secure multi-user backend sync is not implemented; plot data remains local in SQLite.

#### Verification

- Previous Android run `49890723475` passed on an earlier head, before this change set.
- Android run `49892353400` and backend run `49892362076` are the current verification runs for the latest code head; results pending at changelog update time.


### Step 07 — Android Application Foundation

Date: 2026-12-06

Status: Implemented on the development branch; CI verification pending.

#### Added

- `android/rootpulse/src/main/java/com/rootpulse/intelligence/MainActivity.java`
- `docs/STEP_07_ANDROID_APPLICATION_AR.md`

#### Updated

- `build.gradle.kts`
- `android/rootpulse/build.gradle.kts`
- `android/rootpulse/src/main/AndroidManifest.xml`
- `.github/workflows/android-tests.yml`
- `README.md`

#### Technical changes

- Converted the Android module from `com.android.library` to `com.android.application`.
- Added application ID `com.rootpulse.intelligence`.
- Set minSdk 23, targetSdk 35, versionCode 1, and versionName 0.1.0.
- Registered an exported launcher activity.
- Added an Arabic-first right-to-left initial screen.
- Configured CI to build a debug APK and upload it as the `rootpulse-debug-apk` artifact.

#### Scientific changes

None. Existing scientific equations, coefficients, crop parameters, and recommendation logic were not changed.

#### Known limitations

- The initial screen is a development shell, not a completed farm-management interface.
- Live weather and satellite synchronization are not connected to the screen.
- Farm profiles, local persistence, and offline synchronization are not implemented.
- The screen does not issue quantitative irrigation recommendations.
- No field validation is claimed.

#### Verification

Pending pull-request GitHub Actions execution. Do not treat the APK as verified until the Android build and unit-test workflow passes.

---

## Step 02 — Build Foundation

Status: Existing build foundation retained.

- Gradle Wrapper scripts, JAR, and pinned Gradle 8.9 distribution are present.
- Android build and unit-test workflows are configured.
- Existing scientific unit tests remain in the Android module.

## Change recording policy

Every development stage must record:

- Date and stage number.
- Files added, modified, or deleted.
- Technical and scientific changes.
- Tests executed and their actual results.
- Known limitations.

Never record a feature as completed unless it has been implemented and verified.


### Step 08 — Copernicus Remote-Sensing Catalogue Integration

Date: 2026-12-06

Status: Implemented on the development branch; automated verification pending.

#### Added

- `backend/chirps/copernicus_stac.py`
- `backend/chirps/tests/test_copernicus_stac.py`
- `docs/STEP_08_COPERNICUS_REMOTE_SENSING_AR.md`

#### Updated

- `backend/chirps/api.py`
- `backend/chirps/tests/test_api.py`
- `android/rootpulse/src/main/assets/data_source_registry_hadramout.json`
- `README.md`

#### Technical changes

- Added STAC search for Sentinel-2 L2A and Sentinel-1 GRD.
- Added geometry, WGS84, timezone-aware datetime, collection, result-limit, and cloud-cover validation.
- Added protected `POST /v1/earth-observation/search`.
- Preserved scene IDs, acquisition dates, collection, platform, processing level, GSD, bbox, asset keys, and STAC item URL.
- Added pagination metadata without automatically following an untrusted next URL.
- Clarified FAO WaPOR v3 API access guidance in the data-source registry.

#### Scientific limits

- No satellite raster is downloaded or processed in this stage.
- No NDVI/NDMI/SAR soil-moisture estimate is generated.
- Scene cloud percentage is not a field-level cloud mask.
- No irrigation recommendation is produced from satellite catalogue metadata.

#### Verification

Pending GitHub Actions execution for the latest commit. Unit tests use controlled mock STAC responses and do not claim live imagery validation over all Hadramout.


### Step 09 — Direct CHIRPS v3 COG Integration

Date: 2026-12-06

Status: Implemented on the development branch; live remote-data verification pending.

#### Added

- `backend/chirps/chirps_v3_remote.py`
- `backend/chirps/tests/test_chirps_v3_remote.py`
- `docs/STEP_09_CHIRPS_V3_DIRECT_AR.md`

#### Updated

- `backend/chirps/processor.py`
- `backend/chirps/api.py`
- `backend/chirps/tests/test_api.py`
- `backend/chirps/real_data_smoke_test.py`
- `backend/chirps/API_CONTRACT_AR.md`
- `android/rootpulse/src/main/assets/data_source_registry_hadramout.json`

#### Technical changes

- Added direct CHIRPS v3 final COG access for rnl and sat.
- Added protected `POST /v1/rainfall/chirps-v3`.
- Added remote COG HTTP range reading through GDAL VSI.
- Optimized polygon extraction to read only the intersecting raster window.
- Preserved source product, daily disaggregation method, date convention, and original COG URL.
- Did not claim a full-file SHA256 for partial remote reads.
- Kept ClimateSERV CHIRPS v2 and Open-Meteo separate from direct CHIRPS v3.

#### Scientific changes

- Added explicit notes that daily CHIRPS v3 values are disaggregated from pentadal totals.
- Recorded ERA5 (rnl) and IMERG Late V07 (sat) as separate daily allocation sources.
- Preserved raw rainfall; effective rainfall remains uncalculated.

#### Verification

Automated unit/API/processor tests and a live CHIRPS v3 COG integration run are pending on GitHub Actions. A successful point test does not establish regional or field-level accuracy.


### Step 10 — FAO56 Revised 2025 Agronomic References and Resolvers

Date: 2026-12-06

Status: Implemented on the development branch; automated verification pending.

#### Added

- `android/rootpulse/src/main/java/com/rootpulse/intelligence/science/CropCoefficientResolver.java`
- `android/rootpulse/src/main/java/com/rootpulse/intelligence/science/DepletionFractionResolver.java`
- `android/rootpulse/src/test/java/com/rootpulse/intelligence/science/CropCoefficientResolverTest.java`
- `android/rootpulse/src/test/java/com/rootpulse/intelligence/science/DepletionFractionResolverTest.java`
- `backend/chirps/tests/test_agronomic_reference_catalog.py`
- `docs/STEP_10_FAO56_2025_AGRONOMY_AR.md`

#### Updated

- `android/rootpulse/src/main/assets/crop_reference_catalog.json`
- `android/rootpulse/src/main/assets/data_source_registry_hadramout.json`
- `android/rootpulse/src/main/java/com/rootpulse/intelligence/data/reference/CropReferenceCatalog.java`
- `android/rootpulse/src/test/java/com/rootpulse/intelligence/data/reference/CropReferenceCatalogTest.java`
- `docs/CROP_REFERENCE_MATRIX.md`

#### Scientific changes

- Updated directly matched crop coefficients and root-depth/p references to FAO56 revised edition 2025.
- Added management-specific Kc scenarios for orchard crops; no universal orchard coefficient is assigned.
- Added explicit scenario selection and climate correction for Kc_mid/Kc_end.
- Added ETc-dependent p adjustment with FAO bounds.
- Kept the catalog reference-only and not locally calibrated.

#### Verification

Java unit tests and Python catalog-integrity tests are pending on GitHub Actions. No field validation is claimed.


### Live Data Verification — CHIRPS v3 and Copernicus

Date: 2026-12-06

Status: Passed on development branch commit `753f400cb194714b66575d3c55d98a29c39c9df8`.

- CHIRPS v3 final COG rnl: 3 valid point-pixel extractions for 2025-11-01 to 2025-11-03.
- ClimateSERV CHIRPS v2 lineage: 3 daily records returned.
- Open-Meteo Historical: 3 independent daily records returned.
- Copernicus Sentinel-2 L2A STAC: 10 catalogue items returned for the Hadramout test polygon.
- Copernicus Sentinel-1 GRD STAC: 3 catalogue items returned.
- Backend test suite at that run: 74 passed.

Important limitation: the three rainfall values at the selected point/date were all 0.0 mm/day. This verifies live retrieval and source lineage, not rainfall-event accuracy. Sentinel results are catalogue metadata only; no raster indices or soil-moisture estimates were calculated.

Evidence: `docs/validation/REMOTE_SENSING_LIVE_VALIDATION_2026-12-06_AR.md`.


### Step 11 — Offline Farm Profiles and SQLite Persistence

Date: 2026-12-06

Status: Implemented on the development branch. Java unit tests, APK build, and Gradle verification passed on 2026-12-06; emulator instrumentation tests are running.

#### Added

- `android/rootpulse/src/main/java/com/rootpulse/intelligence/models/FarmProfile.java`
- `android/rootpulse/src/main/java/com/rootpulse/intelligence/data/local/FarmDatabaseHelper.java`
- `android/rootpulse/src/main/java/com/rootpulse/intelligence/data/local/FarmRepository.java`
- `android/rootpulse/src/main/java/com/rootpulse/intelligence/FarmFormActivity.java`
- `android/rootpulse/src/test/java/com/rootpulse/intelligence/models/FarmProfileTest.java`
- `android/rootpulse/src/androidTest/java/com/rootpulse/intelligence/data/local/FarmRepositoryInstrumentedTest.java`
- `docs/STEP_11_OFFLINE_FARM_PROFILES_AR.md`

#### Updated

- `android/rootpulse/src/main/java/com/rootpulse/intelligence/MainActivity.java`
- `android/rootpulse/src/main/AndroidManifest.xml`
- `android/rootpulse/build.gradle.kts`
- `.github/workflows/android-tests.yml`
- `gradle.properties`

#### Technical changes

- Added local SQLite storage for farm profiles.
- Added Arabic farm list and create-farm form.
- Added validation for WGS84 coordinates, area, soil water-content pair, flow rate, efficiency, and planting date.
- Preserved missing optional parameters as null.
- Added soil parameter source and `USER_ENTERED_UNVERIFIED` quality state for user-entered FC/WP.
- Added SQLite schema version 2 migration from version 1.
- Added Android emulator instrumentation tests for insert/read/list/delete and schema migration.
- Updated Android version to 0.2.0.

#### Verification

- Java unit tests: passed.
- Debug APK build: passed.
- Gradle verification: passed after enabling AndroidX.
- APK artifact uploaded as `rootpulse-debug-apk` from run 47607894785.
- Android emulator SQLite instrumentation tests: running; final status pending.
