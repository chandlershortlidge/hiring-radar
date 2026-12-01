-- 032: one row per MCP tool call (HIR-448).
--
-- The MCP server (app/mcp_server.py) is the launch hook, and nothing recorded whether anyone
-- used it. This is that record: written by the server after every tool call, read by the
-- admin page (calls, error rate and slowest call per tool per day) and the Monday summary.
--
-- No personal data. A call's arguments are never stored: they can hold a person's profile
-- (match_profile's skill list). Nor is an error's message, which can repeat them ("unknown
-- skill 'x'"); only the kind of error. A tool name this server does not have is stored as
-- '(unknown tool)', since the name is whatever text the caller sent.
--
-- client: the assistant the call came from, read from the request's User-Agent
-- (app/mcp_usage.py's client_of): 'claude', 'chatgpt', 'gemini', 'other', or 'unknown'
-- when the request named none.
-- error: NULL for a call that worked; else 'ToolError' (the tool refused the request, e.g.
-- an unknown skill or a limit out of range) or the class of an unexpected exception (a
-- crash: the tool itself is broken).
--
-- Append-only, like model_run (030): a record of use is never rewritten.
-- To undo: a migration that drops the table; only app/mcp_usage.py reads or writes it.

CREATE TABLE mcp_call (
    id          INTEGER PRIMARY KEY,
    called_at   TEXT NOT NULL,                  -- ISO 8601 UTC, when the call arrived
    tool        TEXT NOT NULL,
    ok          INTEGER NOT NULL CHECK (ok IN (0, 1)),
    error       TEXT,                           -- NULL exactly when ok = 1
    duration_ms REAL NOT NULL,                  -- the whole call, as the server measured it
    db_ms       REAL NOT NULL,                  -- of which spent with the database open
    client      TEXT NOT NULL CHECK (client IN ('claude', 'chatgpt', 'gemini', 'other', 'unknown')),
    CHECK ((ok = 1) = (error IS NULL))
);
CREATE INDEX mcp_call_called_at ON mcp_call (called_at);

CREATE TRIGGER mcp_call_is_append_only_update BEFORE UPDATE ON mcp_call
BEGIN
    SELECT RAISE(ABORT, 'mcp_call is append-only: a recorded call may not be changed');
END;

CREATE TRIGGER mcp_call_is_append_only_delete BEFORE DELETE ON mcp_call
BEGIN
    SELECT RAISE(ABORT, 'mcp_call is append-only: a recorded call may not be deleted');
END;
