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
