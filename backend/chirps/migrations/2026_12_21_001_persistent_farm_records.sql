-- RootPulse persistent farmer data foundation.
-- PostgreSQL only. Provider payload cache remains a separate subsystem.
-- Geometry is stored as validated GeoJSON (WGS84) without requiring PostGIS.
BEGIN;

CREATE TABLE IF NOT EXISTS rootpulse_schema_migrations (
    version TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rootpulse_accounts (
    subject TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rootpulse_accounts_subject_nonempty CHECK (length(btrim(subject)) > 0)
);

CREATE TABLE IF NOT EXISTS rootpulse_farms (
    farm_id UUID PRIMARY KEY,
    owner_subject TEXT NOT NULL REFERENCES rootpulse_accounts(subject) ON DELETE RESTRICT,
    client_farm_id TEXT,
    name TEXT NOT NULL,
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    timezone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    archived_at TIMESTAMPTZ,
    CONSTRAINT rootpulse_farms_name_nonempty CHECK (length(btrim(name)) > 0),
    CONSTRAINT rootpulse_farms_latitude_range CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
    CONSTRAINT rootpulse_farms_longitude_range CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
    CONSTRAINT rootpulse_farms_client_id_owner_unique UNIQUE (owner_subject, client_farm_id),
    CONSTRAINT rootpulse_farms_id_owner_unique UNIQUE (farm_id, owner_subject)
);

CREATE INDEX IF NOT EXISTS rootpulse_farms_owner_updated_idx
    ON rootpulse_farms (owner_subject, updated_at DESC)
    WHERE archived_at IS NULL;

CREATE TABLE IF NOT EXISTS rootpulse_plots (
    plot_id UUID PRIMARY KEY,
    farm_id UUID NOT NULL,
    owner_subject TEXT NOT NULL,
    client_plot_id TEXT,
    name TEXT NOT NULL,
    geometry_geojson JSONB NOT NULL,
    crop_code TEXT,
    planting_date DATE,
    area_m2 DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    archived_at TIMESTAMPTZ,
    CONSTRAINT rootpulse_plots_name_nonempty CHECK (length(btrim(name)) > 0),
    CONSTRAINT rootpulse_plots_geometry_object CHECK (jsonb_typeof(geometry_geojson) = 'object'),
    CONSTRAINT rootpulse_plots_area_positive CHECK (area_m2 IS NULL OR (area_m2 > 0 AND area_m2 < 'Infinity'::double precision)),
    CONSTRAINT rootpulse_plots_farm_owner_fk
        FOREIGN KEY (farm_id, owner_subject)
        REFERENCES rootpulse_farms (farm_id, owner_subject) ON DELETE RESTRICT,
    CONSTRAINT rootpulse_plots_client_id_farm_unique UNIQUE (farm_id, client_plot_id),
    CONSTRAINT rootpulse_plots_id_owner_unique UNIQUE (plot_id, owner_subject)
);

CREATE INDEX IF NOT EXISTS rootpulse_plots_farm_updated_idx
    ON rootpulse_plots (farm_id, updated_at DESC)
    WHERE archived_at IS NULL;

CREATE TABLE IF NOT EXISTS rootpulse_farm_operations (
    operation_id UUID PRIMARY KEY,
    farm_id UUID NOT NULL,
    plot_id UUID,
    owner_subject TEXT NOT NULL,
    operation_type TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rootpulse_operations_type_valid CHECK (operation_type IN ('IRRIGATION', 'OBSERVED_RAINFALL', 'FIELD_OBSERVATION')),
    CONSTRAINT rootpulse_operations_payload_object CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT rootpulse_operations_farm_owner_fk
        FOREIGN KEY (farm_id, owner_subject)
        REFERENCES rootpulse_farms (farm_id, owner_subject) ON DELETE RESTRICT,
    CONSTRAINT rootpulse_operations_plot_owner_fk
        FOREIGN KEY (plot_id, owner_subject)
        REFERENCES rootpulse_plots (plot_id, owner_subject) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS rootpulse_operations_farm_time_idx
    ON rootpulse_farm_operations (farm_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS rootpulse_operations_plot_time_idx
    ON rootpulse_farm_operations (plot_id, occurred_at DESC)
    WHERE plot_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS rootpulse_assessments (
    assessment_id UUID PRIMARY KEY,
    farm_id UUID NOT NULL,
    plot_id UUID,
    owner_subject TEXT NOT NULL,
    assessment_date DATE NOT NULL,
    status TEXT NOT NULL,
    request_id TEXT,
    result JSONB NOT NULL,
    provenance JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rootpulse_assessments_status_valid
        CHECK (status IN ('COMPLETE', 'PARTIAL', 'FAILED', 'PENDING')),
    CONSTRAINT rootpulse_assessments_result_object CHECK (jsonb_typeof(result) = 'object'),
    CONSTRAINT rootpulse_assessments_provenance_object CHECK (jsonb_typeof(provenance) = 'object'),
    CONSTRAINT rootpulse_assessments_farm_owner_fk
        FOREIGN KEY (farm_id, owner_subject)
        REFERENCES rootpulse_farms (farm_id, owner_subject) ON DELETE RESTRICT,
    CONSTRAINT rootpulse_assessments_plot_owner_fk
        FOREIGN KEY (plot_id, owner_subject)
        REFERENCES rootpulse_plots (plot_id, owner_subject) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS rootpulse_assessments_farm_date_idx
    ON rootpulse_assessments (farm_id, assessment_date DESC, created_at DESC);

CREATE INDEX IF NOT EXISTS rootpulse_assessments_plot_date_idx
    ON rootpulse_assessments (plot_id, assessment_date DESC, created_at DESC)
    WHERE plot_id IS NOT NULL;

INSERT INTO rootpulse_schema_migrations (version, description)
VALUES ('2026_12_21_001', 'Owner-scoped persistent farms, plots, operations and assessment history')
ON CONFLICT (version) DO NOTHING;

COMMIT;
