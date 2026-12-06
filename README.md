
# RootPulse Intelligence

## Smart Irrigation and Agricultural Intelligence

RootPulse Intelligence is an independent agricultural intelligence platform designed to support crop water requirement calculations and irrigation decision-making.

The initial development focus is Hadramout, Yemen, with an extensible architecture for additional agricultural regions.

## Project Vision

The platform aims to combine scientific crop-water calculations, agricultural data, weather information, and satellite-derived indicators to provide practical irrigation guidance.

The planned product includes:

- An independent Android application.
- A scientific crop-water calculation engine.
- Crop, soil, and irrigation databases.
- Weather and satellite data services.
- A backend REST API.
- Arabic-first farmer interface.
- Offline-capable workflows.
- Integration capability with Jinoh through a documented API.

## Current Development Status

**Current stage:** Step 07 — Android application foundation.

The Android module has been converted from a library into an installable application and now contains an Arabic-first launcher screen. The existing Java scientific engine, reference data, and unit tests remain in the application module.

The current screen is a development shell. Farm profiles, live weather synchronization, satellite-derived indicators, scientific calculation workflows, local persistence, and operational irrigation recommendations are not yet connected to the user interface.

The project must not be described as production-ready or field-validated until the required development and validation stages have been completed.

## Android Module

```text
android/rootpulse/
```

Main packages:

```text
com.rootpulse.intelligence
com.rootpulse.intelligence.models
com.rootpulse.intelligence.science
com.rootpulse.intelligence.data
```

Existing scientific components include:

- FAO-56 Penman-Monteith reference evapotranspiration.
- Crop evapotranspiration.
- Root-zone water balance.
- Irrigation calculations.
- Crop and plot irrigation assessments.
- Data provenance and recommendation quality.
- Remote weather data clients.
- Hadramout crop, soil, irrigation, and agroecological reference data.

## Technology Direction

| Component | Technology / status |
|---|---|
| Scientific engine | Java 17 |
| Android application | Android SDK, Java |
| Local storage | Planned: Room / SQLite |
| Background synchronization | Planned: WorkManager |
| Backend | Planned: Spring Boot or the documented Python API service |
| Database | Planned: PostgreSQL / PostGIS |
| API | REST / OpenAPI |
| Satellite processing | Satellite products and processing adapters; provider-specific validation required |
| Automated testing | JUnit / GitHub Actions |
| CI | GitHub Actions |

Planned technologies are not necessarily implemented. Check the code and stage documentation before treating a component as available.

## Documentation

- `PROJECT_BLUEPRINT.md` — Project architecture and functional requirements.
- `docs/CROP_REFERENCE_MATRIX.md` — Crop reference information.
- `docs/STEP_01_BASELINE.md` — Initial repository assessment.
- `docs/STEP_02_BUILD_FOUNDATION.md` — Build foundation.
- `docs/STEP_07_ANDROID_APPLICATION_AR.md` — Android application foundation.
- `CHANGELOG.md` — Development history.

## Development Principles

1. Scientific calculations must be documented and tested.
2. Agricultural parameters must have traceable sources.
3. Estimated data must be distinguished from measured data.
4. Missing critical inputs must prevent unsafe quantitative recommendations.
5. Existing functionality must be preserved unless a verified improvement requires a change.
6. Field validation must be reported separately from software testing.
7. The farmer interface must remain simple and Arabic-first.
8. Raw rainfall must not be treated as effective rainfall without a documented model.
9. Pump runtime must not be recommended without a verified flow rate.

## Development Roadmap

1. Project baseline.
2. Build foundation.
3. Scientific engine verification and development.
4. Agricultural reference databases.
5. Weather and satellite services.
6. Backend and REST API.
7. Standalone Android application foundation.
8. Farm profile, local persistence, and offline workflows.
9. Jinoh integration interface.
10. Scientific, field, and security validation.
11. Release preparation.

## Repository

https://github.com/0alialsalmi0-stack/RootPulse-Intelligence

## Project Status

Under active development.


## Earth Observation Catalogue

The backend now includes a Copernicus Data Space STAC catalogue search endpoint for Sentinel-2 L2A and Sentinel-1 GRD acquisition metadata.

See `docs/STEP_08_COPERNICUS_REMOTE_SENSING_AR.md` for the request contract, data lineage, limitations, and next validation steps.

This integration discovers acquisitions only. It does not yet download or process satellite imagery and does not generate vegetation or soil-moisture recommendations.


## Direct Rainfall and Satellite Data Integrations

The backend now includes:
- Direct CHIRPS v3 final daily COG extraction for point/polygon geometries, with separate ERA5-based `rnl` and IMERG-based `sat` products.
- Copernicus STAC acquisition search for Sentinel-1 GRD and Sentinel-2 L2A.
- Existing ClimateSERV CHIRPS v2 lineage and Open-Meteo rainfall remain separate providers.

Daily CHIRPS v3 is a pentad-constrained disaggregation product; it is not independent daily station-blended rainfall. Raw rainfall is not effective rainfall. The new connectors do not yet create crop irrigation recommendations.

See:
- `docs/STEP_08_COPERNICUS_REMOTE_SENSING_AR.md`
- `docs/STEP_09_CHIRPS_V3_DIRECT_AR.md`


## Updated Agronomic Reference Layer

The Hadramout crop catalogue now records matched crop coefficients and reference parameters from the 2025 revised FAO56 edition. Orchard crops retain explicit management scenarios based on age, canopy cover, planting density, and height.

Java resolvers now require explicit selection for conditional/range values, apply the FAO climate correction to Kc_mid/Kc_end, and adjust depletion fraction p for actual ETc. The catalogue remains reference-only and is not locally calibrated.

See:
- `docs/CROP_REFERENCE_MATRIX.md`
- `docs/STEP_10_FAO56_2025_AGRONOMY_AR.md`


## Offline Farm Profiles

The Android app now has an Arabic farm dashboard and local SQLite farm-profile storage. Farm records can be created and listed without network access. Optional soil and irrigation measurements remain unknown when not provided.

The Android CI workflow includes unit tests and emulator-based SQLite instrumentation tests.

See `docs/STEP_11_OFFLINE_FARM_PROFILES_AR.md`.
