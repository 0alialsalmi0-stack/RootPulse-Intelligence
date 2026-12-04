# RootPulse Intelligence
# Step 02 — Build Foundation

## 1. Purpose

This stage establishes a reproducible and verifiable
Gradle build environment for RootPulse Intelligence.

The objective is to ensure that developers and CI
use the same Gradle version without requiring a
system-wide Gradle installation.

## 2. Existing Build Configuration

- Android Gradle Plugin: 8.7.3
- Gradle distribution: 8.9
- Java: 17
- Compile SDK: 35
- Minimum SDK: 23
- Existing Android module: android/rootpulse

No scientific calculation or crop-water model is
modified in this stage.

## 3. Required Gradle Wrapper Files

The repository must contain:

- gradlew
- gradlew.bat
- gradle/wrapper/gradle-wrapper.jar
- gradle/wrapper/gradle-wrapper.properties

The Wrapper must use:

https://services.gradle.org/distributions/gradle-8.9-bin.zip

The distribution checksum must be configured
using distributionSha256Sum.

## 4. Android Library Configuration

The Android library must contain:

android/rootpulse/consumer-rules.pro

This file is currently a placeholder for future
verified consumer shrinker rules.

No broad keep rules are introduced.

## 5. Continuous Integration

GitHub Actions must:

1. Check out the repository.
2. Set up Java 17.
3. Install Android SDK 35 components.
4. Initialize Gradle using setup-gradle.
5. Verify the Gradle Wrapper files.
6. Verify the Gradle version.
7. Run unit tests.
8. Build the Android library.
9. Run the module check task.

## 6. Required Verification Commands

Gradle version:

bash ./gradlew --version

Unit tests:

bash ./gradlew :android:rootpulse:testDebugUnitTest

Android library build:

bash ./gradlew :android:rootpulse:assembleDebug

Module verification:

bash ./gradlew :android:rootpulse:check

## 7. Acceptance Criteria

- [ ] All four Gradle Wrapper files exist.
- [ ] Gradle Wrapper uses version 8.9.
- [ ] Gradle distribution checksum is configured.
- [ ] Wrapper JAR checksum matches the official value.
- [ ] Consumer ProGuard rules file exists.
- [ ] GitHub Actions uses Gradle Wrapper.
- [ ] Gradle version check passes.
- [ ] Unit tests pass.
- [ ] Android library build passes.
- [ ] Module check passes.

## 8. Scope Protection

This stage does not:

- Change scientific equations.
- Change crop water requirement calculations.
- Change soil or irrigation parameters.
- Add an Android application module.
- Add backend services.
- Claim field validation.

## 9. Completion Status

BUILD_FOUNDATION_PENDING_VERIFICATION

This stage must not be marked complete until
the updated GitHub Actions workflow succeeds.
