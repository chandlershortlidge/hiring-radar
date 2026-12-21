---
id: HIR-1166
introduced_in: "#830"
found_in: HIR-1166
found_by: not recorded
missed_by_runs: [pr830-r2-reviewer-pass-113609]
area: to complete
category: to complete
severity: to complete
files: [web/src/Account.jsx, web/src/App.jsx, web/src/ProfileDrawer.jsx, web/src/account.js, web/src/accountSync.js]
detectable_from_diff: to complete
---
# HIR-1166: When the account refuses a profile, the site can still say it is saved, promise it will come back, or delete the only copy without a word

Draft written by `scripts/bug_trace.py` from fix #954. Complete the sections
marked "to complete", drop the Trace and Review runs sections, then move it to
`bug-memory/cases/` and add its line to `INDEX.md`.

## Trace
Introduced in #830: it wrote 6 of the lines the fix (#954) changed. Also wrote some of them: #514 (6 lines), #904 (5 lines), #483 (3 lines), #480 (2 lines), #720 (1 lines), #719 (1 lines), #715 (1 lines). The cause is named by most lines; check the others before completing this note.

## Review runs
- pr830-r1-reviewer-sent_back-073318: sent_back, flagged it
- pr830-r2-reviewer-pass-113609: pass, did not flag it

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
