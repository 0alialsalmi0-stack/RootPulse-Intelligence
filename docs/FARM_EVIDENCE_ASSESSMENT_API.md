# Farm evidence assessment API

## Endpoint

`POST /v1/agronomy/farm-evidence/assess`

The endpoint accepts a normalized evidence bundle for one farm and one
farm-local assessment date. It requires the existing API Bearer authentication
policy. Local unauthenticated access is available only when the existing
development-only environment switch is explicitly enabled.

## Request shape

```json
{
  "farm": {
    "farm_id": "farm-001",
    "crop_code": "TOMATO",
    "timezone": "Asia/Aden",
    "latitude": 15.5,
    "longitude": 48.2,
    "planting_date_iso": "2026-10-01"
  },
  "assessment_date": "2026-12-17",
  "weather": null,
  "water_balance": null,
  "operations": [],
  "sentinel2": null,
  "wapor": null,
  "calendar": null,
  "soilgrids": null,
  "historical_weather": null
}
```

Each source object must follow the normalized contract documented in
`FARM_EVIDENCE_ASSESSMENT_AR.md`. The endpoint does not fetch providers itself:
it assesses supplied, already-normalized evidence. This prevents the API from
silently substituting missing data or confusing different provider periods.

## Response contract

- Returns farm ID, crop code, assessment date and a status.
- Reports each evidence source separately, including quality and limitations.
- Accepts SoilGrids 2.0 water-retention predictions with six depth intervals and Q0.05/Q0.5/Q0.95 quantiles; reports hydraulic consistency.
- Derives a non-operational crop-soil TAW outer sensitivity envelope from marginal SoilGrids quantiles and the FAO crop root-depth reference range; it is not a current root-zone state or statistical confidence interval.
- Uses the existing optional farm planting date and selected FAO-56 Table 11 planting-window scenarios to estimate a reference growth stage and stage Kc range; missing or non-matching dates remain unresolved.
- Validates a daily ERA5-Seamless historical series against the saved farm coordinates/timezone, date coverage, units and publication delay; raw precipitation and ET0 remain separate.
- Returns HTTP 422 for malformed or contextually invalid input.
- Always returns `operational_recommendation_allowed=false`.

## Security and operational boundary

The endpoint is protected by the existing Bearer authentication dependency.
It does not change the Android onboarding flow or expose provider credentials.
It is not a replacement for the signed, evidence-gated irrigation advisory
endpoint. It does not issue a watering amount, runtime, or instruction.

## Next integration

The automatic collection endpoint already retrieves provider evidence for
saved farm coordinates/polygons. The next integration is to connect its
normalized output and the Android farm-operation log to this assessment
endpoint, then to the continuous daily root-zone balance. Preserve source
provenance and provider-specific quality states throughout that pipeline.


## Historical daily weather

The optional `historical_weather` object accepts the normalized ERA5-Seamless
daily reanalysis payload. It must match the farm's saved coordinates and IANA
timezone, contain one ordered record per calendar day, use mm/day units, and
be outside the provider's five-day publication delay. The response retains
daily raw precipitation and reference ET0 separately. Raw precipitation is
not effective rainfall; reanalysis is not a station observation; no current
root-zone depletion or irrigation instruction is derived.
