## 2026-12-04 — A pull request that removes a test merges after review when the ticket explains why; Chandler is told the same day (HIR-630)

**Decided by:** Chandler, 2026-12-04 05:45, on HIR-630. Asked: "Should a deleted test stop
waiting for you when the ticket explains why, with you only told the same day?" Answer:
"yes."

**What was removed.** Since HIR-332 a pull request that deleted a test, removed a test
function or added a skip/xfail marker got `needs-chandler` from the reviewer and waited
for him to merge it, even when the ticket itself removed the behaviour the test checked.
That made it a third kind of pull request waiting on him, next to the two path stops of
HIR-610 (deleting stored jobs, changing how the score is measured). PR #400 (HIR-626)
waited overnight for that reason alone.

**What replaces it.**

- The "Rules gate" check is unchanged: it stays red until the description carries the
  "Did you authorize these?" block, so every removed test is still named.
- The reviewer writes that block, one bullet per removed test: what it guarded, and the
  line of the ticket that removes that behaviour. If every removed test is explained by
  the ticket, the review carries on and the PR merges like any other. If any is not, the
  PR is sent back to its author ("restore the test, or say in the ticket why the
  behaviour goes"), never labelled `needs-chandler`.
- The merge log reads a `tests` fact from each merged pull request's patches, by the same
  reading the check uses. A merge that removed or switched off a test lands on the
  **Risky merges** ticket the same day, with the test names, like a rule change.

**Why.** The test was there to stop an agent making a red suite green by deleting it. That
risk is covered by the reviewer tying every removed test to a ticket line, by the
send-back when it cannot, and by Chandler seeing the names the same day with one command
to undo the merge. Waiting for him added a night's delay and no extra check.

**How to undo.** Revert this pull request: the reviewer labels such PRs `needs-chandler`
again and the merge log stops reading tests.
