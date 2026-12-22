---
id: HIR-1232
introduced_in: "#945"
found_in: HIR-1232
found_by: not recorded
missed_by_runs: [pr945-r3-reviewer-pass-063135]
area: to complete
category: to complete
severity: to complete
files: [app/employer.py]
detectable_from_diff: to complete
---
# HIR-1232: About a dozen open jobs still show a staffing firm or a half name as the company, because their short summaries don't prove it (Robotics Technologies, Ethereum Technologies, "United")

Draft written by `scripts/bug_trace.py` from fix #1071. Complete the sections
marked "to complete", drop the Trace and Review runs sections, then move it to
`bug-memory/cases/` and add its line to `INDEX.md`.

## Trace
Introduced in #945: it wrote 1 of the lines the fix (#1071) changed.

## Review runs
- pr945-r1-reviewer-sent_back-100334: sent_back, flagged it
- pr945-r2-reviewer-sent_back-113317: sent_back, flagged it
- pr945-r3-reviewer-needs_chandler-121524: needs_chandler, cannot tell whether it flagged it (its record names no file)
- pr945-r3-reviewer-pass-063135: pass, did not flag it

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
