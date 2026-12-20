## 2026-12-17 — When two copies of a job merge, a person keeps the later of "saved" and "archived" (HIR-865)

A person can save one copy of a job and archive another copy of the same job. When the two
copies are merged into one, both choices used to land on the merged job, so it sat in their
Saved list and was hidden from their job list at once.

**Rule.** The one they did last stays; the other is dropped. If both happened in the same
second, the save stays, so the job is never hidden from someone who also kept it.

**Why.** It is the rule the site already follows for clicks (HIR-740): archiving a job
removes its save, and saving it removes the archive. A merge now ends where those two clicks,
made in that order, would have ended.

**Checked by** the data-rule check `saved-or-archived` (docs/invariants.md, rule 36).

**To undo:** remove the call to `_one_of_saved_or_archived` in `app/repair.py` merge_jobs.
