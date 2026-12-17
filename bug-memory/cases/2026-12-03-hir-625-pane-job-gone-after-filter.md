---
id: HIR-625
introduced_in: "#385"
found_in: HIR-625
found_by: not recorded
missed_by_runs: []
area: web-ui
category: stale-selection-after-filter
severity: medium
files: [web/src/JobList.jsx, web/src/App.jsx]
detectable_from_diff: yes
---
# HIR-625: Pane shows a blank state when the open job drops out of the list

## What happened
After a sort or filter change the pane showed 'Pick a job on the left' instead of the first job.

## Root cause
The pane shows the job named in the address (openId) even when that job is no longer in the
list; the pane then finds no job.

## Signal
A selection kept outside the list (address, saved id) with no rule for when the list no longer
contains it.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #385.
```diff
+  const job = jobs.find((j) => j.id === openId);
+  if (!job) return <Empty>Pick a job on the left</Empty>;   // openId not in the new list
```

## Generalizes to
Any selected id that outlives a change to the list it points into: filters, sorts, pagination,
deletes.

## Does not apply to
Selections that are cleared whenever the list changes.

## How it was found
Visible in the diff. The lookup and its empty branch are in the diff.
