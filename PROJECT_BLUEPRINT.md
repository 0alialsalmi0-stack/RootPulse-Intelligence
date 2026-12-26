
# RootPulse Intelligence

## الحالة الحالية المعتمدة للمشروع — 26 ديسمبر 2026

المرجع الوحيد لترقيم مراحل المنتج هو `docs/PRODUCT_ROADMAP_FIVE_PHASES_AR.md`. هذا الملف `PROJECT_BLUEPRINT.md` وثيقة تصور أقدم؛ لا يجوز استخدام تقسيمه المرحلي التاريخي بعد الآن. عند أي تعارض، تكون الأولوية لدستور المنتج `docs/ROOTPULSE_PRODUCT_CONSTITUTION_AR.md`، والخارطة الخمسية، وسجل التنفيذ `docs/ROOTPULSE_EXECUTION_TRACKER_AR.md`، ثم تعليمات `AGENTS.md`.

- المراحل المعتمدة للمنتج خمس فقط. مراحل التنفيذ القديمة في هذا الملف لا تنشئ مراحل إضافية ولا تعيد الترقيم.
- لا تُطلب من المزارع إلا المدخلات البسيطة المسموح بها في دستور المنتج: الموقع، حدود القطعة، نوع المحصول، ويمكن إضافة اسم المزرعة ومصدر المياه وطريقة الري. لا يُطلب منه إدخال معاملات فنية أو علمية.
- لا يشترط تشغيل المنتج حساسات أو محطات داخل المزرعة.
- لا تُعرض كمية ري أو مدة تشغيل مضخة إلا بعد اجتياز جميع بوابات الأدلة والتحقق المستقل؛ وإلا تعرض حالة غير مقيمة أو إرشاداً نوعياً.
- حالة نقاط المرحلة الأولى وآخر SHA ونتائج الاختبارات تُقرأ من سجل التنفيذ، ولا تُستنتج من هذا الملف التاريخي.
## Agricultural Water Requirements and Smart Irrigation System
### Hadramout Edition — Project Blueprint v1.0

---

## 1. Project Identity

Project name: RootPulse Intelligence

Target region: Hadramout, Yemen

Primary purpose:
Build an independent agricultural intelligence module that calculates crop water requirements and converts scientific calculations into simple irrigation instructions understandable by farmers with limited literacy and technical knowledge.

Integration target:
Jinoh Agricultural Calendar (external Android application).

Development model:
Independent software module with a documented integration interface. The original Jinoh source code is not required for development.

Primary language:
Java.

Android delivery:
Standalone Android application (APK). Optional AAR packaging is a separate future integration deliverable, not the primary application target.

Backend:
Independent REST API service.

User interface:
Arabic-first, visual, simple, and accessible.

---

## 2. Core Design Principle

The scientific engine must be sophisticated internally, while the farmer interface must remain simple.

The farmer should not need to understand:
- Satellite data.
- Evapotranspiration equations.
- Crop coefficients.
- Soil water balance.
- API services.
- Remote sensing indicators.

The farmer should receive a clear explanation of the parcel's current status and, only when supported by sufficient evidence:
- Whether irrigation appears necessary now or can be deferred.
- A suggested water quantity only when every required agronomic, soil-water, rainfall, area and system-efficiency input is verified and the quantitative release gate passes.
- Irrigation duration only when the required water volume and measured/verified system flow rate are available.
- A clear warning or NOT_ASSESSED state when evidence is insufficient, stale, contradictory or outside the model's validated scope.

The system must never present an uncertain estimate as a confirmed measurement.

---

## 3. Geographic Scope

Initial geographic scope:
All agricultural areas of Hadramout Governorate.

The system must support:
- Wadi Hadramout.
- Wadi Hajar.
- Coastal agricultural areas.
- Other agricultural districts and locations that can be added later.

Each field must have its own geographic coordinates and agricultural profile.

The architecture must allow additional regions without changing the calculation engine.

---

## 4. Supported Crop Groups

### 4.1 Date palms and local trees
- Date palm.
- Coconut (locally called Al-Kazab).
- Sidr.
- Samar.
- Qaradh.

### 4.2 Cereals and fodder
- Maize.
- Sorghum.
- Wheat.
- Sesame.
- Alfalfa.

### 4.3 Vegetables and cash crops
- Onion.
- Tomato.
- Potato.
- Garlic.
- Radish.
- Watermelon.
- Tobacco.

### 4.4 Fruits and citrus
- Mango.
- Papaya.
- Lemon.
- Pomegranate.
- Guava.

The crop catalog must be extensible.

Every crop profile should support:
- Crop identification.
- Scientific name, where verified.
- Crop growth stages.
- Crop coefficient (Kc).
- Root depth.
- Depletion fraction (p).
- Growth-stage duration.
- Soil and climate suitability parameters.
- Source and confidence level of each parameter.

Crop parameters must not be invented or falsely described as locally calibrated.

---

## 5. Supported Water Sources

Each agricultural field may use one or more water sources:

- Flood and spate water.
- Groundwater wells.
- Springs.
- Natural water sources.

The system must record:
- Water source type.
- Available water quantity, if known.
- Water availability schedule, if known.
- Salinity, if measured.
- Water quality information, if available.

Water source type alone must not be treated as a measurement of water availability or quality.

---

## 6. Supported Irrigation Methods

The system must support:

1. Drip irrigation.
2. Surface and basin flooding.
3. Furrow irrigation.
4. Sprinkler irrigation.
5. Micro-sprinkler irrigation.
6. Subsurface drip irrigation.
7. Other methods through an extensible configuration.

Each irrigation profile should support:
- Irrigation method.
- Application efficiency.
- Flow rate.
- Number of emitters or sprinklers.
- Emitter discharge.
- Operating pressure, where relevant.
- Field area.
- Irrigation duration.
- Measured or estimated efficiency.
- Parameter source and confidence.

A farmer must not be required to know technical equipment specifications.

The application should offer simple choices and allow an agricultural technician to enter advanced settings.

---

## 7. Scientific Calculation Engine

The water calculation engine must be modular and independently testable.

### 7.1 Reference evapotranspiration

Calculate reference evapotranspiration (ET0) using the FAO-56 Penman-Monteith method whenever sufficient meteorological inputs are available.

Required weather variables may include:
- Minimum and maximum air temperature.
- Relative humidity.
- Wind speed.
- Solar radiation or sunshine duration.
- Atmospheric pressure or elevation.

Missing inputs must be handled explicitly.

Alternative estimation methods may be provided only when their limitations are documented.

### 7.2 Crop evapotranspiration

Calculate:

ETc = Kc × ET0

Where:
- ETc is crop evapotranspiration.
- Kc is the crop coefficient.
- ET0 is reference evapotranspiration.

Kc must depend on crop type and growth stage.

### 7.3 Effective rainfall

Estimate effective rainfall using a documented method appropriate to the available data.

Do not permanently assume that effective rainfall equals a fixed percentage of total rainfall.

### 7.4 Root-zone soil water balance

Track:
- Root-zone water depletion.
- Effective rainfall.
- Irrigation.
- Crop water use.
- Root-zone available water.
- Readily available water.
- Soil water deficit.

Support different soil types and root depths.

### 7.5 Net irrigation requirement

Calculate the water required to restore the target root-zone water condition.

The target condition must be configurable.

Do not assume that every irrigation event must restore the soil to field capacity.

### 7.6 Gross irrigation requirement

Account for irrigation application efficiency:

Gross irrigation requirement = Net irrigation requirement / Application efficiency

Application efficiency must be validated and its source recorded.

### 7.7 Irrigation volume

Calculate irrigation volume using field area and water depth.

Unit conversions must be tested.

Useful conversions:
- 1 mm over 1 hectare = 10 cubic metres.
- 1 cubic metre = 1,000 litres.

### 7.8 Irrigation duration

When equipment flow rate is known:

Irrigation duration = Required irrigation volume / Total applied flow rate

The system must distinguish between:
- Water volume.
- Flow rate.
- Irrigation duration.

Never calculate operating time when the necessary flow information is unavailable.

---

## 8. Soil Profiles

The system must support:
- Sandy soil.
- Loamy sand.
- Loam.
- Clay loam.
- Clay.
- Other configurable soil classes.

Soil parameters may include:
- Field capacity.
- Permanent wilting point.
- Available water capacity.
- Infiltration characteristics.
- Rooting depth.
- Bulk density, when available.

Soil properties must be sourced from measurements or documented datasets.

Generic soil categories must be labeled as estimates.

---

## 9. Weather and Satellite Data

The system architecture must support external data providers.

Weather:
- Temperature.
- Rainfall.
- Humidity.
- Wind speed.
- Solar radiation.

Satellite and environmental indicators:
- Sentinel-2 vegetation indices.
- Landsat surface temperature products.
- Soil moisture datasets, where appropriate.
- Terrain and elevation datasets.

Potential processing infrastructure:
- Google Earth Engine.
- Copernicus data services.
- NASA and other documented public datasets.

Satellite indicators are supporting evidence. They must not be treated as direct measurements of root-zone soil moisture unless the data product actually measures that variable.

All data records must include:
- Source.
- Acquisition date.
- Processing date.
- Spatial resolution, when known.
- Quality status.
- Missing-data status.

Credentials must remain on the backend. Never embed private API keys or Earth Engine service credentials in the Android application.

---

## 10. Farmer Experience

The farmer interface must be:
- Arabic-first.
- Image-based.
- Simple.
- Accessible to users with limited literacy.
- Usable on Android phones.

The farmer should register a field using a guided process.

The farmer-facing onboarding inputs are limited to:
- Farm location.
- Farmer-confirmed plot boundary.
- Crop type.
- Optional farm name.
- Optional water source.
- Optional irrigation method.

Do not turn soil texture, planting date, crop stage, root depth, field capacity, wilting point, Kc, ET0/ETc, irrigation efficiency, flow rate, salinity, or satellite indicators into required farmer inputs. The system must derive them from documented sources where possible, or report them as unavailable/uncertain.

The system should remember the field profile.

Daily output:
- Irrigation recommendation.
- Suggested water volume.
- Irrigation duration, if calculable.
- Next irrigation review.
- Warning messages.
- Explanation using simple Arabic.

Voice guidance may be added as a separate module.

Never use color alone to communicate a warning.

---

## 11. Expert and Administration Interface

An advanced interface must allow authorized agricultural specialists to:
- Review crop parameters.
- Update local coefficients.
- Review weather and satellite data.
- Inspect calculation results.
- View confidence and quality indicators.
- Manage fields and crop profiles.
- Export reports.
- Audit changes to scientific parameters.

Changes to scientific parameters must be logged.

---

## 12. Software Architecture

The project must remain independent of the Jinoh application.

Planned architecture:

rootpulse/
  android/
    rootpulse/
      src/main/java/
  backend/
  shared/
  data/
    crop_profiles/
    soil_profiles/
    irrigation_profiles/
  docs/
  tests/
  examples/
  README.md
  PROJECT_BLUEPRINT.md

The architecture will separate:
- Scientific calculation engine.
- Agricultural data models.
- Weather and satellite providers.
- Backend services.
- Android user interface.
- Jinoh integration interface.
- Automated tests.

The exact package structure will be finalized during implementation.

---

## 13. API and Integration

The backend must expose documented REST endpoints.

Planned operations:
- Register a field.
- Retrieve crop profiles.
- Retrieve weather data.
- Calculate water requirements.
- Retrieve irrigation recommendations.
- Retrieve field history.
- Retrieve data quality information.

The Android module must communicate through stable interfaces.

Integration must not require access to the original Jinoh source code during our independent development.

Final integration into Jinoh will require the application developer to add the AAR or connect to the documented API.

---

## 14. Data Quality and Scientific Safety

Every calculated recommendation must identify:
- Input data availability.
- Missing variables.
- Parameter source.
- Estimation assumptions.
- Calculation timestamp.
- Confidence or quality status.

The system must support these states:
- VERIFIED_INPUTS.
- ESTIMATED_INPUTS.
- INSUFFICIENT_DATA.
- DATA_ERROR.

The application must avoid issuing a precise irrigation quantity when essential inputs are missing.

Local field calibration is required before claiming validated irrigation recommendations for Hadramout.

---

## 15. Canonical Product Roadmap — Five Phases Only

The former six-stage list is superseded. The product roadmap is governed exclusively by `docs/PRODUCT_ROADMAP_FIVE_PHASES_AR.md`:

1. **Phase 1 — Agricultural sensing system:** source registry, evidence contracts, multi-source collection, quality/provenance, spatial coverage, persistence and safe scheduling.
2. **Phase 2 — Sensorless agricultural intelligence:** parcel time series, crop/phenology inference, vegetation-health change monitoring, water-state estimation and farmer-facing explanations.
3. **Phase 3 — Smart advisory engine:** evidence-backed qualitative guidance, guarded quantitative irrigation recommendations, and climate/hydrology/health alerts.
4. **Phase 4 — Yemeni crop references and calendars:** crop/variety catalogue, regional calendars, crop coefficients, root-depth references, and reviewed pest/disease thresholds.
5. **Phase 5 — Scientific validation and Genoua handoff:** independent benchmarks, operational/security/device acceptance, approved integration contract, and reproducible delivery package.

Each phase contains five ordered work items in `docs/ROOTPULSE_EXECUTION_TRACKER_AR.md`. A later phase must not start as an accepted workstream until the prior phase exit gate is documented on one exact commit. Historical PR/workstream labels do not change these five product phases.

---

## 16. Acceptance Criteria

The project is considered technically ready for a controlled application release only when:

- Java source compiles successfully.
- Scientific calculation tests pass.
- Unit conversions are verified.
- Crop profiles are documented.
- Irrigation methods are tested.
- API contracts are documented and tested.
- Missing data is handled safely.
- Android application Debug APK builds successfully; signed Release build is a separate acceptance gate.
- Integration example runs.
- Documentation is complete.

Field validation must be reported separately from software testing.

---

## 17. Non-Goals and Restrictions

This project is not:
- The EPAY platform.
- A replacement for the Jinoh application.
- A claim of locally validated agricultural science before field testing.
- A system that assumes every farmer has internet access.
- A system that assumes all fields use the same irrigation method.

The project must be independent, modular, extensible, and suitable for future integration.

---

## 18. Project Rule

Build the scientific engine first.

Keep the farmer interface simple.

Use documented data and parameters.

Test every calculation.

Never invent measurements.

Never claim a feature is complete before it has been implemented and verified.

End of Blueprint.
