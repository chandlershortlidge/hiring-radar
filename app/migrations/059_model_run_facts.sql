-- 059: widen model_run.kind to accept 'facts' for opened-job facts readings (HIR-546).
-- SQLite cannot alter a CHECK constraint, so model_run is rebuilt with the same columns,
-- rows, index and append-only triggers. Nothing references model_run by foreign key.
--
-- To undo, once no 'facts' row is stored (stop the app first):
--   rebuild model_run with CHECK (kind IN ('poll', 'launch', 're-read', 'bulk-read', 'add'))
--   keeping the index and both append-only triggers, and
--   DELETE FROM schema_migrations WHERE version = 59;

CREATE TABLE model_run_new (
    id                 INTEGER PRIMARY KEY,
    kind               TEXT NOT NULL CHECK (kind IN ('poll', 'launch', 're-read', 'bulk-read', 'add', 'facts')),
    model              TEXT NOT NULL,
    batch              INTEGER NOT NULL CHECK (batch IN (0, 1)),
    started_at         TEXT NOT NULL,          -- ISO 8601 UTC
    finished_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    attempted          INTEGER NOT NULL,       -- postings sent to the model
    readings           INTEGER NOT NULL,       -- postings read and stored
    input_tokens       INTEGER NOT NULL,
    output_tokens      INTEGER NOT NULL,
    cache_read_tokens  INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    cost_eur           REAL NOT NULL
);

INSERT INTO model_run_new (
    id, kind, model, batch, started_at, finished_at,
    attempted, readings, input_tokens, output_tokens,
    cache_read_tokens, cache_write_tokens, cost_eur
)
SELECT
    id, kind, model, batch, started_at, finished_at,
    attempted, readings, input_tokens, output_tokens,
    cache_read_tokens, cache_write_tokens, cost_eur
FROM model_run;

DROP TABLE model_run;
ALTER TABLE model_run_new RENAME TO model_run;

CREATE INDEX model_run_started ON model_run (started_at);

CREATE TRIGGER model_run_is_append_only_update BEFORE UPDATE ON model_run
BEGIN
    SELECT RAISE(ABORT, 'model_run is append-only: a recorded run may not be changed');
END;

CREATE TRIGGER model_run_is_append_only_delete BEFORE DELETE ON model_run
BEGIN
    SELECT RAISE(ABORT, 'model_run is append-only: a recorded run may not be deleted');
END;
