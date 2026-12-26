-- Crop-independent, owner-scoped evidence snapshots and scheduler run history.
-- Apply after 2026_12_21_001_persistent_farm_records.sql.
-- This migration does not infer a crop or create irrigation recommendations.
BEGIN;

CREATE TABLE IF NOT EXISTS rootpulse_evidence_snapshots (
    snapshot_id UUID PRIMARY KEY,
    farm_id UUID NOT NULL,
    plot_id UUID NOT NULL,
    owner_subject TEXT NOT NULL,
    assessment_date DATE NOT NULL,
    trigger_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    request_id TEXT,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_statuses JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_code TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT rootpulse_evidence_snapshots_trigger_valid
        CHECK (trigger_type IN ('ON_DEMAND', 'SCHEDULED')),
    CONSTRAINT rootpulse_evidence_snapshots_status_valid
        CHECK (status IN ('RUNNING', 'COMPLETE', 'PARTIAL', 'FAILED', 'SKIPPED')),
    CONSTRAINT rootpulse_evidence_snapshots_result_object
        CHECK (jsonb_typeof(result) = 'object'),
    CONSTRAINT rootpulse_evidence_snapshots_source_statuses_object
        CHECK (jsonb_typeof(source_statuses) = 'object'),
    CONSTRAINT rootpulse_evidence_snapshots_error_code_safe
        CHECK (error_code IS NULL OR error_code ~ '^[A-Z0-9_]{1,80}$'),
    CONSTRAINT rootpulse_evidence_snapshots_finished_after_start
        CHECK (completed_at IS NULL OR completed_at >= started_at),
    CONSTRAINT rootpulse_evidence_snapshots_farm_owner_fk
        FOREIGN KEY (farm_id, owner_subject)
        REFERENCES rootpulse_farms (farm_id, owner_subject) ON DELETE RESTRICT,
    CONSTRAINT rootpulse_evidence_snapshots_plot_owner_fk
        FOREIGN KEY (plot_id, owner_subject)
        REFERENCES rootpulse_plots (plot_id, owner_subject) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS rootpulse_evidence_snapshots_plot_history_idx
    ON rootpulse_evidence_snapshots (plot_id, assessment_date DESC, started_at DESC);

CREATE INDEX IF NOT EXISTS rootpulse_evidence_snapshots_owner_history_idx
    ON rootpulse_evidence_snapshots (owner_subject, farm_id, started_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS rootpulse_evidence_snapshots_one_running_per_plot_idx
    ON rootpulse_evidence_snapshots (plot_id)
    WHERE status = 'RUNNING';

INSERT INTO rootpulse_schema_migrations (version, description)
VALUES (
    '2026_12_24_001',
    'Crop-independent evidence snapshots and scheduled refresh run history'
)
ON CONFLICT (version) DO NOTHING;

COMMIT;
