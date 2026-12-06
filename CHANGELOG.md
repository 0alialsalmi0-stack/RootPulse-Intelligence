# Changelog

All notable changes to RootPulse Intelligence are documented here.

The project follows a staged development process. A feature is not considered complete until its implementation and relevant verification are recorded.

## [Unreleased]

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
