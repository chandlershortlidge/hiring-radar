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
The ring's number is marked up like the chart's counts, so it inherits their monospace font and
8px left margin. That fits the 96px desktop ring but not the 56px phone ring.

## Signal
Text sized in a fixed unit inside a fixed-size shape that shrinks on phones.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #535.
```diff
 .n { margin-left: 8px; font: 500 12px var(--mono); }  /* general rule, for the chart's counts */
+.match-box .ring circle { stroke-width: 8; }
+.match-box .n { font-size: 24px; font-weight: 700; }  /* desktop: 96px ring, room to spare */
+@media (max-width: 720px) {
+  .match-box .ring { width: 56px; height: 56px; }    /* ~44px left inside the stroke */
+  .match-box .n { font-size: 17px; }                 /* still mono, still the 8px margin: */
+}                                                    /* '100%' ~ 4 x 9.9px + 8px = 47px > 44px */
```

## Generalizes to
Any badge, ring, chip or button with fixed dimensions: test the longest value at the smallest
width.

## Does not apply to
Shapes that grow with their text.

## How it was found
Needs the running app. Needs the phone width and the longest value, 100%.
