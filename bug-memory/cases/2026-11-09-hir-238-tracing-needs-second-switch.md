---
id: HIR-238
introduced_in: "#131"
found_in: HIR-238
found_by: not recorded
missed_by_runs: []
area: observability
category: config-switch-mismatch
severity: medium
files: [app/langsmith_live.py, deploy/README.md]
detectable_from_diff: unsure
---
# HIR-238: The code and the README treat the API key as the only tracing switch

## What happened
With only the API key set, nothing was traced.

## Root cause
langsmith.trace posts only when LANGSMITH_TRACING=true is set. The code's own check (and the
README) said the key alone turns tracing on.

## Signal
A library's on/off behaviour assumed from the code's own check, not from the library's
documented switches.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #131.
```diff
+def enabled() -> bool:
+    return bool(os.environ.get("LANGSMITH_API_KEY"))   # library also wants LANGSMITH_TRACING=true
```

## Generalizes to
Any new integration with its own environment variables: the code's 'enabled' test must match
every switch the library needs.

## Does not apply to
Libraries with a single documented switch the code already reads.

## How it was found
Needs the running app. Reading the diff alone shows nothing wrong; it takes the library's docs or one real run with
only the key set.
