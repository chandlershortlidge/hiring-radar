## 2026-12-02 — A posting's own text outranks its location for non-EU evidence; a named office city beats remote (HIR-534)

UK-office, UK-board, Swiss and US-clearance jobs were tagged Remote (EU). They had been
stored under a location an adapter filled in: arbeitnow's feed wrote "Remote (Germany)"
for any remote posting with no location, whichever of its country sites the posting was
on, and aggregators file postings under a German town. The description was read only when
the location named no region, so "work from our United Kingdom office at least 3 days per
week" was never looked at.

**Decision.** A remote posting is not EU-remote, whatever its location says, when its own
text holds a sentence that ties it to a country outside the EU and that sentence names no
EU-wide region or Germany:

- arbeitnow's country footer, "Find Jobs in United Kingdom on Arbeitnow" (any non-EU country);
- a UK office to attend some days a week;
- the right to work in the UK, or UK security clearance;
- a US security clearance, an active Secret or TS/SCI clearance, or US citizenship;
- "Remote - USA" written in the text, or "Remote (India preferred)" (any non-EU country).

Pay in pounds or Swiss francs counts too, but only when neither the title nor the text
names an EU-wide region or Germany: a UK company can hire across Europe and quote pounds.

**Not evidence:** pay in dollars. DECISIONS 2026-10-26 (the HIR-109 paragraph) keeps a USD
band out because EU companies quote USD, and says promoting it is a policy change. The
ticket asked for USD as well; the standing rule wins.

**The board's site.** arbeitnow's adapter now writes the site's country for an empty
remote posting ("Remote (United Kingdom)" on arbeitnow.co.uk, "Remote (Switzerland)" on
arbeitnow.ch), as it already did for the feed's "Remote job" placeholder (HIR-111).

**An office city beats remote.** A posting that would be EU-remote and names its own office
in a tracked city ("our office in Berlin Schöneberg") counts under that city. This is the
rule "Berlin or remote is Berlin" applied to the text. A list of offices ("offices in
Berlin and London") and untracked cities leave it alone.

**Kept:** a remote posting that names no region still counts as EU-remote when nothing in
it says otherwise (2026-10-26). The ticket's "tag Remote (EU) only with EU evidence" is read
as the list of signals it names, not as dropping that rule.

**Stored jobs.** `scripts/untag_non_eu_remote.py` takes the tag off stored jobs for the
same reasons, moves an office-city job to its city, and prints the "United Kingdom" and
"GBP" counts under Remote (EU) before and after. Dry run by default. Running it with
`--apply` on the server changes more than 5 stored jobs, which needs a trial on a copy of
the database and last night's backup first (AGENTS.md "What Chandler is asked", item 4).

**To undo:** remove `text_ties_to_non_eu` from `geo.is_remote_eu` and the `office_city`
branch from `geo.places_of`; in the arbeitnow adapter, write "Remote (Germany)" again for an
empty remote posting. For a stored job the script changed, add its `Remote (EU)` row back to
`job_place` and set `job.city` back as its dry run showed.
