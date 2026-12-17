## 2026-12-17 — a score run on a pull request is compared with main's newest run (HIR-987)

The score check used to compare a run with "the newest committed dev run" it could see.
On a pull request's branch that includes the pull request's own earlier run, so a second
run was measured against the first one instead of against the extractor in production.
On 17 Dec pull request 641 was stopped for a worse degree reading (3 Goldens worse
against main), was run again, and read "nothing fell" — because the second run was
compared with the first, not with main.

From now on the baseline is the newest dev run committed on `origin/main`, read from
main's tree (not from the branch's working copy). A run on a pull request is never
compared with an earlier run of the same pull request. The table says in words which run
it was compared with and whether that run is main's.

If main cannot be read (no `origin/main` in the checkout), the check falls back to the
newest committed dev run on the branch, and the table says plainly that it may be this
pull request's own earlier run and is not a clearance against main.

`--version-check` (may this PR skip the eval?) is unchanged: it asks whether *any*
committed run already measured this exact extractor, and a branch's own run answers that.

Approved by Chandler on the ticket, 17 Dec 2026 ("Approved."), together with the second
change on the ticket — confirming a stop with one more run before stopping — which is
filed as its own ticket. No stop line moves.

To undo: revert the pull request; the baseline goes back to the newest committed dev run
on the branch.
