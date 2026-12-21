# RootPulse persistent farm data — migration foundation

## Purpose

This migration establishes a durable PostgreSQL data model for farmer-owned records. It is deliberately separate from `rootpulse_provider_payload_cache`, which is a temporary provider-response cache and must never be treated as the system of record.

## Objects

- `rootpulse_accounts`: stable authenticated subject identifier.
- `rootpulse_farms`: owner-scoped farm records and optional location anchor.
- `rootpulse_plots`: owner-scoped plot records and GeoJSON boundaries.
- `rootpulse_farm_operations`: immutable field-operation/event history.
- `rootpulse_assessments`: dated analysis snapshots with status and provenance.
- `rootpulse_schema_migrations`: applied migration ledger.

## Security and integrity properties

- Every farm, plot, operation and assessment is scoped to `owner_subject`.
- Composite foreign keys ensure a plot, operation or assessment cannot be attached to another owner's farm/plot by supplying an unrelated identifier.
- No public registration, shared API token, or client-supplied owner identity is introduced by this migration.
- UUIDs are supplied by the application; this migration does not require privileged database extensions.
- Geometry is stored as JSONB. API-layer validation must enforce GeoJSON Polygon/MultiPolygon, WGS84 coordinate ranges, topology validity, and size limits before insert/update. JSONB type checks alone do not validate geometry.
- Farm/plot archival is soft deletion. Historical operations and assessments remain linked and are not silently erased.
- Assessment results and provenance are immutable snapshots by application policy; corrections should create a new assessment.

## Deployment contract

Use a dedicated database URL named `ROOTPULSE_FARM_DATABASE_URL`. Do not reuse `ROOTPULSE_PROVIDER_CACHE_DATABASE_URL` unless an operator intentionally provisions a separate database/schema and accepts the operational coupling. Never put either DSN in Android, source control, logs, or chat.

This migration is not auto-applied by API startup. Apply it through a controlled deployment migration step, then verify the migration ledger and table/index presence. The API must remain fail-closed if persistent storage is required but unavailable; it must not silently fall back to process memory for farmer records.

## Not implemented by this schema alone

This is the storage foundation only. It does not yet add CRUD endpoints, authenticated subject propagation, conflict resolution, offline outbox synchronization, retention/export workflows, or production backup/restore. Those are separate implementation and acceptance gates. In particular, the current pilot JWT is a single configured account; do not claim multi-user readiness until a real account/identity provider and per-user authorization tests exist.
