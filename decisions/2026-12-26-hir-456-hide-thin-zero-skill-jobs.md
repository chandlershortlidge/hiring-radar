## 2026-12-26 — Hide thin, already-read, zero-skill postings from public reads (HIR-456)

**Decision:** Add a non-destructive read-side guard in `app/queries.py:public_clause()` hiding any posting where:
- it is already read and non-legacy (`_READ_NOT_LEGACY`),
- its stored text is shorter than `full_text.THIN_CHARS` (`1500` characters), and
- it has zero `skill_mention` rows.

**Why (from `2026-12-24` live dry run `51628534541` of `scripts/no_skill_jobs_hir456.py`):**
- **Job `1823`** (`'via Energy Jobline ZR'`, *Senior MLOps / LLMOps Engineer (all genders)*, Berlin, `jsearch` `2026-11-24T06:00:30Z`) had only **`816` characters** stored — a generic company-culture intro ending in `"TLNW1_DE"`, truncated before any requirements or tech stack section — so extraction legitimately returned `0` skills (`german: None`, `seniority: senior`).
- Across the `277` zero-skill read jobs found in the `2026-12-24` count (`4,895` stored):
  - **`84` of `120`** in the `400–1,499` band were snippet-only aggregators (`jobleads.com` `74`, `us.trabajo.org` `8`, `talents.vaia.com` `2`), already stopped and hidden by PR #1176 (`HIR-667`/`HIR-502`).
  - **`21` of `120`** in the `400–1,499` band had `(no source)` (historical/legacy rows).
  - **`147`** were full-length (`>= 1,500` chars) — kept visible and tracked by `invariants.read_with_no_skills` so real extractor misses stay visible.
  - **`10`** were `< 400`-char fragments (`6` `screenshot`, `1` `arbeitsagentur.de`, `1` `veteransjobboard.uk`, `1` `jobleads.com`, `1` no source).
  - The remaining **`15`** sourced thin (`400–1,499`) postings (including job `1823`, `learn4good.com` `2`, `salutemyjob.com` `2`, and 11 singletons) are scattered truncated snippets with no fit score (`84 + 21 + 15 = 120`).
- Hiding thin, already-read, zero-skill postings in `public_clause()` (zero row deletions, never run `scripts/no_skill_jobs_hir456.py --apply`) keeps unread jobs (`HIR-484`), legacy jobs, full-length jobs, and thin jobs with `>= 1` skill visible, while leaving thin rows visible to `app/full_text.py:thin_jobs()` so any later full-text enrichment restores them automatically.
