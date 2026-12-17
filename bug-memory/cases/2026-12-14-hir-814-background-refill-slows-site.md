---
id: HIR-814
introduced_in: "#600"
found_in: HIR-814
found_by: not recorded
missed_by_runs: []
area: performance
category: background-load-contention
severity: high
files: [app/refill.py, app/api.py, app/response_cache.py]
detectable_from_diff: unsure
---
# HIR-814: Pre-computing landing pages slowed the live site

## What happened
After each job update a background refill computed stored answers. Live it made the site slower
even when idle (one request from about 0.25 s to about 1 s, spikes to 31 s) and the load test
broke at 10 visitors instead of 40. It was reverted the same day.

## Root cause
The refill competes with visitors for the small shared-CPU server.

## Signal
New background or scheduled work that runs on the same small server as live traffic, with no
limit on its share or no load test.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #600.
```diff
+    for city in all_cities():            # runs after every job update
+        cache.put(city, compute_answer(city))   # same CPU as live requests
```

## Generalizes to
Pre-computation, warm-up, backfill or indexing jobs on a shared box: check the cost against the
server's size.

## Does not apply to
Work that runs on its own machine or in a quiet window and is throttled.

## How it was found
Needs the running app. Needs a load test on production-sized hardware.
