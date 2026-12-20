## 2026-12-18 — A posting that matches a retired copy joins the job it was folded into (HIR-1068)

The 2026-12-04 decision (HIR-591) retires a copy in place and says it is "never matched by a
new posting". Read literally, that drops the copy's text and title from duplicate checking.
When the copy was the only row a posting could match, the posting found again under a new
id became a new job: Cloover's German posting matches the German copy (same title but for
"(vor Ort)") and not the kept English job, whose title differs. Folding the three copies
would have let the German one come back as a fourth job.

**Decision.** A retired copy is still never matched itself, but a match on its text and
title counts as a match on the job it was folded into. A copy whose kept job was itself
retired is left out. The copy still never names the employer when a new posting's company
spelling is chosen. This applies to every fold, past and future, not only Cloover's.

Decided by the worker on the ticket's own finding ("Fix it together with defect 1"); no
agent could be started to ask. Nothing here is on Chandler's list: no job is deleted, and
the only effect is that a posting already folded once is not stored twice again.

**How to undo.** Revert the HIR-1068 change to the duplicate check; postings already merged
stay merged.
