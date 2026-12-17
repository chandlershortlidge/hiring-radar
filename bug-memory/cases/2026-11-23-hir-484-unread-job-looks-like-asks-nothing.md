---
id: HIR-484
introduced_in: "#275"
found_in: HIR-484
found_by: not recorded
missed_by_runs: []
area: mcp-tools
category: empty-state-looks-valid
severity: high
files: [app/mcp_server.py, app/fit.py]
detectable_from_diff: no
---
# HIR-484: Jobs the model has not read yet look like jobs that ask for nothing

## What happened
match_profile and get_job returned unread postings like read ones with no requirements: score
null or 0 of 0, no gates, German null. A filter on gates let German-required jobs through while
the day's reading was still running.

## Root cause
Unread postings have no skills or gates stored, and the new tool treated 'nothing stored' as
'nothing asked'.

## Signal
A new reader of stored fields that returns empty values for rows not yet filled in, with no
marker for 'not read yet'.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #275.
```diff
+    gates = [g for g in GATES if job.get(g) == "required"]   # unread job: gates == []
+    return {"score": score, "gated_by": gates, "german": job.get("german")}
```

## Generalizes to
Any API, filter or export over data filled in later by a job: an empty value must be told apart
from a value not yet computed.

## Does not apply to
Fields that are always filled at insert time.

## How it was found
Needs the data. Needs the code that fills the rows and its timing, outside the diff.
