## 2026-12-10 — The MCP usage log stores each call's outcome, connection, client, release and allowlisted filters; calls are kept 30 days (HIR-750)

Chandler, 10 Dec, in chat (quoted on HIR-750): "Approved on the allowlist approach for
`args_json` (plus normalizing/capping `city` string length so arbitrary text can't sneak
into that field)", and the robot visitor is left out of every number on the admin page.

**What changes in the privacy rule.** Until now, a call's arguments were never stored
(migration 033, decisions/2026-11-25-hir-259-errors-go-to-sentry.md). Now the call's
*filters* are stored, through an allowlist, so the admin page can show which searches come
back empty:

- **Stored, normalized:** every argument whose value comes from a fixed list (city,
  seniority, family, requirement, window, german, degree, production, sort). A value not on
  that list is stored as `(other)`, whatever was sent. A value is cut at 40 characters and
  a list at 10 entries.
- **Stored if they are what they claim to be:** whole numbers (limit, offset, min_salary,
  job_id) and an ISO date (since). Anything else is stored as `(other)`.
- **Counted, never stored:** `skills` (a person's profile, in match_profile) becomes how
  many were sent; `text` becomes how many words; `company_or_title` becomes whether it was
  given.
- **Never stored:** any argument not named above, including one a tool gains later (a
  test fails until the new argument is classified), and any error message (only a fixed
  code: `unknown_skill`, `schema`, `limit_range`, …).

**Also stored per call:** how the call ended (success, empty answer, refused, broke), how
many results it had, the connection id the rate limit already hands out (HIR-444), the
name and version the client gives itself in the MCP handshake, the protocol version, and
the release (the short git commit) that answered. None of it identifies a person: the
connection id is only a counter's name, as before.

**Kept 30 days.** A call younger than 30 days still cannot be changed or deleted. Older
calls are rolled up into one row per day, tool, client and release, then deleted, by a
daily timer. Connections not seen for 30 days are deleted.

**Sentry.** It keeps every error report from the MCP route, but no longer times `/mcp`
requests: the admin page now covers their speed. Errors outside a request (a background
thread, an async task nobody awaited) now reach Sentry too.

Undo: revert the pull request; the next migration drops the two new tables and restores
the old delete rule.
