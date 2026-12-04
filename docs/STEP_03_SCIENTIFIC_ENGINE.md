
# RootPulse Intelligence
# Step 03 — Scientific Engine Verification

## Scope

Review and verify the existing scientific calculation engine.

## Reviewed components

- Fao56PenmanMonteith
- CropEvapotranspiration
- RootZoneWaterBalance
- IrrigationCalculator
- CropWaterRequirementEngine
- CropPlotIrrigationEngine
- CropProfileCurveAdapter
- RecommendationQuality
- PlotIrrigationAssessment

## Scientific methods

### Reference evapotranspiration

FAO-56 Penman-Monteith daily equation.

Inputs:
- Minimum and maximum air temperature.
- Relative humidity.
- Wind speed at 2 m.
- Solar radiation.
- Elevation.
- Latitude.
- Day of year.

Humidity methods:
- RHmax/RHmin pathway.
- RHmean fallback pathway.

### Crop evapotranspiration

ETc = Kc × ET0

Kc is interpolated over the four crop growth stages.

### Root-zone water balance

TAW = 1000 × (FC − WP) × Zr

RAW = p × TAW

The water balance retains the existing separation between:
- Crop evapotranspiration.
- Effective rainfall.
- Net irrigation.
- Root-zone depletion.
- Excess water.

### Irrigation volume

Net volume (m3) = Net depth (mm) × Area (ha) × 10

Gross volume = Net volume / Application efficiency

Operating duration is only calculated when a valid flow rate exists.

## Reference validation

FAO-56 Example 18:
- Location: Uccle, Belgium.
- Day of year: 187.
- Latitude: 50.80 degrees.
- Elevation: 100 m.
- Tmin: 12.3 C.
- Tmax: 21.5 C.
- RHmax: 84%.
- RHmin: 63%.
- Wind at 2 m: 2.078 m/s.
- Solar radiation: 22.07 MJ/m2/day.

Expected ET0:
Approximately 3.88 mm/day.

Reference:
FAO Irrigation and Drainage Paper 56, Chapter 4, Example 18.

## Scope protection

No crop coefficients, root depths, soil values, or depletion fractions are changed by this stage.

No local calibration is claimed.

No field-validation claim is made.

## Verification status

SCIENTIFIC_ENGINE_REVIEWED_PENDING_CI

This stage can only be marked complete after:
- FAO reference test passes.
- Crop-stage tests pass.
- Existing unit tests pass.
- Android Debug build passes.
- Android Lint and Gradle check pass.
