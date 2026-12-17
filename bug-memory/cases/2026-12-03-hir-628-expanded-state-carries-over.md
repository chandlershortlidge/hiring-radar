---
id: HIR-628
introduced_in: "#385"
found_in: HIR-628
found_by: not recorded
missed_by_runs: []
area: web-ui
category: state-carried-between-items
severity: low
files: [web/src/JobList.jsx]
detectable_from_diff: unsure
---
# HIR-628: Once expanded, every job opens expanded

## What happened
After 'Read the rest' was opened once, each next job opened expanded; there was also no 'Show
less'.

## Root cause
The job detail keeps the expanded state (and '+N more', open quote) in its own state and is re-
rendered, not remounted, for the next job.

## Signal
Local state in a component that is reused for different items without a key or reset.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #385.
```diff
+  const [expanded, setExpanded] = useState(false);   // survives a change of job
+  return <JobDetail job={job} />;                      // no key={job.id}
```

## Generalizes to
Any detail view, form or panel that is fed a new item: state tied to one item needs a reset or a
key.

## Does not apply to
State that is meant to persist between items, such as a chosen sort.

## How it was found
Needs the running app. Needs two jobs opened in a row.
