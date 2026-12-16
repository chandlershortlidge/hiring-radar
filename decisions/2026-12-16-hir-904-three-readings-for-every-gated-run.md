## 2026-12-16 — every gated eval run uses three readings, not one (HIR-904)

**Pending Chandler's approval on HIR-904** (it changes how the score is measured).

Replaces the "one repeat for a routine change" part of DECISIONS 2026-11-04.

Why: since HIR-135 (decisions 2026-12-15) the top-ten check stops a merge only when a skill
falls by 2 or more readings. A one-reading run can never fall by 2, so the check cannot
trip; and when that run is committed it becomes the baseline, so the next change is
compared on one reading too and the check stays off.

What changes: the guide and the command the eval gate prints recommend the default
`run_eval.py` (3 repeats). `--repeats 1` stays available for a quick look and is not
committed as a PR's run. The two-reading rule itself is unchanged.

The table's closing line now says what the top-ten check found — none lost, some slipped
by one reading, or not checked (too few readings, or no per-reading top tens) — instead of
always "no skill dropped out of the model's top ten".

Undo: revert the PR.
