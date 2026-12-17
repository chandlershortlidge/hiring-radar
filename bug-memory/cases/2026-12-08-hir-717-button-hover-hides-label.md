---
id: HIR-717
introduced_in: "#483"
found_in: HIR-717
found_by: not recorded
missed_by_runs: []
area: web-ui
category: missing-state-style
severity: low
files: [web/src/styles.css, web/src/ProfileDrawer.jsx]
detectable_from_diff: no
---
# HIR-717: 'Show my jobs' label disappears on hover

## What happened
On hover the button's label vanished.

## Root cause
The new button has its own dark fill and white text but no hover rule of its own, so the general
button hover swaps the fill for the pale page colour and leaves the text white.

## Signal
A new button or link with its own colours, in a stylesheet that also has a general hover rule
for that element.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #483.
```diff
+.show-jobs { background: #1a1a1a; color: #fff; }
+/* no .show-jobs:hover; the general button:hover sets background: var(--paper) */
```

## Generalizes to
Any element with its own colours: check hover, focus, active and disabled against the general
rules for that element type.

## Does not apply to
Elements that use only the shared classes.

## How it was found
Needs the running app. Needs the whole stylesheet in mind, and a mouse over the button.
The missing line is not in the diff; the general hover rule lives elsewhere in the stylesheet.
