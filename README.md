
# RootPulse Intelligence

## Smart Irrigation and Agricultural Intelligence

RootPulse Intelligence is an independent agricultural intelligence platform designed to support crop water requirement calculations and irrigation decision-making.

The initial development focus is Hadramout, Yemen, with an extensible architecture for additional agricultural regions.

## Project Vision

The platform aims to combine scientific crop-water calculations, agricultural data, weather information, and satellite-derived indicators to provide practical irrigation guidance.

The final product is planned to include:

- An independent Android application.
- A scientific crop-water calculation engine.
- Crop, soil, and irrigation databases.
- Weather and satellite data services.
- A backend REST API.
- Arabic-first farmer interface.
- Offline-capable workflows.
- Integration capability with Jinoh through a documented SDK or API.

## Current Development Status

**Current stage:** Step 02 — Build Foundation.

The repository currently contains an Android library with Java scientific calculation components, agricultural data models, and unit tests.

The standalone Android application and backend are not yet implemented.

The project must not be described as production-ready or field-validated until the required development and validation stages have been completed.

## Existing Android Module

```text
android/rootpulse/
```

Main packages:

```text
com.rootpulse.intelligence.models
com.rootpulse.intelligence.science
```

The existing module includes components for:

- FAO-56 Penman-Monteith reference evapotranspiration.
- Crop evapotranspiration.
- Root-zone water balance.
- Irrigation calculations.
- Crop and plot irrigation assessments.
- Data provenance and recommendation quality.

## Technology Direction

The planned technology stack includes:

| Component | Planned technology |
|---|---|
| Scientific engine | Java 17 |
| Android application | Android SDK, Java, XML |
| Local storage | Room / SQLite |
| Background synchronization | WorkManager |
| Backend | Spring Boot |
| Database | PostgreSQL / PostGIS |
| API | REST / OpenAPI |
| Satellite processing | Google Earth Engine |
| Automated testing | JUnit / Android tests |
| CI | GitHub Actions |

These are development targets. They should not be interpreted as already implemented components.

## Documentation

- `PROJECT_BLUEPRINT.md` — Project architecture and functional requirements.
- `docs/CROP_REFERENCE_MATRIX.md` — Crop reference information.
- `docs/STEP_01_BASELINE.md` — Initial repository assessment.
- `CHANGELOG.md` — Development history.

## Development Principles

1. Scientific calculations must be documented and tested.
2. Agricultural parameters must have traceable sources.
3. Estimated data must be distinguished from measured data.
4. Missing critical inputs must prevent unsafe quantitative recommendations.
5. Existing functionality must be preserved unless a verified improvement requires a change.
6. Field validation must be reported separately from software testing.
7. The farmer interface must remain simple and Arabic-first.

## Development Roadmap

1. Project baseline.
2. Build foundation.
3. Scientific engine verification and development.
4. Agricultural reference databases.
5. Weather and satellite services.
6. Backend and REST API.
7. Standalone Android application.
8. Jinoh integration interface.
9. Scientific, field, and security validation.
10. Release preparation.

## Repository

https://github.com/0alialsalmi0-stack/RootPulse-Intelligence

## Project Status

Under active development.
