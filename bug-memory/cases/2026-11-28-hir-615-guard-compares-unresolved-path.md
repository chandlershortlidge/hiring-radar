---
id: HIR-615
introduced_in: "#310"
found_in: HIR-615
found_by: not recorded
missed_by_runs: []
area: data-rules
category: path-not-resolved
severity: medium
files: [app/invariants.py]
detectable_from_diff: no
---
# HIR-615: The live-database guard never refuses on a Mac

## What happened
A guard meant to refuse running against the live database never refused on a Mac, and its tests
failed there.

## Root cause
It resolves the given path to its real location but compares it with the guarded folder's
unresolved name. On a Mac /var is a link to /private/var, so the two never match.

## Signal
A path comparison where one side went through resolve() and the other did not.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #310.
```diff
+    given = Path(arg).resolve()
+    if given.is_relative_to(GUARDED):     # GUARDED = Path("/var/...") never resolved
```

## Generalizes to
Any path, URL or id comparison: both sides must be normalised the same way (resolve, lowercase,
trailing slash).

## Does not apply to
Comparisons of two values from the same source that are normalised once, before use.

## How it was found
Needs the running app. The quirk is in the operating system's folder layout, not in the code; it shows on a Mac, not on
the Linux checker.
