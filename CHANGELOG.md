# Changelog

All notable changes to RootPulse Intelligence are documented here.

The project follows a staged development process. A feature is not considered complete until its implementation and relevant verification are recorded.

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
