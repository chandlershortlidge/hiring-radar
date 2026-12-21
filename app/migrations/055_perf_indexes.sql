-- 055: covering and cleanup indexes to eliminate repeated heap lookups and full-table
-- scans across hot read queries, auth cleanup, pipeline extraction, and MCP telemetry.

-- Covers open_clause (_FEED_SEEN / _HAS_FEED) and public_clause (BLOCKED_SITES) without
-- reading job_source table rows.
CREATE INDEX job_source_open ON job_source (job_id, source, last_seen, url);

-- Avoid full-table scans on proposed_skill during pipeline.store_extraction.
CREATE INDEX proposed_skill_job_status ON proposed_skill (job_id, status);
CREATE INDEX proposed_skill_status ON proposed_skill (status);

-- Avoid full-table scans on auth cleanup queries in app/accounts.py.
CREATE INDEX session_expires ON session (expires_at);
CREATE INDEX login_token_expires ON login_token (expires_at);
CREATE INDEX login_address_at ON login_address (at);

-- Avoid full-table scans in mcp_telemetry robot_benchmark and retry_loops.
CREATE INDEX mcp_call_release_tool ON mcp_call (release, tool, called_at);
CREATE INDEX mcp_call_session_tool ON mcp_call (session_id, tool, called_at);
