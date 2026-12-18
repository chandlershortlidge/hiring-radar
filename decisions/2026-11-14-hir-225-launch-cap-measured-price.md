## 2026-11-14 — a city launch prices its readings from what readings have cost; the €10 cap stays (HIR-225)

The check that stops a city launch from spending too much priced each new posting from a
hand-made guess that ignores the prompt cache. `python -m app reread-cost` measures the same
reading from the token counts of the last readings we paid for, and the launch's first
collection already checked its own cap against that measured figure (HIR-380). The two
disagreed by about two times.

Decided by the senior agent on 14 Nov under the small side of Chandler's list (a cost
change with his €10 limit kept as it is), recorded on the ticket: of the three options,
the second — the measured price, the same €10 limit per launch. A launch can therefore add
about twice as many postings before it stops.

The guess stays as the fallback when the database holds fewer than 20 readings with token
counts, or is missing. The launch report says which figure priced it.

The ticket's worry that a first reading of a new board's postings costs more than a warm
re-read: the readings averaged are the most recent ones, which are first reads from polls
through the same batch path, so a first read is already what is measured.

What would show this wrong: after the next launch, price the readings those boards added;
if they come out above the launch's estimate, add a margin. To undo: revert the pull
request, and the launch goes back to the guess.
