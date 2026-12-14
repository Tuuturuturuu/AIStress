-- 009: milestone 5 analyses (per-evaluation and per-batch analysis documents and
-- their flattened metrics). New tables only: existing tables are not changed.
-- Additive and idempotent: it can run after the API's create_all() has already created
-- analyses, analysis_metrics and batch_analyses, and it can be applied more than once.
-- It does not need empty tables.

BEGIN;

-- analyses (may already exist from create_all) -----------------------------------------

CREATE TABLE IF NOT EXISTS analyses (
    analysis_id SERIAL NOT NULL,
    eval_id INTEGER NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'PENDIENTE',
    triggered_by VARCHAR(12) NOT NULL DEFAULT 'AUTO',
    suite_version VARCHAR(16) NOT NULL,
    schema_version VARCHAR(8) NOT NULL,
    analyzer_versions JSON NOT NULL DEFAULT '{}',
    input_fingerprint VARCHAR(64) NOT NULL,
    bootstrap_resamples INTEGER NOT NULL DEFAULT 1000,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    is_partial BOOLEAN NOT NULL DEFAULT FALSE,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    document JSON NOT NULL DEFAULT '{}',
    summary JSON NOT NULL DEFAULT '{}',
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    duration_ms INTEGER,
    CONSTRAINT analyses_pkey PRIMARY KEY (analysis_id),
    CONSTRAINT analyses_eval_id_fkey FOREIGN KEY (eval_id)
        REFERENCES evaluations (eval_id) ON DELETE CASCADE
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'analysis_status' AND conrelid = 'analyses'::regclass
    ) THEN
        ALTER TABLE analyses ADD CONSTRAINT analysis_status
            CHECK (status IN ('PENDIENTE', 'EN_CALCULO', 'TERMINADO', 'ERROR'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_analyses_triggered_by' AND conrelid = 'analyses'::regclass
    ) THEN
        ALTER TABLE analyses ADD CONSTRAINT ck_analyses_triggered_by
            CHECK (triggered_by IN ('AUTO','MANUAL','UPGRADE','SYNTHETIC'));
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS ix_analyses_eval_id ON analyses (eval_id);
CREATE INDEX IF NOT EXISTS ix_analyses_batch_id ON analyses (batch_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_analyses_current ON analyses (eval_id) WHERE is_current;

-- analysis_metrics (may already exist from create_all) ---------------------------------

CREATE TABLE IF NOT EXISTS analysis_metrics (
    metric_row_id SERIAL NOT NULL,
    analysis_id INTEGER NOT NULL,
    test_key VARCHAR(32) NOT NULL,           -- test key, 'XCUT' or 'DIM'
    dimension_key VARCHAR(64),
    metric_id VARCHAR(80) NOT NULL,
    breakdown_key VARCHAR(255) NOT NULL DEFAULT '',
    breakdown JSON NOT NULL DEFAULT '{}',
    value DOUBLE PRECISION,
    ci_low DOUBLE PRECISION,
    ci_high DOUBLE PRECISION,
    ci_method VARCHAR(20),
    n INTEGER,
    unit VARCHAR(16),
    direction VARCHAR(16),
    status VARCHAR(20) NOT NULL DEFAULT 'ok',
    CONSTRAINT analysis_metrics_pkey PRIMARY KEY (metric_row_id),
    CONSTRAINT analysis_metrics_analysis_id_fkey FOREIGN KEY (analysis_id)
        REFERENCES analyses (analysis_id) ON DELETE CASCADE
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_analysis_metrics_key' AND conrelid = 'analysis_metrics'::regclass
    ) THEN
        ALTER TABLE analysis_metrics ADD CONSTRAINT uq_analysis_metrics_key
            UNIQUE (analysis_id, test_key, metric_id, breakdown_key);
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS ix_analysis_metrics_metric ON analysis_metrics (metric_id);

-- batch_analyses (may already exist from create_all) -----------------------------------

CREATE TABLE IF NOT EXISTS batch_analyses (
    batch_analysis_id SERIAL NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'PENDIENTE',
    suite_version VARCHAR(16) NOT NULL,
    analysis_ids JSON NOT NULL DEFAULT '[]',
    input_fingerprint VARCHAR(64) NOT NULL,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    document JSON NOT NULL DEFAULT '{}',
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    finished_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT batch_analyses_pkey PRIMARY KEY (batch_analysis_id)
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'batch_analysis_status' AND conrelid = 'batch_analyses'::regclass
    ) THEN
        ALTER TABLE batch_analyses ADD CONSTRAINT batch_analysis_status
            CHECK (status IN ('PENDIENTE', 'EN_CALCULO', 'TERMINADO', 'ERROR'));
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS ix_batch_analyses_batch_id ON batch_analyses (batch_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_batch_analyses_current
    ON batch_analyses (batch_id) WHERE is_current;

COMMIT;
