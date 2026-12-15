## 2026-12-15 — The lead agent carries the senior agent's answer to a repair worker, unchanged (HIR-401)

A repair worker started by a lead agent run cannot start another agent, so it could never
ask the senior agent about a collision in code, and every such repair failed twice and
waited for Monday (pull request 245, 21 Nov: one import line both sides had added to).

**When a repair worker cannot start the senior agent itself, it undoes its merge, pushes
nothing, and replies `ASK SENIOR` with the question `scripts/collision.py --for-senior`
prints.** The lead agent starts the senior agent with that text and nothing added, then a
fresh repair worker with the senior agent's reply, unchanged. The fresh worker redoes the
merge and applies that reply exactly as if it had asked itself. The lead agent still
decides nothing and advises nothing: it is a carrier, as the orchestrator already is for a
reviewer that cannot open its ticket. Once per pull request per run: a second
`ASK SENIOR` is a failed repair.

Chandler approved the change to the agents' own rules on 15 Dec (the ticket's Authorized
section). He also offered a second route: the worker settles a code collision itself when
the full tests and the web build pass. Not taken, because the ticket's "Done when" asks
for the senior agent's decision, and a passing suite does not show that two additions to
the same code are both right.

Undo: revert this pull request; repair workers then stop at a code collision again.
