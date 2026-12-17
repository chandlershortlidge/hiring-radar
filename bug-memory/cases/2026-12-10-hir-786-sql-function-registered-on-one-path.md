---
id: HIR-786
introduced_in: "#460"
found_in: HIR-786
found_by: not recorded
missed_by_runs: []
area: search
category: function-not-registered-on-all-paths
severity: high
files: [app/queries.py]
detectable_from_diff: yes
---
# HIR-786: Whole-word search fails in the filter counts

## What happened
With the search box filled, the filter-menu counts and the per-city split failed with 'no such
function: hr_has_words'.

## Root cause
The whole-word search uses a SQL function registered only by the job-list queries. The count
queries run the same filter without registering it.

## Signal
A new helper registered in one place but called from a shared filter that other queries also
use.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #460.
```diff
+    conn.create_function("hr_has_words", 2, has_words)   # inside list_jobs() only
+    where.append("hr_has_words(company || ' ' || title, ?)")  # shared by count_by_filter()
```

## Generalizes to
Any shared query fragment, filter or decorator: every caller must set up what the fragment
needs.

## Does not apply to
Fragments used by exactly one query.

## How it was found
Visible in the diff. The registration and the shared filter are both in the diff.
