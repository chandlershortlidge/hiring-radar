---
id: HIR-236
introduced_in: "#131"
found_in: HIR-236
found_by: not recorded
missed_by_runs: []
area: observability
category: background-work-not-flushed
severity: medium
files: [app/langsmith_live.py, app/pipeline.py]
detectable_from_diff: yes
---
# HIR-236: Live traces never arrive because the poll exits first

## What happened
Traces from the live poll never showed up in LangSmith.

## Root cause
The client sends traces from a background thread and the code never flushes it. The poll is a
short-lived process that exits before the queue is sent.

## Signal
Fire-and-forget or background sending (a queue, a thread, a batch client) used in a process that
ends soon, with no flush or wait before exit.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #131.
```diff
+    with _trace("poll", ...):
+        run_poll()
+    # process exits here; queued traces are dropped (no client.flush())
```

## Generalizes to
Telemetry, logging, metrics or any async client in a script, cron job or CLI: look for the flush
or close before exit.

## Does not apply to
Long-running servers that keep the process alive, or clients that send synchronously.

## How it was found
Visible in the diff. The missing flush is a missing line in a short-lived entry point.
