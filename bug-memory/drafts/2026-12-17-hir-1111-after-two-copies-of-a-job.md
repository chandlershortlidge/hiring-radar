---
id: HIR-1111
introduced_in: "#740"
found_in: HIR-1111
found_by: another fix
missed_by_runs: []
area: to complete
category: to complete
severity: to complete
files: [app/dedup.py, app/ingest.py, app/posting_check.py, app/queries.py, app/repair.py, scripts/fold_summary_copies_hir832.py]
detectable_from_diff: to complete
---
# HIR-1111: After two copies of a job are folded, the job board's summary link can become the Apply link again the next time a search sees it

Draft written by `scripts/bug_trace.py` from fix #1077. Complete the sections
marked "to complete", drop the Trace and Review runs sections, then move it to
`bug-memory/cases/` and add its line to `INDEX.md`.

## Trace
Introduced in #740: it wrote 9 of the lines the fix (#1077) changed. Also wrote some of them: #260 (7 lines), #1039 (3 lines), #652 (3 lines), #819 (1 lines), #746 (1 lines), #61 (1 lines). The cause is named by most lines; check the others before completing this note. 4 more line(s) came from commits with no pull request number; they are not counted.

## Review runs
No recorded review run of #740 (records start 17 Dec 2026).

## What happened
to complete

## Root cause
to complete

## Signal
to complete

## Minimal diff
to complete

## Generalizes to
to complete

## Does not apply to
to complete

## How it was found
to complete
