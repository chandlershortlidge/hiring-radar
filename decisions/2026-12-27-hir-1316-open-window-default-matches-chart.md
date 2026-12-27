## 2026-12-27 — Default "Currently open" job list and counts match the Skill Demand chart (HIR-1316, revisits HIR-788)

**What happened.** Two consecutive Swarm AI user-testing runs (3 of 3 agents on the second
run, even after HIR-1312 removed the competing count from the Skill Demand heading) flagged
a jarring denominator discrepancy on the Skill Demand page — for example, **341 jobs** in
the header next to **110 currently open jobs** in the Berlin AI Engineer chart.

Checking the live API showed that **230 of the 231-job gap** in Berlin (99.6%) was not
unread, short, sales, or legacy postings — it was `listAsk` from HIR-788 silently rewriting
the default `"Currently open"` window (`window="open"`) to `window="all"` for the Jobs tab,
header count, and city picker, while the Skill Demand chart kept `window="open"`. Under
`window="open"`, listed vs. charted counts agree within 0–1 jobs across every city
(Berlin AI Engineer: 111 vs. 110; San Francisco: 517 vs. 517; London: 395 vs. 395;
Austin: 125 vs. 125). Meanwhile, the `ⓘ` tooltip blamed short/sales/legacy/unread postings,
leading users to assume two-thirds of Hiring Radar's listings were low quality.

**Decision (Chandler, 2026-12-27: Option 2).** Align the Jobs tab, header counts, and city
picker back to `window="open"` when the `"Currently open"` window is active, reversing the
`open → all` rewrite from HIR-788.

**What stays from HIR-788.**
- Archive remains available for both signed-out and signed-in visitors.
- Visitors who want historical postings can still switch `More → Time window` to
  `Last 30 days`, `Last 90 days`, or `All`.
- Direct links to a closed job (`/jobs/:id` and `/<city>/jobs/:id`) still open the job
  in the detail pane (HIR-853), and saved/archived views still show closed jobs marked
  `Closed`.

**How it is enforced.**
- `web/src/format.js`: `listAsk` no longer rewrites `window: "open"` to `"all"`.
- `web/src/App.jsx`: `jobCounts` no longer overwrites `options.window.open` with
  `options.window.all`.
- `app/queries.py`: `option_counts()` `"all"` (the `"show all"` reset baseline) counts
  `window="open"` while keeping its single-pass CTE over `window="all"` so all four window
  menu counts (`open`, `30d`, `90d`, `all`) remain exact in one query.
- `web/src/QueryFilters.jsx`: `JobCount` renders `N jobs · show open` when a widened time
  window makes `counts.total > counts.all` instead of `341 of 111 jobs`.

**How to undo.** Revert the `HIR-1316` merge commit; no database rows are modified or
deleted.
