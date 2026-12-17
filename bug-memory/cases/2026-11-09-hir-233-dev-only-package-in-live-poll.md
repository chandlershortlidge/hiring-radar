---
id: HIR-233
introduced_in: "#131"
found_in: HIR-233
found_by: not recorded
missed_by_runs: []
area: observability
category: missing-dependency-in-prod
severity: high
files: [app/langsmith_live.py, app/pipeline.py, deploy/provision.sh]
detectable_from_diff: yes
---
# HIR-233: The live poll imports a package the server does not install

## What happened
Tracing was added to the live job poll. On the server the import fails, and because it sits
outside the code's own 'never fail the poll' safety net, the whole poll crashes instead of
running untraced.

## Root cause
langsmith is only in the dev dependency group. The server installs with --no-dev.

## Signal
A new import in code that runs on the server, of a package that is not in the main dependency
list; and the import placed outside the try that protects the run.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #131.
```diff
+def wrap_client(client):
+    ...
+    from langsmith.wrappers import wrap_anthropic   # not installed with --no-dev
+    wrapped = _safe("wrap client", wrap_anthropic, client)
```

## Generalizes to
Any new third-party import in production code: check the main dependency list, and check the
import is inside the guard that is meant to catch failures.

## Does not apply to
Imports in tests, scripts run only on a developer machine, or packages already in the main
dependency list.

## How it was found
Visible in the diff. The import and the safety net are both in the diff; the dependency group is one file away.
