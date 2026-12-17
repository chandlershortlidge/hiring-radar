---
id: HIR-293
introduced_in: "#167"
found_in: HIR-293
found_by: not recorded
missed_by_runs: []
area: automation
category: waits-on-itself
severity: high
files: [scripts/merge_reviewed.py]
detectable_from_diff: yes
---
# HIR-293: The automatic merger waits for its own run to finish

## What happened
Reviewed, green pull requests were never merged by the automatic merger.

## Root cause
The merger waits until every check on the pull request has finished, but its own workflow run is
one of those checks, so it waits on itself until it times out.

## Signal
A script that waits for 'all checks' or 'all jobs' while running inside one of them.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #167.
```diff
+    while any(c["status"] != "completed" for c in checks):   # includes this very run
+        time.sleep(15)
+        checks = fetch_checks(pr)
```

## Generalizes to
Any wait-for-all loop in CI, deploy or orchestration code: ask whether the waiter is itself in
the set it waits for.

## Does not apply to
Waiters that filter out their own run, or that wait on something the waiter does not belong to.

## How it was found
Visible in the diff. The loop and the fact that the script runs as a workflow check are both known from the diff and
the workflow file.
