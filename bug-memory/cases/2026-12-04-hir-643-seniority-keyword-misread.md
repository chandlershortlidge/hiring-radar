---
id: HIR-643
introduced_in: "#404"
found_in: HIR-643
found_by: not recorded
missed_by_runs: []
area: extraction
category: keyword-misclassification
severity: high
files: [app/seniority.py, scripts/reseniority_jobs.py]
detectable_from_diff: unsure
---
# HIR-643: Title rule reads 'Mid-Market' as mid level and 'Associate Manager' as junior

## What happened
The stored-job clean-up would have turned correct seniorities wrong, for example an OpenAI
manager role from senior to mid.

## Root cause
The title-level rule matches words: 'Mid-Market' (a sales segment) reads as mid, 'Associate
Manager' (a manager title) reads as junior.

## Signal
A word-match rule that rewrites stored data, with no check against real titles that contain the
same words in another sense.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #404.
```diff
+    if re.search(r"\bmid\b", title, re.I): return "mid"          # 'Mid-Market'
+    if re.search(r"\bassociate\b", title, re.I): return "junior"  # 'Associate Manager'
```

## Generalizes to
Any keyword or regex rule over free text that changes stored values: run it on the whole stored
set and read the changes.

## Does not apply to
Rules whose output is only shown and can be reversed by reading again.

## How it was found
Needs the data. Needs real titles run through the rule.
