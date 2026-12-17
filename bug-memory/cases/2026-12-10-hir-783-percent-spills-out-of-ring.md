---
id: HIR-783
introduced_in: "#535"
found_in: HIR-783
found_by: not recorded
missed_by_runs: []
area: web-ui
category: text-overflow-small-screen
severity: low
files: [web/src/styles.css, web/src/JobList.jsx]
detectable_from_diff: unsure
---
# HIR-783: '100%' spills over the match ring on a phone

## What happened
On a phone the percentage inside the new match ring ran over the ring's edge.

## Root cause
The number uses the monospace numeral font at a size that fits the desktop ring but not the
small phone ring.

## Signal
Text sized in a fixed unit inside a fixed-size shape that shrinks on phones.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #535.
```diff
+.ring { width: 44px; height: 44px; }          /* phone */
+.ring-pct { font: 600 16px var(--mono); }    /* '100%' is wider than 44px */
```

## Generalizes to
Any badge, ring, chip or button with fixed dimensions: test the longest value at the smallest
width.

## Does not apply to
Shapes that grow with their text.

## How it was found
Needs the running app. Needs the phone width and the longest value, 100%.
