---
id: HIR-485
introduced_in: "#275"
found_in: HIR-485
found_by: not recorded
missed_by_runs: []
area: mcp-tools
category: two-functions-disagree
severity: medium
files: [app/fit.py, app/mcp_server.py]
detectable_from_diff: yes
---
# HIR-485: Two tools count an 'any one of' skill group differently

## What happened
match_profile said 1 of 1 fit for a job that get_job listed as needing 8 skills.

## Root cause
match_profile counts an 'any one of' group as one requirement; get_job lists every skill in the
group as a separate required skill.

## Signal
Two code paths in one change that each count or list the same thing, built separately.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #275.
```diff
+# fit.py:        requirements = number of groups   (a group counts once)
+# mcp_server.py: required = every skill in every group  (a group counts per skill)
```

## Generalizes to
Any pair of views of one concept (summary vs detail, list vs count, API vs page): they must come
from one function.

## Does not apply to
Two numbers that are meant to measure different things and say so.

## How it was found
Visible in the diff. Both counts are written in the same pull request.
