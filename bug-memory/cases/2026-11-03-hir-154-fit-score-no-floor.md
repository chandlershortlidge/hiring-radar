---
id: HIR-154
introduced_in: "#55"
found_in: HIR-154
found_by: not recorded
missed_by_runs: []
area: ranking
category: ratio-without-floor
severity: medium
files: [web/src/profile.js]
detectable_from_diff: no
---
# HIR-154: Best fit gives a thinly read job 100%

## What happened
Best fit ranks jobs by the share of required skills the visitor has. A job the model read only
two required skills from scored 2 of 2 = 100% and ranked above jobs where many more of the
visitor's skills match.

## Root cause
The score divides covered required skills by the job's own required count, with no floor. A
short skill list usually means a thin reading, not a perfect fit.

## Signal
A ratio used to sort, whose denominator comes from the item being sorted and can be tiny or
zero-ish.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #55.
```diff
+  const total = required.length;          // a thinly read job has total = 2
+  return total ? covered / total : null;  // 2 / 2 = 100%, ranks first
```

## Generalizes to
Any score of the form hits / own-count that is used for ordering: match percentages, pass rates,
coverage, anything where the denominator depends on how well the item was read.

## Does not apply to
A ratio only shown as a label and never used to order or filter. A ratio whose denominator is
the same for every item.

## How it was found
Needs the data. Looks right line by line. It only shows when you imagine a job with two skills; the design flaw
is in the idea, not in a typo.
Looks correct in the diff; it is a design flaw. Needs the reviewer to ask what the score does at
the extremes.
