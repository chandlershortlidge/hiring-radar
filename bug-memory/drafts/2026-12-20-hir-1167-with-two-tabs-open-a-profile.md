---
id: HIR-1167
introduced_in: "#954"
found_in: HIR-1167
found_by: not recorded
missed_by_runs: [pr954-r3-reviewer-pass-074807]
area: to complete
category: to complete
severity: to complete
files: [web/src/App.jsx, web/src/account.js, web/src/accountSync.js]
detectable_from_diff: to complete
---
# HIR-1167: With two tabs open, a profile edit made while the page loads can be lost, and the note blames "another device"

Draft written by `scripts/bug_trace.py` from fix #1042. Complete the sections
marked "to complete", drop the Trace and Review runs sections, then move it to
`bug-memory/cases/` and add its line to `INDEX.md`.

## Trace
Introduced in #954: it wrote 1 of the lines the fix (#1042) changed. Also wrote some of them: #889 (1 lines), #715 (1 lines), #665 (1 lines), #590 (1 lines). The cause is named by most lines; check the others before completing this note.

## Review runs
- pr954-r1-reviewer-sent_back-110445: sent_back, cannot tell whether it flagged it (its record names no file)
- pr954-r2-reviewer-sent_back-110932: sent_back, cannot tell whether it flagged it (its record names no file)
- pr954-r3-reviewer-needs_chandler-111824: needs_chandler, cannot tell whether it flagged it (its record names no file)
- pr954-r3-reviewer-pass-074807: pass, did not flag it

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
