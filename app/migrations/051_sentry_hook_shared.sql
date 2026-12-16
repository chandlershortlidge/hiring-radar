-- 051: what Sentry's webhook has already handled, shared by every server process (HIR-849).
--
-- Why. The live site runs two server processes (deploy/hiring-radar.service, HIR-801) and
-- Sentry's posts land on either. The record of "this Sentry issue already started a run"
-- and "the last run started at" used to live in each process's memory, so one burst of
-- errors could start two paid agent runs, one per process. Kept here, both processes see
-- the same record (app/sentry_hook.py).
--
-- sentry_hook_issue: one row per Sentry issue the webhook has accepted. fired_at is NULL
--   while the issue waits for the next run, and the time (Unix seconds) it was handed to
--   one after that. A row is never handed to a second run.
-- sentry_hook_state: one row, the time the last run was started (NULL: never), for the
--   cooldown of one run per five minutes.
--
-- No job data; the dashboard never reads these tables. To undo (stop the app first):
--   DROP TABLE sentry_hook_issue; DROP TABLE sentry_hook_state;
--   DELETE FROM schema_migrations WHERE version = 51;

CREATE TABLE sentry_hook_issue (
    issue_id TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    project  TEXT NOT NULL,
    link     TEXT NOT NULL,
    seen_at  REAL NOT NULL,
    fired_at REAL
);

CREATE TABLE sentry_hook_state (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    last_fire REAL
);
INSERT INTO sentry_hook_state (id, last_fire) VALUES (1, NULL);
