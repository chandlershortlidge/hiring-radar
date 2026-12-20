## 2026-12-17 — Each live review is one never-edited file on a `review-runs` branch (HIR-1037)

**Decided:** a review's record is one small JSON file on the `review-runs` branch of this
repository, under `runs/<day>/`. A file is never overwritten. A GitHub workflow writes one
the moment a verdict label (`review-passed`, `sent-back`, `needs-chandler`) is put on a pull
request, from what GitHub shows, and once a day writes a summary to `summary/latest.md`.
The record has a `role` (`reviewer` today; any lowercase word, so a bug hunter fits) and
says where it came from (`source`): rebuilt from GitHub, or written by the reviewer itself.

**Why:** the reviewer runs in sessions we do not own (a scheduled cloud run, a person's
Mac), so a server database cannot be reached from all of them, while GitHub can. A branch of
a public repository is readable without logging in to the server, as the ticket asks, and
the merge log already uses the same ground (tags and the evidence branch). Rebuilding a
record from GitHub gives every run a record from the first day, with no change to the
reviewer.

**What it means:** from the merge on, every verdict has a record with its round, findings
and size. What the reviewer was *given*, its model and its length are not visible to GitHub:
those records say `unknown` until the reviewer writes its own (a follow-up ticket).

**How to undo:** delete `.github/workflows/review-runs.yml` and `scripts/review_runs.py`; the
branch can stay or be deleted. Nothing else reads the records yet.
