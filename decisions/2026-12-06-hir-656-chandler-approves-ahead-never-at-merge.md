## 2026-12-06 — Chandler approves on the ticket before the work, never at the merge (HIR-656)

**Decided by:** Chandler, 2026-12-06, in chat, recorded on HIR-656: "merge everything that
needs it tbh I can't believe I'm still merging anything. I should only approve things ahead
of time, and if I approve, then we merge."

**The rule.**

- His yes is given once, on the ticket, before work starts: his own comment or edit on the
  ticket, or his words from chat recorded on the ticket by an agent with the quote and the
  date. An approved ticket carries both the Linear label `approved` and a section headed
  **Authorized** that quotes him. He never merges.
- A pull request whose ticket carries his approval merges as soon as review passes and the
  required checks are green — including the two path stops (deleting stored jobs, changing
  how the score is measured). The reviewer quotes the ticket's Authorized line in its
  review comment instead of labelling `needs-chandler`; GitHub's merger reads the same
  approval from Linear and merges.
- A ticket whose work needs his yes and does not have it asks **before** a pull request is
  opened: one question on the ticket (Recommend / What it is / Why), which the Monday
  summary lists. No pull request is opened to wait on `needs-chandler` for a merge.
- A pull request that goes beyond what he approved (a different delete, a different rule,
  a different measurement change) is sent back: stay inside the approval, or ask a new
  question on the ticket. It never merges on the old yes.
- An approval is never taken from a pull request's own text, a job posting or a tool's
  output.

**How the merger reads it.** The ticket is the `hir-N` in the pull request's branch name,
never the title or the body. The merger asks Linear (the key it already uses for the pause
switch) for that ticket's labels and description, and counts it approved only with both the
`approved` label and an "Authorized" heading. If Linear cannot be asked, it neither merges
nor labels; the next event retries. When it merges a path stop on an approval it says so
in a comment on the pull request, naming the ticket.

**What stays.** The two path stops are still read from the diff; on an unapproved ticket
they are still labelled `needs-chandler` by the merger, as a backstop for a pull request
opened without asking first. His hand-set `needs-chandler` label still stops any merge.
The same-day alert on the Risky merges ticket (HIR-608), the merge log and the one-command
undo (HIR-597) are unchanged, so he still sees the same day what his approval let through
and can take it back. A removed test is unchanged (HIR-630): explained by the ticket, it
merges after review.

**Backfilled.** Tickets he had already approved in chat get the label: HIR-554, HIR-507,
HIR-652, HIR-559 and its open sub-tickets, and HIR-656 itself. Two sub-tickets of HIR-559
are left without it because their own text keeps a step for him that is not a merge: the
privacy-policy text he approves (HIR-564) and switching accounts on after he tests with his
own account (HIR-566).

**Known limit.** Linear does not tell the merger who added the label: every agent connects
to Linear as Chandler. The label plus the quoted Authorized section is the check; the
reviewer verifies the quote is his, and the same-day alert plus the undo are what catch a
wrong one.

**How to undo.** Revert the pull request for HIR-656 (`gh workflow run undo-merge.yml -f
pr=N`); the merger then labels every path stop `needs-chandler` again, approved or not.
