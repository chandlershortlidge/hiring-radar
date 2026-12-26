## 2026-12-26 — Drop snippet-only aggregators jobleads.com, us.trabajo.org, and talents.vaia.com (HIR-667, HIR-502)

**What happened.** After `HIR-920` and `HIR-832` landed, the live whole-DB count
(`repair.yml` run `51789860776`, 2,704 open read jobs) still showed:
- Thin jobs (`0–2` required skills): **566 / 2,704 (20.9%)**, with **297 / 566 (52.5%)**
  under 1,500 chars and **169 / 566 (29.9%)** flagged `is_summary()` — far above the `<10%`
  target. Almost all came from `jobleads.com` (**245**), `us.trabajo.org` (**27**), and
  `talents.vaia.com` (**12**).
- JobLeads zero-skill share: **13.5%** all open (`67/495`), **11.3%** 14d (`17/150`), and
  **17.6%** 7d (`9/51`), vs **2.2%–2.6%** for every other source combined. Chicago 14d
  remained flagged at **10.3%** (`6/58`).

**Decision (Chandler, 2026-12-26: Option (a)).** Drop `jobleads.com`, `us.trabajo.org`, and
`talents.vaia.com` as collected sources.

**Why.** As a skill-based app, truncated/paywalled aggregator snippets pollute skill-demand
percentages, hurt matching, and send users to signup walls instead of real apply pages.
Direct-employer postings remain welcome.

**How it is enforced.**
- `app/ingest.py`: new `DROPPED_SNIPPET_SITES` tuple and host-only
  `dropped_snippet_site(url)` check (subdomains matched; body text not matched; distinct from
  `BLOCKED_SITES` so `invariants.blocked_site` does not fire on historical rows).
- `app/sources/jsearch.py` & `app/sources/registry.py`: pass
  `exclude_job_publishers=JobLeads,Talents.vaia` on daily JSearch polls (`Trabajo.org` is
  not excluded by publisher name because `de.trabajo.org` shares it; `us.trabajo.org` is
  dropped by host in `app/ingest.py`).
- `app/queries.py`: `public_clause()` hides already-stored jobs whose sightings are *only*
  from `DROPPED_SNIPPET_SITES` (zero rows deleted; multi-source jobs with any direct or
  other-board sighting stay visible; hand-pasted jobs stay visible).
- `app/check.py`: reports the dropped snippet-aggregator site when checked manually.

**How to undo.** Revert the `HIR-667` merge commit (restores collection and makes existing
hidden rows visible again immediately since no rows are deleted).
