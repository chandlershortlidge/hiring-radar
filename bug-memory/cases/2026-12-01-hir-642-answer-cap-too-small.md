---
id: HIR-642
introduced_in: "#336"
found_in: HIR-642
found_by: not recorded
missed_by_runs: []
area: extraction
category: output-cap-too-small
severity: high
files: [app/job_facts.py]
detectable_from_diff: unsure
---
# HIR-642: The new job summary hits its answer cap on long postings

## What happened
Most open jobs never got a summary, fact boxes or work mode.

## Root cause
The reading caps the model's answer at 1,024 tokens. Long postings, often German, hit the cap
(stop_reason max_tokens) and fail.

## Signal
A fixed max_tokens (or length limit) on a call whose output grows with the input, with no
handling of a cut-off answer.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #336.
```diff
+    resp = client.messages.create(model=MODEL, max_tokens=1024, ...)
+    facts = json.loads(resp.content[0].text)    # cut-off JSON on a long posting
```

## Generalizes to
Any model call, query limit or buffer sized by guess: check it against the longest real input,
and check what happens when the limit is hit.

## Does not apply to
Calls whose output size is fixed by design.

## How it was found
Needs the data. Needs the length distribution of real postings, which the diff does not show.
