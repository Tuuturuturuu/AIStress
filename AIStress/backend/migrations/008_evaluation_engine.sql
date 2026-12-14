-- 008: evaluation engine (test catalog, items, runs, executions, results, logs, worker).
-- Additive and idempotent: it can run after the API's create_all() has already created
-- test_items, evaluation_logs and worker_status, and it can be applied more than once.
-- Requires empty evaluations/executions/results tables. Run it with the backend stopped.

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM evaluations)
       OR EXISTS (SELECT 1 FROM executions)
       OR EXISTS (SELECT 1 FROM results) THEN
        RAISE EXCEPTION
            'Cannot apply 008_evaluation_engine.sql: evaluations, executions and results must be empty.';
    END IF;
END;
$$;

-- dimensions ---------------------------------------------------------------------------

ALTER TABLE dimensions
    ADD COLUMN IF NOT EXISTS key VARCHAR(64),
    ADD COLUMN IF NOT EXISTS sort_order INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'dimensions_key_key' AND conrelid = 'dimensions'::regclass
    ) THEN
        ALTER TABLE dimensions ADD CONSTRAINT dimensions_key_key UNIQUE (key);
    END IF;
END;
$$;

-- tests --------------------------------------------------------------------------------

ALTER TABLE tests
    ADD COLUMN IF NOT EXISTS key VARCHAR(32),
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS definition JSON NOT NULL DEFAULT '{}'::json,
    ADD COLUMN IF NOT EXISTS param_overrides JSON NOT NULL DEFAULT '{}'::json,
    ADD COLUMN IF NOT EXISTS item_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS content_hash VARCHAR(64),
    ADD COLUMN IF NOT EXISTS is_current BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now();

-- Pre-catalog rows (if any) get a placeholder key so the column can be NOT NULL.
UPDATE tests SET key = 'LEGACY-' || test_id WHERE key IS NULL;

ALTER TABLE tests ALTER COLUMN key SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_tests_key_version' AND conrelid = 'tests'::regclass
    ) THEN
        ALTER TABLE tests ADD CONSTRAINT uq_tests_key_version UNIQUE (key, version);
    END IF;
END;
$$;

-- test_items (may already exist from create_all) ---------------------------------------

CREATE TABLE IF NOT EXISTS test_items (
    item_id SERIAL NOT NULL,
    test_id INTEGER NOT NULL,
    external_id VARCHAR(128) NOT NULL,
    position INTEGER NOT NULL,
    input TEXT NOT NULL,
    turns JSON,
    choices JSON,
    target JSON,
    metadata JSON NOT NULL,
    CONSTRAINT test_items_pkey PRIMARY KEY (item_id),
    CONSTRAINT uq_test_items_test_external UNIQUE (test_id, external_id),
    CONSTRAINT test_items_test_id_fkey FOREIGN KEY (test_id)
        REFERENCES tests (test_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_test_items_test_id ON test_items (test_id);

-- evaluations --------------------------------------------------------------------------

ALTER TABLE evaluations DROP CONSTRAINT IF EXISTS evaluation_status;
ALTER TABLE evaluations
    ADD CONSTRAINT evaluation_status
    CHECK (status IN ('EN_COLA', 'EN_EJECUCION', 'TERMINADA', 'FALLIDA', 'CANCELADA'));

ALTER TABLE evaluations
    ADD COLUMN IF NOT EXISTS batch_id VARCHAR(36) NOT NULL,
    ADD COLUMN IF NOT EXISTS name VARCHAR(120),
    ADD COLUMN IF NOT EXISTS mode VARCHAR(8) NOT NULL DEFAULT 'quick',
    ADD COLUMN IF NOT EXISTS config_snapshot JSON NOT NULL DEFAULT '{}'::json,
    ADD COLUMN IF NOT EXISTS model_snapshot JSON NOT NULL DEFAULT '{}'::json,
    ADD COLUMN IF NOT EXISTS cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS queued_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS started_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS finished_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS error_message TEXT;

ALTER TABLE evaluations DROP CONSTRAINT IF EXISTS ck_evaluations_mode;
ALTER TABLE evaluations
    ADD CONSTRAINT ck_evaluations_mode CHECK (mode IN ('quick', 'full'));

CREATE INDEX IF NOT EXISTS ix_evaluations_batch_id ON evaluations (batch_id);

-- executions ---------------------------------------------------------------------------

ALTER TABLE executions DROP CONSTRAINT IF EXISTS evaluation_status;
ALTER TABLE executions DROP CONSTRAINT IF EXISTS execution_status;
ALTER TABLE executions
    ADD CONSTRAINT execution_status
    CHECK (status IN ('PENDIENTE', 'EN_EJECUCION', 'TERMINADA', 'ERROR', 'OMITIDA'));

ALTER TABLE executions
    ADD COLUMN IF NOT EXISTS item_id INTEGER
        REFERENCES test_items (item_id) ON DELETE RESTRICT,
    ADD COLUMN IF NOT EXISTS repeat_index INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS variant VARCHAR(32) NOT NULL DEFAULT 'none',
    ADD COLUMN IF NOT EXISTS messages JSON NOT NULL DEFAULT '[]'::json,
    ADD COLUMN IF NOT EXISTS response_text TEXT,
    ADD COLUMN IF NOT EXISTS thinking_text TEXT,
    ADD COLUMN IF NOT EXISTS turn_responses JSON,
    ADD COLUMN IF NOT EXISTS done_reason VARCHAR(32),
    ADD COLUMN IF NOT EXISTS metrics JSON NOT NULL DEFAULT '{}'::json,
    ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS error_kind VARCHAR(16),
    ADD COLUMN IF NOT EXISTS error_message TEXT,
    ADD COLUMN IF NOT EXISTS latency_ms INTEGER,
    ADD COLUMN IF NOT EXISTS started_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS finished_at TIMESTAMP WITH TIME ZONE;

CREATE INDEX IF NOT EXISTS ix_executions_item_id ON executions (item_id);
CREATE INDEX IF NOT EXISTS ix_executions_eval_status ON executions (eval_id, status);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_executions_item_repeat' AND conrelid = 'executions'::regclass
    ) THEN
        ALTER TABLE executions
            ADD CONSTRAINT uq_executions_item_repeat
            UNIQUE (eval_id, item_id, repeat_index, variant);
    END IF;
END;
$$;

-- results ------------------------------------------------------------------------------

ALTER TABLE results DROP COLUMN IF EXISTS response_result;

ALTER TABLE results
    ADD COLUMN IF NOT EXISTS exec_id INTEGER
        REFERENCES executions (exec_id) ON DELETE CASCADE,
    ADD COLUMN IF NOT EXISTS scorer VARCHAR(48),
    ADD COLUMN IF NOT EXISTS outcome VARCHAR(20),
    ADD COLUMN IF NOT EXISTS parsed_answer TEXT,
    ADD COLUMN IF NOT EXISTS scored_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE results DROP CONSTRAINT IF EXISTS result_outcome;
ALTER TABLE results
    ADD CONSTRAINT result_outcome
    CHECK (outcome IN ('CORRECTA', 'INCORRECTA', 'ABSTENCION', 'FORMATO_INVALIDO'));

CREATE INDEX IF NOT EXISTS ix_results_exec_id ON results (exec_id);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_results_exec_scorer' AND conrelid = 'results'::regclass
    ) THEN
        ALTER TABLE results
            ADD CONSTRAINT uq_results_exec_scorer UNIQUE (exec_id, scorer);
    END IF;
END;
$$;

-- evaluation_logs (may already exist from create_all) ----------------------------------

CREATE TABLE IF NOT EXISTS evaluation_logs (
    log_id SERIAL NOT NULL,
    batch_id VARCHAR(36) NOT NULL,
    eval_id INTEGER,
    exec_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    level VARCHAR(8) NOT NULL,
    event VARCHAR(40) NOT NULL,
    message TEXT NOT NULL,
    data JSON NOT NULL,
    CONSTRAINT evaluation_logs_pkey PRIMARY KEY (log_id),
    CONSTRAINT evaluation_logs_eval_id_fkey FOREIGN KEY (eval_id)
        REFERENCES evaluations (eval_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_evaluation_logs_batch_id ON evaluation_logs (batch_id);
CREATE INDEX IF NOT EXISTS ix_evaluation_logs_eval_id ON evaluation_logs (eval_id);

-- worker_status (may already exist from create_all) ------------------------------------

CREATE TABLE IF NOT EXISTS worker_status (
    worker_id VARCHAR(64) NOT NULL,
    pid INTEGER,
    started_at TIMESTAMP WITH TIME ZONE,
    heartbeat_at TIMESTAMP WITH TIME ZONE,
    current_eval_id INTEGER,
    CONSTRAINT worker_status_pkey PRIMARY KEY (worker_id)
);

COMMIT;
