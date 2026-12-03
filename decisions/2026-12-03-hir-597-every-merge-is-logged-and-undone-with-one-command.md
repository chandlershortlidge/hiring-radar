## 2026-12-03 — Every merge is tagged and logged; an undo merges without a reviewer only as a clean revert (HIR-597)

**Decided:** after every deploy, each merge commit the release covered gets an annotated
git tag `merge/pr-N` and one comment on the Linear ticket "Merge log", both carrying the
same eight facts (when, what, ticket, PR, rules touched, migration touched, site up or
rolled back, the backup taken just before, the undo command). The tag is the source of
truth; a Linear failure fails the run loudly after the tag is pushed. A GitHub job "Undo a
merge" reverts one merge on a branch and opens a PR labelled `undo`; the merger merges it
with no reviewer once the tests are green, **only** when the bot opened it, it is one
commit, and its tree is byte-for-byte what a fresh `git revert -m 1` produces — the merger
computes that revert itself. It refuses a merge that changed a migration unless started
with `allow_migrations=true`, naming the backup to restore first.

**Why:** step 2 of HIR-579 (pull requests merge on their own after review; Chandler is
never asked). Merging without a person needs a cheap, trusted way back: a log that says
what went live and one command that takes it out. The reviewer is skipped only where
there is nothing to judge — a clean revert changes nothing a review could catch — and
the proof is computed by the merger, never taken from the PR. Data is the one thing a
revert cannot put back, so a migration refuses by default.

**What it means:** a bad merge is undone in minutes, by Chandler or by an agent on a
ticket naming the PR, and both the merge and its undo are on the record. Every existing
stop stays: an undo touching a rule file or the labelling guide waits for Chandler.
History before this landed is not back-filled.

**How to undo:** delete `.github/workflows/undo-merge.yml`, `scripts/undo_merge.py` and
`scripts/merge_log.py`, remove the "Log the merges" step from `site-watch.yml`, the
`backup` output from `deploy.yml`, and the `undo` branch of `decide()` in
`scripts/merge_reviewed.py`. The tags already pushed can stay.
