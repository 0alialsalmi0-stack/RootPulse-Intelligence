# Automatic farm evidence collection

## Endpoint

`POST /v1/agronomy/farm-evidence/collect`

This endpoint starts provider retrieval for an existing farm record. It does not
change Android onboarding and does not ask the farmer to enter weather, soil
moisture, satellite indices, or other provider observations.

## Request

```json
{
  "farm": {
    "farm_id": "farm-001",
    "latitude": 15.5,
    "longitude": 48.2,
    "timezone": "Asia/Aden",
    "crop_code": "TOMATO",
    "planting_date_iso": "2026-10-01",
    "geometry": null
  },
  "assessment_date": "2026-12-17",
  "forecast_days": 7
}
```

The Android client should populate these values from the saved farm record.
`planting_date_iso` is optional and is passed through from the existing farm
record; it does not add a new onboarding question. `geometry` is optional and
must be an existing farmer-confirmed WGS84 Polygon/MultiPolygon. The service
never fabricates a parcel boundary around a farm coordinate.

## Provider behavior

- **Open-Meteo forecast:** retrieves a validated forecast for the saved farm
  coordinate. Its ET0 and raw precipitation retain provider provenance. Raw
  precipitation is never relabelled as effective rainfall. Existing access-mode
  and licensing configuration in `open_meteo_access.py` remains enforced.
- **Open-Meteo ERA5-Seamless historical reanalysis:** retrieves a rolling
  90-day daily history for precipitation and reference ET0 after resolving the
  farm timezone. The request ends at least five UTC days before collection to
  respect the archive publication delay. It is gridded reanalysis, not a
  weather-station observation. Raw precipitation remains separate from
  effective rainfall; the FAO-56 ET0 recalculation is diagnostic, not
  independent validation. The provider usage-mode and billing-equivalent
  estimate are preserved in the evidence payload.
- **CHIRPS v3 daily final:** retrieves a 31-day historical rainfall window
  for the existing farm point, or for the saved plot polygon when one exists.
  Because the final product is published monthly, ingestion applies a
  conservative 60-day publication lag; this is historical rainfall context,
  not a near-real-time rainfall feed. The `rnl` daily values are disaggregated
  from pentadal CHIRPS totals using ERA5, so they are not independent daily
  observations. Pixel support and missing values are retained, and no missing
  rainfall value is filled or averaged with Open-Meteo.
- **SoilGrids 2.0 WCS:** retrieves the 33 kPa and 1500 kPa volumetric
  water-retention predictions for all six native depth intervals and their
  Q0.05/Q0.5/Q0.95 quantiles. It uses the saved plot polygon when available,
  otherwise the farm coordinate. The REST API is not used. Native raster
  resolution, pixel support, missing layers and prediction quantiles are
  preserved. These are static model predictions, not laboratory or field
  measurements; the 33 kPa and 1500 kPa values are hydraulic reference
  proxies, not locally verified field capacity and wilting point.
- **Copernicus Sentinel-2:** when a parcel polygon exists, searches the
  preceding 30-day interval, selects the latest scene with required approved
  assets, and invokes the existing calibrated/cloud-screened L2A processor.
  If no polygon exists, parcel processing is explicitly deferred.
- **FAO WaPOR v3:** always discovers the public mapset catalogue. Polygon
  statistics are produced only when a polygon exists and both
  `ROOTPULSE_WAPOR_MAPSET_CODE` and `ROOTPULSE_WAPOR_RASTER_CODE` explicitly
  select the mapset and dated raster. The assessment mapper promotes only the
  dekadal RSM products `L1-RSM-D` and `L2-RSM-D`, and only when scale factor,
  temporal dimension metadata, valid-pixel support, geometry coverage and
  non-direct-measurement semantics pass validation. WaPOR RSM is a normalized
  relative root-zone moisture fraction: 0 corresponds to wilting point and 1
  to field capacity. The catalogue may label it as percent with scale 0.001;
  after raster scaling the normalized fraction is multiplied by 100 for the
  assessment's display field. A percent-valued identity-scale representation
  is accepted only when explicitly declared. Unknown units/scales, AETI/RET/
  other layers, missing period dates, point samples and inadequate polygon
  support remain visible in the collection but are not passed to the
  relative-moisture assessment. The assessment continues to treat WaPOR RSM
  as a remotely sensed/model-derived relative indicator, never as volumetric
  root-zone moisture or a standalone irrigation instruction.

Provider failures are isolated: one unavailable provider does not suppress
results from other providers. Each provider has its own status and provenance.
CHIRPS v3 final and ERA5-Seamless are separate reanalysis/rainfall evidence
streams. They are not averaged. Their raw precipitation is not effective
rainfall; the forecast remains a separate prospective evidence source.

## Important limits

This endpoint is an ingestion/orchestration layer, not the root-zone water
balance engine. It does not merge or average unrelated provider values, infer
effective rainfall, convert SoilGrids predictions into field measurements,
interpret NDVI/NDMI as root-zone moisture, or issue an irrigation
amount/instruction. All responses set
`operational_recommendation_allowed=false`.

A missing plot polygon does not prevent weather retrieval. It only prevents
parcel-specific satellite summaries; the existing farm onboarding flow remains
unchanged. The API must be deployed and securely connected before Android can
consume this endpoint in production.

The forecast response also derives an hourly-sampled daily minimum relative humidity at 2 m and arithmetic mean wind speed at 10 m. These fields are produced only for complete local days; partial current days and missing hourly samples remain unavailable. They remain weather evidence only. FAO-56 climate adjustment of Kc requires representative mean wind and minimum humidity over the relevant crop growth stage; a seven-day forecast is not substituted for those stage-period means.

When an existing planting date and unambiguous mid/late FAO-56 stage windows are available, the collector expands ERA5-Seamless history from the earliest relevant mid/late stage start to the latest publishable date (up to the provider's 366-day request limit), allowing a late-season assessment to retain the completed mid-season climate mean as well as the provisional late-season mean. Otherwise it retains the default recent-history window. The farmer is not asked for additional fields. Assessment preserves daily RHmin and mean 10 m wind separately and reports stage-to-date averages as provisional until the stage is fully covered.
