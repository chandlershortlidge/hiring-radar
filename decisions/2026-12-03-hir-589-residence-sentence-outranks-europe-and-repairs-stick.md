## 2026-12-03 — A "must be based in the UK" sentence outranks a Europe location; a place a repair removed stays removed (HIR-589)

**What happened.** The 2 Dec cleanup took Remote (EU) off bjakcareer's UK-only jobs
(1323–1329). On 3 Dec they had it back. Every sighting of a job adds the places it names
and never takes one away, and one of their postings still read as EU-remote: an Ashby
remote posting whose office list says Europe is stored as "Remote (Europe)", and its text,
"This role is remote, but candidates must be based in United Kingdom", was read only for a
remote location that names no region.

**Decision 1 (the ticket's step 2, as Chandler wrote it).** A residence sentence that ties
the hire to a country outside the EU ("must be based in the UK", "remote within Canada",
"US-only") now outranks the location, whatever region the location names, when that
sentence itself names no EU-wide region or Germany. "Candidates must be based in the UK or
the EU" keeps the tag. The list of residence sentences is the one the rule already used
for remote postings with no region (DECISIONS 2026-10-26, HIR-109); nothing was added to it.

**Decision 2.** A place a repair takes off a job is recorded as a correction (a row in
`job_place_removed`). Collection never adds that place to that job again, whichever
posting names it. `scripts/untag_non_eu_remote.py` records one for every job it changes,
and `--ids` lets a person name jobs to take out of Remote (EU) whatever the rule says (the
ticket's 3071 onsite in Lisbon, 3047, 3076, 1333).

**Not changed:** a city still wins over remote; no other part of the location rule moved.

**To undo:** take `_NON_EU_ONLY` back out of `geo.text_ties_to_non_eu`; delete the rows of
`job_place_removed` (or the check in `ingest._add_places`) to let sightings add places back.
