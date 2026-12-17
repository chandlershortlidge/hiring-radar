---
id: HIR-393
introduced_in: "#244"
found_in: HIR-393
found_by: not recorded
missed_by_runs: []
area: web-ui
category: layout-overflow
severity: low
files: [web/src/styles.css, web/src/App.jsx]
detectable_from_diff: unsure
---
# HIR-393: Narrower chart column makes the scale labels run together

## What happened
At desktop widths the last two scale labels under the skills chart ran together and read '60%80%
of jobs'.

## Root cause
Making the chart column narrower left too little room for the labels.

## Signal
A width or column-ratio change on a container that holds text of fixed length (labels, numbers,
buttons).

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #244.
```diff
-.main.split { grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); }
+.main.split { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
```

## Generalizes to
Any resize of a column, card or ring: check the longest label or number that has to fit at the
narrowest supported width.

## Does not apply to
Containers whose text wraps or truncates by design.

## How it was found
Needs the running app. The sizes are in the diff; whether the labels fit has to be seen at real widths.
