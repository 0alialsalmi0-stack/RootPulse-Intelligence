# RootPulse Intelligence

## Project governance and AI handoff

- **AI model start here:** docs/AI_MODEL_START_HERE_AR.md — mandatory handoff entry point.
- **Persistent project state:** docs/ROOTPULSE_PROJECT_STATE.json — dated phase/branch/PR/engine snapshot; verify GitHub before relying on it.
- **Owner decision log:** docs/ROOTPULSE_DECISION_LOG_AR.md — scientific estimation, field-test timing and engine order.
- **Four innovation engines:** docs/ROOTPULSE_FOUR_INNOVATION_ENGINES_AR.md — scope and cross-phase plan.
- **Governance check:** scripts/check_project_governance.py — CI checks core project contracts.

## Project governance and AI handoff

- AI model start here: docs/AI_MODEL_START_HERE_AR.md — mandatory handoff entry point.
- Persistent project state: docs/ROOTPULSE_PROJECT_STATE.json — active phase, branch, PR, four engines and final field gate snapshot.
- Owner decision log: docs/ROOTPULSE_DECISION_LOG_AR.md — scientific estimation, field-test timing and engine order.
- Four innovation engines: docs/ROOTPULSE_FOUR_INNOVATION_ENGINES_AR.md — scope and cross-phase plan.



- **[Authoritative five-phase product roadmap (Arabic)](docs/PRODUCT_ROADMAP_FIVE_PHASES_AR.md):** product vision, phase scopes, deliverables, exclusions, dependencies, and exit gates.
- **[Product constitution and non-negotiable user vision (Arabic)](docs/ROOTPULSE_PRODUCT_CONSTITUTION_AR.md):** authorized farmer inputs, sensorless operation, UX and scientific/security constraints.
- **[Sequential execution tracker (Arabic)](docs/ROOTPULSE_EXECUTION_TRACKER_AR.md):** 25 ordered work items, acceptance gates, and evidence log.
- **[Hadramaut multi-AOI spatial acceptance (Arabic)](docs/PHASE_01_HADRAMOUT_SPATIAL_ACCEPTANCE_AR.md):** three regional validation windows, source/product acceptance matrix, and scientific limits.
- **[Mandatory agent instructions](AGENTS.md):** repository-wide execution rules for every AI coding agent.
- **[GitHub Copilot instructions](.github/copilot-instructions.md):** editor-level enforcement of the same constraints.
- **[AI handoff and execution guardrails (Arabic)](docs/ROOTPULSE_AI_HANDOFF_MASTER_PLAN_AR.md):** repository architecture, scientific constraints, change-safety rules, and instructions for future models/developers.
- **[Phase 1 evidence collection and scheduler notes (Arabic)](docs/PHASE_01_EVIDENCE_REFRESH_SCHEDULER_AR.md):** crop-independent evidence snapshots, endpoint contract, and pre-deployment acceptance checklist.
- **[Data provider terms and access register (Arabic)](docs/PHASE_01_DATA_PROVIDER_TERMS_REGISTER_AR.md):** licensing, service access, authentication, attribution, scientific limitations, and staging blockers.
- **[Open-Meteo usage classification (Arabic)](docs/OPEN_METEO_USAGE_CLASSIFICATION_AR.md):** current owner-declared non-commercial mode and reassessment conditions.

These documents define the canonical product roadmap and do not by themselves certify phase completion. Older phase labels in historical documents and in the original blueprint are not authoritative. Completion requires the acceptance evidence described in the roadmap on one exact commit. Historical status sections later in this README are retained as history; this block and the execution tracker record the current status.
## Smart Irrigation and Agricultural Intelligence — Hadramout, Yemen

RootPulse is an independent, Arabic-first agricultural intelligence application. Its intended architecture combines farm records, documented crop and soil references, meteorological inputs, satellite observations, and traceable crop-water calculations. It is being developed for Hadramout first, with a region-independent scientific core.

The application is not yet a field-validated irrigation advisory service. Software tests, successful data retrieval, scientific reference values, and field validation are distinct forms of evidence and must never be conflated.

## Current verified execution state — 2026-12-26

- Phase 1.1 (source/evidence contract), 1.2 (Hadramaut multi-AOI spatial acceptance), and 1.3 (multi-source continuity and safe evidence persistence) are accepted on their documented sequential-branch commits; none of those point-level branch merges was a merge to `main`. Phase 1 as a whole remains open.
- Phase 1.4 code changes on PR #130 passed the dedicated full-system CI run #51864266842 on code head `b1e6a68c2b0d4c287e6cfb1a1cf2d973eaf5ce24`: Backend 835 passed, 83.31% line coverage, Android 69 emulator tests, PostgreSQL, live-source checks, Container Build and acceptance gate passed. The PR head later advanced; see the latest validation note below.
- Latest full-system rerun #51870851129 on PR #130 head `1ab3be9871dce8430a6a372c697128592c7333d7`: Backend 839 passed (83% line coverage; 611 warnings), Android 69 tests passed, PostgreSQL integration passed, Rainfall/API and Container Build passed. The live Hadramout AOI job failed because CHIRPS v3 COG was unavailable in all three test windows; the AOI report is `INCOMPLETE` and Phase 5 Acceptance Gate failed. Sentinel-1 selected acceptable alternative scenes; the failure was not an Android or Backend unit-test failure.
- NASA POWER SMAP daily returned zero valid Yemen days in the live test; keep this specific product unavailable. The standalone CHIRPS workflow passed only in its degraded-status mode and does not prove CHIRPS v3 availability.
- `ROOTPULSE_OPEN_METEO_ACCESS_MODE=NON_COMMERCIAL` is set in the PR #130 branch based on the owner's declared current non-commercial use; this is an operational classification, not a provider-issued legal approval. Reassess before any paid, advertised or commercial use. `ROOTPULSE_SCHEDULER_TOKEN` remains unset/manual.
- Staging database migration, live `/readyz`, scheduler activation, and verification of the deployed commit remain BLOCKED_EXTERNAL. No live migration, production scheduler activation, hosting-secret change, or Genoua application integration is claimed.
- PR #130 is still open/unmerged. The current feature branch and its migration are not deployed to the existing FastAPI Cloud service. Do not merge/deploy until a separate staging database and an approved migration/deployment sequence are available.
---
## Current verified state — 2026-12-23

The current `main` baseline includes PR #122 and PR #123, with merge commit `1fa3359c0f3ef6618581423f7808bd32f28cc343`. The standalone Android pilot is version `0.5.0` / versionCode `5`.

The farmer-first pilot flow now includes:
- Arabic three-step farm onboarding; the app requests foreground GPS permission once when the location step is reached, and lets the farmer continue without location if permission is denied.
- Direct access to GPS settings, map-based plot drawing/editing, GPS perimeter walking, and atomic local plot/weather-anchor persistence.
- Optional planting-date selection from the device calendar; blank is allowed, and existing dates are preserved unless the farmer changes them.
- Automatic voice guidance disabled by default, with manual listening available.
- A per-farm assessment entry point, encrypted short-lived pilot-session restoration, and readiness checks before cloud sync, assessment-history reads, or evidence assessment.
- A read-only `/readyz` endpoint that checks the separate farmer PostgreSQL store, required tables, and migration `2026_12_21_001` without exposing connection details.
- Arabic farmer-facing evidence results with optional technical-source details. Evidence collection does not itself release a numeric irrigation instruction.

PR #123 passed the full Phase 5 validation on its exact reviewed head `ab33a7f6661dfe81164d62a29ed4561c3d865220` before merge:
- Backend/API/Raster: 756 tests passed.
- Android emulator instrumentation: 55 tests, 0 failures, 0 skipped.
- PostgreSQL shared-cache and persistent farmer-store create/read/idempotency/owner-isolation integration passed.
- Live-source and independent geospatial acceptance passed, including WaPOR L1/L2 polygon statistics against Rasterio, live Sentinel-2 L2A parcel indicators, and Sentinel-1 GRD terrain-corrected Gamma0.
- APK/AAR builds, container build, and Phase 5 acceptance gate passed.

**This verifies software, API contracts, database integration tests, and the tested data-processing pipelines. It does not prove the live FastAPI Cloud deployment currently has the correct `ROOTPULSE_FARM_DATABASE_URL`, that the deployed instance serves this commit, or that the agronomic models are calibrated in farms.** The first owner trial must pass the app's live `/readyz` preflight, pilot login, farm/plot sync, operation persistence, and assessment save/read cycle.

The application remains fail-closed for operational irrigation quantities. ET0/ETc, root-zone balance, and remote-sensing outputs are not locally field-calibrated irrigation instructions. SMAP daily values from the NASA POWER pathway had no valid Yemen days in the live probe and must remain unavailable rather than being filled or inferred. No independent Hadramaut field-validation dataset or local agronomic approval is claimed.

The original Genoua application and its BFF are not present in this repository. The integration AAR and host sandbox are handoff assets, not proof of a live Genoua integration.

See:
- `docs/ANDROID_INDEPENDENT_PILOT_CONNECTION_AR.md` for the standalone owner-test workflow.
- `docs/FASTAPI_CLOUD_SUPABASE_READINESS_AR.md` for the live server/database readiness checks.
- `docs/IMPLEMENTATION_GAP_REGISTER_AR.md` for remaining technical and field-validation gaps.

## Latest verified repository state — 2026-12-16

The cumulative implementation from PR #13 (offline farm operation history), PR #14 (guided Arabic onboarding and evidence-state safeguards), and PR #15 (farmer-owned plot boundaries and the initial Sentinel-2 L2A processing pipeline) is now included in `main` through merge commit `103fa657e280ab6c2c0bda15ea8c68fdfa9cd7b4`. PR #15 carried the ancestry of the earlier stacked work; PR #13 is recognized by GitHub as merged through the resulting mainline history, while PR #14 was closed after its changes were included in PR #15. They were not independently merged a second time.

The merged Android baseline includes:
- Three-step Arabic-first farm onboarding and optional location acquisition.
- Offline farm and plot records, operation history, and versioned SQLite migrations.
- MapLibre plot-boundary editing, GPS perimeter capture, GeoJSON persistence, and transactional farm weather-anchor handling.
- Open-Meteo access is explicitly configured server-side as NON_COMMERCIAL or COMMERCIAL only after reviewing the deployment's actual usage classification; a free farmer-facing feature is not sufficient by itself to decide the licence. See `docs/OPEN_METEO_USAGE_CLASSIFICATION_AR.md`. No provider secret is embedded in the APK.
- Historical Hadramaut agricultural calendar reference files (2018); these are historical references, not current-season guarantees.

The merged backend includes the initial Sentinel-2 L2A processing path and validated weather/evidence endpoints. A real CDSE scene was processed in CI, but a single scene is not a parcel time series or field validation. Sentinel-2 indices remain surface indicators, not root-zone moisture measurements.

**Not production-ready:** the backend has not been deployed; authenticated multi-user farm synchronization is not implemented; physical-device acceptance of map/GPS behavior remains open; and irrigation recommendations are not field-validated or authorized for operational use.

The six-hour WorkManager refresh schedule and persistent per-farm forecast snapshot cache were merged in PR #16. This is forecast-data maintenance only: it does not generate alerts or irrigation instructions. The user confirmed the weather refresh worked on a physical Android device; the final concise summary wording still needs a visual device check.

## Latest verified status — 2026-12-17

PR #16 was merged to `main` as `4628dec8f61818f48ff2f863ced68735e969a7eb` after the user confirmed successful physical-device testing of weather retrieval and refresh. The final farmer-facing weather summary changes passed Android unit tests, Debug APK assembly, and Gradle verification in CI run [49916694774](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/49916694774). The final copy changes still need a visual check on the user's device.

The branch `feat/multi-source-agro-intelligence-foundation` adds:
- A versioned registry of free/open agricultural data products and models, with access, spatial/temporal coverage, license/terms, implementation status, and limitations.
- A validated registry loader and public metadata endpoint `GET /v1/data-sources`.
- Arabic architecture and scientific integration plan in `docs/MULTI_SOURCE_AGRO_INTELLIGENCE_PLAN_AR.md`.

This foundation is a source inventory and contract only. It does **not** yet mean WaPOR, SoilGrids, Copernicus SWI, FAO calendars, or other candidate products are live-connected to each farm. The next implementation step is a real WaPOR v3 Level 1 connector with mapset/date discovery, COG subset processing, scale/offset/NoData validation, polygon statistics, provenance, and live Hadramout acceptance tests. No new quantitative irrigation recommendations are authorized by this registry.

## Latest multi-source work — 2026-12-17

PR #17 merged the source registry and API metadata endpoint in commit `a83bad4aa6fe511a281b9366e1d3ccfc8cb8099b`. Backend CI passed 254 tests; Android build and verification also passed. The source registry describes provider coverage, spatial/temporal resolution, access, license/terms, implementation status and scientific limitations.

The current branch `feat/wapor-v3-farm-water-observations` adds an initial FAO WaPOR v3 backend connector:
- Catalogue discovery for WaPOR v3 mapsets and raster COG assets, with pagination and host allowlists.
- Polygon summary processing using the farm's WGS84 geometry and the raster's CRS.
- Explicit unit and scale/offset validation, NoData handling, zonal statistics and valid-pixel support.
- Protected endpoints `GET /v1/earth-observation/wapor/mapsets` and `POST /v1/earth-observation/wapor/summary`.

This connector is **not yet live-validated on a Hadramaut farm**. It does not authorize irrigation advice. The next gates are backend CI, a real WaPOR COG test, comparison against an independent GIS extraction, and review of spatial support for small plots.

Calendar research identified the GEOGLAM Crop Monitor Sub-National Crop Calendars v1.4 (2026, CC BY 4.0), including a Hadramaut spring-wheat grouping in the published viewer. The original Zenodo spatial dataset still needs to be downloaded, filtered and verified before the record can be bundled as an operational calendar.

## Verified implementation status

PR #6 ([merged](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/pull/6) on 2026-12-10) is now included in `main`. Its changes stabilize the Android JVM test/build workflow and add a validated Open-Meteo ET0 evidence adapter. Follow-on weather-to-crop assessment, plot data, API contracts, and satellite quality-gate work is being developed on `feat/weather-irrigation-assessment-2026-12-10` through PR #7. The latest Android and backend CI runs on the prior PR head completed successfully on 2026-12-10; PR #7 remains a draft pending human technical review and the production-readiness gates in `docs/DELIVERY_READINESS_AND_HANDOFF_AR.md`.

### Android application

Implemented on the development branch:

- Installable Android application module and Arabic right-to-left home screen.
- Farm creation form with crop selection from the bundled Arabic/English reference catalogue and local SQLite persistence.
- Create, read, list, update, and delete operations in the local farm repository.
- Schema version 3 adds a separate farm-plot table with WGS84 GeoJSON Polygon/MultiPolygon, crop/planting stage, plot-specific soil and irrigation fields, and a farm foreign key.
- Offline plot CRUD and versioned JSON backup import/export; imports re-run model validation and verify parent-farm relationships.
- Schema migrations preserve legacy soil values as unverified.
- Explicit missing-value handling and provenance for user-entered soil water-retention values.
- Java unit tests and Robolectric-backed JVM tests for local persistence.

Current boundary: the Android farmer flow includes a MapLibre Native plot editor (OpenFreeMap Liberty style), foreground GPS permission/retry handling, manual polygon editing, draggable vertices, fresh/accurate GPS perimeter samples, GeoJSON persistence, and an atomic SQLite save of the plot plus a farm weather anchor derived from the polygon centroid only when the farm has no prior coordinates. Existing farm coordinates are preserved; a phone location is never substituted for a saved farm point when generating the initial boundary sketch. The farm weather glyph is drawn natively rather than relying on emoji fonts. Map style failures now show an explicit connectivity message and an in-app retry while retaining edits. The polygon remains farmer-confirmed; an area-based rectangle is only an editable sketch, never satellite-detected parcel geometry. GPS phone readings and drawn boundaries are not survey-grade measurements. OpenFreeMap tiles require an initial network connection; managed offline map-region downloads are not implemented.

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

The Copernicus integration discovers acquisition metadata. A first Sentinel-2 L2A processing path now discovers a scene, retrieves B04/B08/B11/SCL GeoTIFF/JPEG2000 assets over allowlisted HTTPS hosts, validates raster metadata and reflectance scale, clips the user-supplied polygon, aligns 20 m bands to the B08 grid, applies SCL screening, and summarizes NDVI/NDMI. It is an initial processing implementation with local GeoTIFF fixture coverage; live CDSE asset-download validation, full time-series processing, visual QA, and field validation remain open. The separate Sentinel-2 index calculator accepts only calibrated, co-registered arrays. A Sentinel-1 summary accepts only externally processed RTC backscatter with declared Sigma0/Gamma0 calibration and terrain correction; it does not calibrate raw GRD. Neither index nor backscatter is a direct root-zone moisture measurement. Raw precipitation is not effective rainfall.

### Backend API

A FastAPI API now exposes rainfall retrieval, weather forecast, monthly FAO AGLW effective-rainfall estimate, Copernicus STAC search, an initial Sentinel-2 L2A scene-processing endpoint (`POST /v1/earth-observation/sentinel-2/process`), and stateless plot-geometry validation. Weather forecast responses use a SQLite cache (3-hour freshness window, up to 24-hour stale fallback explicitly marked STALE). The monthly effective-rainfall method is not a daily model and is limited to slopes up to 5%. The API service has not been deployed. Its shared Bearer token must not be embedded in an Android APK; secure app authentication and backend-mediated credentials are required before production connectivity.

## Current CI evidence

Latest merged-main CI evidence: [run 48456442409](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/48456442409), commit `18c3e4d0056dde31e42eb0f7b82285678cde9f85`, completed with conclusion `success` on 2026-12-10. The Android Unit Tests and APK Build check passed, including unit tests, Debug APK assembly, Gradle verification, and artifact upload. The emulator instrumentation job was removed from this workflow; SQLite repository coverage now runs with Robolectric on the JVM. A successful Debug APK build does not mean the application is release-signed, production-ready, or field-validated.

The backend test suite is being expanded to cover forecast validation/cache behavior, effective-rainfall bounds, plot geometry validation, and Sentinel-1/2 quality gates. Treat only the latest green backend workflow on the final PR head as current evidence.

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


## Daily irrigation advisory engine — active development

The stacked branch \`feat/daily-irrigation-advisory-engine\` adds:
- \`POST /v1/agronomy/irrigation-advisory/daily\`: FAO-56 Rev.1 daily single-Kc root-zone calculation, including adjusted depletion fraction, water-stress coefficient, daily depletion, net/gross refill, volume, and measured-flow runtime.
- \`GET /v1/reference/crops\`: versioned FAO-56 Rev.1 2025 crop and management-scenario catalogue.
- Server-side HMAC evidence attestation. Operational instructions remain blocked unless the signed evidence covers fresh, field-measured/locally validated inputs, soil, crop stage/scenario, effective rainfall, field area, irrigation efficiency, infiltration, salinity and drainage.
- Forecast ET0 and raw satellite/weather precipitation remain non-operational evidence. No secret is placed in the Android client.

This branch is a calculation/API foundation. It is not yet a locally field-validated production irrigation service; see \`docs/SCIENTIFIC_MODEL_AND_YEMEN_REFERENCE_BASIS_AR.md\`.


### FAO-56 station ET0

Added \`POST /v1/weather/et0/fao56\` to calculate daily grass-reference ET0 from station Tmax/Tmin, RHmax/RHmin, 2 m wind, incoming solar radiation, elevation and latitude. The result remains non-operational until local validation; it does not by itself authorize irrigation advice.


Operational evidence release requires both server-side secrets/configuration: \`ROOTPULSE_EVIDENCE_SIGNING_SECRET\` and an explicit \`ROOTPULSE_EVIDENCE_APPROVED_ISSUERS\` allowlist. Both are configured outside the repository and never shipped to Android.


### Hadramout field validation

The field measurement protocol and dataset template are now available:
- \`docs/HADRAMOUT_FIELD_VALIDATION_PROTOCOL_AR.md\`
- \`data/field_validation_template.csv\`

These define the evidence needed to validate local crop, soil, ET0, effective-rainfall and irrigation-hydraulic parameters. They do not contain fabricated field measurements.


Reference data APIs now include \`GET /v1/reference/crops\`, \`GET /v1/reference/soil\`, and \`GET /v1/reference/irrigation\`. All three remain reference-only until local field validation.


The daily advisory response includes Arabic farmer-facing status, blocking explanations, gross depth and water volume, and measured-flow runtime when all evidence gates pass. Blocked responses return no operational instruction.


## المرحلة الثالثة — المحرك العلمي الزراعي

<badge>منفذة برمجيًا ومندمجة في main</badge>

دُمج PR #87 في 2026-12-19 بالالتزام `f6fb4cb28b8f0675f98d933e27adde4898b66170` بعد نجاح اختبارات Backend/API (680 اختبارًا على رأس PR)، واختبارات Android وبناء APK والتحقق على المحاكي، وتكامل المطر الحي. أضيفت معالجة SRTM/DEM وD8 والأحواض وتجميع IMERG نصف الساعي وفحص محفزات السيول، وسياقات أمراض/آفات يمنية محددة، ومراجع المحاصيل والتقاويم والمقارنات المرجعية.

**حدود الإغلاق العلمي:** لا تعني الاختبارات اعتمادًا حقليًا. العتبات اليومية اليمنية غير الموثقة تبقى NOT_ASSESSED؛ لا يصدر النظام إنذار فيضان هيدروليكيًا أو يحسب التصريف/الغمر، ولا يدعي حساسية/نوعية تشخيصية غير متحققة. معايرة ETc وميزان الجذور والعتبات المحلية والتحقق الحقلي تبقى بوابات اعتماد مستقلة. راجع `docs/PHASE_03_SCIENTIFIC_HYDROLOGY_AND_AGRONOMY_COMPLETION_AR.md` و`docs/PHASE_03_INDEPENDENT_BENCHMARKS_AR.md`.

## المرحلة الرابعة — التكامل الكامل مع Android وجنوة

**الحالة: قيد التنفيذ.** بدأ الفرع `phase-04/android-genoua-integration` بإنشاء وحدة Android Integration AAR قابلة للدمج في تطبيق Java، مع عميل HTTPS لخادم جنوة الوسيط (BFF)، ومزود رمز جلسة قصير العمر، ومسارات API ثابتة. لا يُحمل رمز خدمة RootPulse داخل APK.

توجد مسبقًا في التطبيق المرجعي قاعدة SQLite محلية، ومزارع وقطع وحدود GeoJSON وGPS، وسجل عمليات، وتحديث طقس دوري. أضيفت في هذا الفرع شاشة `FarmHistoryActivity` لعرض السجل حسب المزرعة/القطعة، ووحدة AAR لربط واجهات جمع الأدلة والتقييم عبر BFF، ونموذج عرض fail-closed لنتائج الري. ما زال مستودع جنوة الفعلي وخادم BFF والمزامنة متعددة المستخدمين غير موجودة في هذا المستودع، ولذلك لا ندعي اكتمال الربط أو المزامنة.

راجع `docs/PHASE_04_ANDROID_GENOUA_FULL_INTEGRATION_AR.md` لمصفوفة الموجود والفجوات وخطة الإغلاق، و`docs/GENOUA_INTEGRATION_CONTRACT_AR.md` لعقد API الحالي.

تحقق البحث العام من هوية التطبيق باسم **Janwah Calendar App** ومعرّف Android `com.mukallait.calender`، ولم يعثر على مواصفة API عامة منشورة من Befarm. لذلك أضيف سجل البحث `docs/JANWAH_OFFICIAL_INTERFACE_DISCOVERY_AR.md` وعقد BFF المقترح `docs/GENOUA_BFF_OPENAPI.yaml`؛ وهما غير رسميين إلى أن يعتمدهما فريق Befarm. اختبارات Backend تتحقق من تطابق مسارات OpenAPI مع عميل Android وواجهات RootPulse، كما يرسل العميل `Idempotency-Key` لكل POST ويدعم إعادة المحاولة بالمفتاح الثابت نفسه.
## التضاريس وDEM — المرحلة الثالثة

أضيفت وحدة SRTM/DEM تنفذ اكتشاف البلاطات وتنزيل HGT والتحقق والفسيفساء وإعادة الإسقاط، وتحليل D8 وتراكم المساحة وشبكة المجاري وحدود حوض المصب في PR #87. يلزم أن يغطي DEM كامل الحوض، وتظل المقارنة المستقلة مع GIS مرجعي والتحقق الحقلي خارج ما تثبته الاختبارات الحالية. لا يستخدم DEM وحده للتنبؤ بالسيول أو إصدار توصية ري.

## Phase 3 development — scientific agronomy and hydrology

The active implementation is tracked in [PR #87](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/pull/87), which is open and marked ready for review (not draft). The current head must pass all required CI workflows before merge.

- NASA SRTMGL1 V003 tile discovery/download, projected DEM preparation, D8 flow direction/accumulation, stream-network extraction and pour-point catchment delineation are implemented as protected backend services.
- IMERG half-hourly granules are aggregated to catchment-area mean rainfall using cell-intersection area weights and explicit coverage checks; the flash-flood screen is catchment-, region- and season-scoped. It does not claim discharge, flood depth, probability or an official warning.
- Crop/pathogen-specific local surveillance contexts cover date-palm Graphiola and red palm weevil, Lahij mango/guava Bactrocera zonata, Yemen coffee berry moth versus dieback, and historical sorghum shootfly/stem-borer monitoring. These models require scoped evidence and never diagnose from weather or prescribe pesticides.
- Yemen crop-calendar, local cultivar, seasonal suitability and phenology references are versioned and cited. The strict resolver requires crop/region/season/cultivar-scope matching and never promotes reference ranges to operational thresholds. The Hadhramaut 2018 calendars remain historical monthly references; FAO GIEWS 2026 is a broad national seasonal reference.
- Numeric crop/disease/pest thresholds remain disabled unless a source is explicit and applicable to the crop, cultivar, region and season. Missing local evidence returns NOT_ASSESSED.
- The backend terrain cache is ephemeral unless `ROOTPULSE_TERRAIN_CACHE_DIR` is configured to a persistent deployment volume.
- No field calibration, field acceptance, hydraulic flood simulation or direct Jinoh-app merge is claimed. Phase 4 is integration preparation and API/app contract work in this repository; actual merge and field acceptance remain with the Jinoh owner after the five development phases and handoff.

See `docs/PHASE_03_SCIENTIFIC_HYDROLOGY_AND_AGRONOMY_COMPLETION_AR.md` for methods, references, limitations and the phase closure gate, and `docs/PHASE_03_INDEPENDENT_BENCHMARKS_AR.md` for published and analytic reference comparisons.
