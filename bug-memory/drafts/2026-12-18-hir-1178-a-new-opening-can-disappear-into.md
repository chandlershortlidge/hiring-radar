---
id: HIR-1178
introduced_in: "#837"
found_in: HIR-1178
found_by: not recorded
missed_by_runs: [pr837-r1-reviewer-pass-051937]
area: to complete
category: to complete
severity: to complete
files: [app/dedup.py, app/ingest.py, app/repair.py, scripts/merge_duplicates.py]
detectable_from_diff: to complete
---
# HIR-1178: A new opening can disappear into another job because an old copy once had the same title

Draft written by `scripts/bug_trace.py` from fix #976. Complete the sections
marked "to complete", drop the Trace and Review runs sections, then move it to
`bug-memory/cases/` and add its line to `INDEX.md`.

## Trace
Introduced in #837: it wrote 5 of the lines the fix (#976) changed. Also wrote some of them: #396 (4 lines), #652 (1 lines), #263 (1 lines). The cause is named by most lines; check the others before completing this note.

## Review runs
- pr837-r1-reviewer-pass-051937: pass, did not flag it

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
