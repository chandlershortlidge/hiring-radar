## 2026-12-25 — Non-AI postings ejected from AI tracks move to a dedicated hidden family `non-ai-other`, out of `software-engineer` (HIR-1298)

Chandler, 25 Dec 2026: "Untangle `NOT_AI_FAMILY` rows: separate the 233 parked non-AI rows
out of `software-engineer` into a dedicated hidden non-AI family (e.g., `non-ai-other`)
before any bulk read, so `/admin` counts and SWE Goldens reflect only real SWE postings."

**Why.** HIR-536, HIR-719, HIR-744, HIR-938 and follow-ups parked non-AI roles (Data
Engineers, AI-trainer gig platforms, Support Engineers, DevOps/SRE, hardware/silicon
roles, TPMs) under `NOT_AI_FAMILY = "software-engineer"` so they left the live AI tracks
without being deleted. That mixed ~234 non-SWE postings across 15 cities into the
incubating `software-engineer` track: `/admin` showed 969 stored postings instead of ~735
genuine SWE roles, stretched the collection window back to 17 Oct instead of 28 Nov, and
counted 7 re-bucketed DevOps/Data/QA Goldens as SWE Goldens.

**Decision.**

- `app/scope.py` defines `NON_AI_FAMILY = "non-ai-other"` and `HIDDEN_FAMILIES = ("non-ai-other",)`
  outside `TRACKS`, and `stored_families()` returns every career track plus `HIDDEN_FAMILIES`.
- `app/ingest.py` sets `NOT_AI_FAMILY = scope.NON_AI_FAMILY` (`"non-ai-other"`).
- Migration `065_non_ai_other_family.sql` adds `'non-ai-other'` to `job.family`'s `CHECK`
  constraint. Existing parked rows are moved on production by running
  `scripts/refamily_jobs.py` through `.github/workflows/repair.yml` (no rows deleted).
- `non-ai-other` is never a public track (`queries.FAMILIES` stays `scope.live_tracks()`),
  never appears as an incubating career track on `/admin`, never counts toward board
  discovery (`app/discover.py`), and is excluded from `app/pipeline.py`'s `_pending_clause`
  so it is never queued, counted as waiting/held, or billed for LLM reading.

**To undo:** point `NOT_AI_FAMILY` back to `"software-engineer"`, re-run
`scripts/refamily_jobs.py`, and narrow `job.family`'s `CHECK` constraint in a new migration.
