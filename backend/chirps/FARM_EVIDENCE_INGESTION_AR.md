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
    "geometry": null
  },
  "assessment_date": "2026-12-17",
  "forecast_days": 7
}
```

The Android client should populate these values from the saved farm record.
`geometry` is optional and must be an existing farmer-confirmed WGS84
Polygon/MultiPolygon. The service never fabricates a parcel boundary around a
farm coordinate.

## Provider behavior

- **Open-Meteo:** retrieves a validated forecast for the saved farm coordinate.
  Its ET0 and raw precipitation retain provider provenance. Raw precipitation
  is never relabelled as effective rainfall. Existing access-mode and licensing
  configuration in `open_meteo_access.py` remains enforced.
- **Copernicus Sentinel-2:** when a parcel polygon exists, searches the
  preceding 30-day interval, selects the latest scene with required approved
  assets, and invokes the existing calibrated/cloud-screened L2A processor.
  If no polygon exists, parcel processing is explicitly deferred.
- **FAO WaPOR v3:** always discovers the public mapset catalogue. Polygon
  statistics are produced only when a polygon exists and
  `ROOTPULSE_WAPOR_MAPSET_CODE` explicitly selects a known mapset. The service
  does not guess which WaPOR variable is agronomically appropriate.

Provider failures are isolated: one unavailable provider does not suppress
results from other providers. Each provider has its own status and provenance.

## Important limits

This endpoint is an ingestion/orchestration layer, not the root-zone water
balance engine. It does not merge or average unrelated provider values, infer
effective rainfall, interpret NDVI/NDMI as root-zone moisture, or issue an
irrigation amount/instruction. All responses set
`operational_recommendation_allowed=false`.

A missing plot polygon does not prevent weather retrieval. It only prevents
parcel-specific satellite summaries; the existing farm onboarding flow remains
unchanged. The API must be deployed and securely connected before Android can
consume this endpoint in production.
