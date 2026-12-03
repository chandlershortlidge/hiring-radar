## 2026-12-03 — Every merge is tagged and logged; an undo merges without a reviewer only as a clean revert (HIR-597)

**Decided:** after every deploy, each merge commit the release covered gets an annotated
git tag `merge/pr-N` and one comment on the Linear ticket "Merge log", both carrying the
same eight facts (when, what, ticket, PR, rules touched, migration touched, site up or
rolled back, the backup taken just before, the undo command). The tag is the source of
truth; a Linear failure fails the run loudly after the tag is pushed. A GitHub job "Undo a
merge" reverts one merge on a branch and opens a PR labelled `undo`; the merger merges it
with no reviewer once the tests are green, **only** when it is titled `Undo #N` on the
branch `undo/pr-N`, it is one commit, and its tree is byte-for-byte what a fresh `git revert -m 1` produces — the merger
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

**Amended the same day, after the drill:** the job opens the undo PR with Chandler's own
token (repository secret `UNDO_PR_TOKEN`), not the workflow's built-in one. A PR opened with
the built-in token fires no events, and GitHub counts none of the checks on it toward the
branch rules — the drill's undo sat green and unmergeable four times. So who opened the PR
is no longer a condition for the merger (it is Chandler's account either way); the proof
stays the tree. The token expires 3 Dec 2027; a run without it fails with a message saying
what to add.
