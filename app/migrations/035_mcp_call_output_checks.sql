-- 035: what the MCP output checks changed in a tool's answer (HIR-450).
--
-- The MCP server cleans employer-written text before it leaves (app/mcp_output.py): HTML,
-- scripts, text hidden with styles and hidden characters are removed, long text is cut, and
-- fields a tool does not document are dropped. This column records what was changed in one
-- call's answer, so a posting carrying hidden text shows up in the usage log.
--
-- output_checks: NULL when the checks changed nothing; else one line, e.g.
-- "job 1060: 14 hidden characters, 1 script or style block removed; posting cut from
-- 31,200 to 15,000 characters". Job ids, field names and counts only: never the removed
-- text, and no argument of the call beyond the id of the job the line is about.
--
-- To undo: a migration that drops the column; only app/mcp_usage.py reads or writes it.

ALTER TABLE mcp_call ADD COLUMN output_checks TEXT;
