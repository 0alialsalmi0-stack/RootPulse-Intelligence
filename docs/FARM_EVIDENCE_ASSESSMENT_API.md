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


## Combined collection and assessment endpoint

`POST /v1/agronomy/farm-evidence/evaluate` performs the supported provider
collection and then assesses only evidence whose semantics match the
assessment contract. It accepts the existing saved farm context, an
assessment date, a forecast horizon, and optional already-recorded farm
operations / normalized water-balance state.

The response contains:
- `collection`: the unmodified provider-specific payloads and their statuses.
- `assessment`: the farm-scoped evidence assessment, when crop and timezone
  context are available.
- `assessment_mapping`: an explicit list of sources mapped to the assessment
  and sources retained but not normalized.

Current mapping rules:
- Open-Meteo forecast ET0 is mapped only when the provider identity, source
  status, assessment-date record and ET0 value are valid.
- ERA5-Seamless historical weather retains its original daily payload and
  provenance.
- Sentinel-2 maps only its processed parcel scene indicators.
- SoilGrids maps as a static model estimate.
- WaPOR is retained in the collection but not yet mapped: mapset variable,
  native unit and period metadata need an explicit safe conversion.
- No Yemen crop-calendar zone is inferred by this endpoint yet.

This endpoint does not create a root-zone water balance when no valid state
and operation history is supplied. It always returns
`operational_recommendation_allowed=false`; it is not an irrigation-order
endpoint. The route uses the same protected API authentication as other
agronomy endpoints.


### Multi-day root-zone forecast sensitivity

When the current forecast and SoilGrids/FAO crop-soil TAW envelope are available,
the combined evaluation also returns `forecast_water_balance` for up to seven
consecutive future days.

- It propagates low/high endpoint scenarios for TAW, current depletion, daily
  reference Kc, and effective-rainfall bounds.
- If no current depletion state is supplied and validated for the assessment
  date, the initial depletion interval spans `0..TAW_max`; the response is
  marked `SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED`.
- Raw forecast precipitation is used only to bound effective rainfall between
  zero and raw precipitation. It is not converted into an effective-rainfall
  point estimate.
- It uses reference Kc without local climate adjustment and a mature-rooting
  TAW sensitivity envelope; neither is a measured current root-zone state.
- Scenario counts describe deterministic endpoints, not probabilities.

The response never emits an irrigation depth, timing or runtime and always
sets `operational_recommendation_allowed=false`. Missing or discontinuous
forecast records defer this sub-result without discarding the other evidence.


### Logged operation propagation

The sensitivity simulator can start from a continuous water-balance state dated
the assessment day or the preceding local farm day. For a preceding-day state,
current-day irrigation and observed-rainfall operations are mapped into separate
daily bounds:
- Measured observed rainfall replaces, rather than averages with, forecast precipitation. Estimated rainfall is retained in the output but does not replace the forecast rainfall bound.
- Measured irrigation depth is treated as gross applied depth; net root-zone input
  is bounded from zero to the measured amount because application efficiency
  and retained water are not independently measured. Estimated or unquantified
  irrigation expands the net-input interval to zero through TAW.
- Unquantified irrigation expands the net-input bound from zero to the full TAW.
- Operation timestamps are converted to the farm's IANA timezone and matched
  to farm/plot scope.
- If same-day operation order relative to a same-day state is unknown, the
  same-day depletion point is discarded and the model starts from a full
  unknown prior-day depletion interval while applying that day's operation.
- A state older than the prior local day is not reused. The model starts from
  a full unknown prior-day interval; older operations are not replayed and are
  subsumed by that unknown interval, while current-day operations are applied.

A missing irrigation log is not proof that irrigation did not occur. The
simulation records zero *logged* irrigation for that day and explicitly keeps
this limitation in its output.


The normalized operation object uses `operation_id`, `farm_id`, optional
`plot_id`, `type` (`IRRIGATION`, `OBSERVED_RAINFALL`, or
`FIELD_OBSERVATION`), timezone-aware `occurred_at`, optional
`water_depth_mm`, and `quantity_basis` (`MEASURED`, `ESTIMATED`, or
`NOT_QUANTIFIED`). Plot-specific operations are applied only when the supplied
water-balance state identifies that plot; otherwise only farm-level operations
are considered.


## Stage climate context

The assessment response includes `evidence.stage_climate_context`. It uses the resolved FAO-56 stage window and validated ERA5-Seamless daily RHmin and mean 10 m wind records. Complete stage means are emitted only when the entire stage window is covered; otherwise the response reports a provisional stage-to-date mean or an explicit coverage gap. This context is not an irrigation instruction.


## Climate-adjusted crop coefficient reference

The assessment response includes `evidence.climate_adjusted_crop_coefficients`.
It uses only complete, provenance-checked ERA5-Seamless mid-season and
late-season stage means, together with the versioned FAO-56 Revised Edition
(2025) crop reference catalogue. Kc_mid and Kc_end use separate stage means
and separate FAO equations. Provisional or incomplete stage climate is never
used for adjustment. The response retains reference ranges and management
scenarios; crop height is not represented as a measured field value.

This result remains reference-only and sets
`operational_use_allowed=false`. It does not authorize ETc, irrigation depth,
timing or runtime. See `docs/CROP_KC_CLIMATE_ADJUSTMENT_AR.md`.
