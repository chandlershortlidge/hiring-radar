-- 042: how each MCP call ended, which connection, client and release made it, and the
-- filters it used; one row per connection; a daily summary that outlives the calls (HIR-750).
--
-- The usage log (033, 035) said whether a call worked and how long it took. It could not
-- tell an answer with nothing in it from one with results, a refused request from a broken
-- tool, or one assistant retrying from many. Decision:
-- decisions/2026-12-10-hir-750-mcp-telemetry-stores-allowlisted-filters.md.
--
-- New on mcp_call (NULL on rows written before this migration):
-- outcome: 'success' (answered with at least one result), 'empty_result' (answered with
--   none), 'validation_error' (refused: bad arguments, unknown skill or job, unknown tool),
--   'runtime_error' (the tool broke, or the call was cancelled).
-- error_code: NULL for success and empty_result; else a fixed code (app/mcp_usage.py's
--   ERROR_CODES), never the error's message, which can repeat what was typed.
-- result_count: how many jobs or skills the answer counted; NULL for an error.
-- session_id: the connection id the rate limit hands out (HIR-444); NULL for a request
--   with no connection (protocol 2026-07-28) or one made without HTTP.
-- client_name, client_version: what the client said about itself, when it said anything.
-- protocol_version: the MCP protocol version of the request, when known.
-- args_json: the call's filters, allowlisted (app/mcp_usage.py's `allowed_args`): values
--   from a fixed list, numbers and dates only; skills, search text and company names are
--   counted, never stored.
-- release: the short git commit of the code that answered.
--
-- mcp_call stays append-only for 30 days: a row younger than that may not be changed or
-- deleted. Older rows are rolled up into mcp_call_daily and deleted by
-- `python -m app prune-telemetry`.
--
-- To undo: a migration that drops the two tables and restores 033's delete trigger (the
-- columns can stay; nothing else reads them).

ALTER TABLE mcp_call ADD COLUMN outcome TEXT
    CHECK (outcome IS NULL OR outcome IN ('success', 'empty_result', 'validation_error', 'runtime_error'));
ALTER TABLE mcp_call ADD COLUMN error_code TEXT;
ALTER TABLE mcp_call ADD COLUMN result_count INTEGER;
ALTER TABLE mcp_call ADD COLUMN session_id TEXT;
ALTER TABLE mcp_call ADD COLUMN client_name TEXT;
ALTER TABLE mcp_call ADD COLUMN client_version TEXT;
ALTER TABLE mcp_call ADD COLUMN protocol_version TEXT;
ALTER TABLE mcp_call ADD COLUMN args_json TEXT;
ALTER TABLE mcp_call ADD COLUMN release TEXT;

CREATE INDEX mcp_call_session ON mcp_call (session_id, called_at);

DROP TRIGGER mcp_call_is_append_only_delete;
CREATE TRIGGER mcp_call_is_append_only_delete BEFORE DELETE ON mcp_call
WHEN OLD.called_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-30 days')
BEGIN
    SELECT RAISE(ABORT, 'mcp_call is append-only: a call younger than 30 days may not be deleted');
END;

-- One row per connection the rate limit handed out. Only counts and what the client said
-- about itself: nothing about the person.
CREATE TABLE mcp_session (
    id               TEXT PRIMARY KEY,
    first_seen       TEXT NOT NULL,
    last_seen        TEXT NOT NULL,
    client_name      TEXT,
    client_version   TEXT,
    protocol_version TEXT,
    calls            INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX mcp_session_last_seen ON mcp_session (last_seen);

-- What the prune keeps of calls it deletes: one row per day, tool, client and release.
-- client: client_name if the client gave one, else the User-Agent guess (033's client).
CREATE TABLE mcp_call_daily (
    day              TEXT NOT NULL,   -- YYYY-MM-DD (UTC)
    tool             TEXT NOT NULL,
    client           TEXT NOT NULL,
    release          TEXT NOT NULL,
    calls            INTEGER NOT NULL,
    success          INTEGER NOT NULL,
    empty_result     INTEGER NOT NULL,
    validation_error INTEGER NOT NULL,
    runtime_error    INTEGER NOT NULL,
    p50_ms           REAL NOT NULL,
    p95_ms           REAL NOT NULL,
    result_count     INTEGER,         -- the median result count, for the robot benchmark
    PRIMARY KEY (day, tool, client, release)
);
