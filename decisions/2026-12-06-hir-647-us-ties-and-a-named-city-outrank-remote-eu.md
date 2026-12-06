## 2026-12-06 — US ties in a posting keep it out of Remote (EU); a remote posting's own city wins (HIR-647)

**What happened.** Of the 10 jobs first seen under Remote (EU) on 4–5 Dec, 8 were US roles.
Their feeds gave a bare "Remote" (or the "Remote (Germany)" a German search writes), and the
rule that a remote posting naming no region is EU-remote (2026-10-26) let them in: the
posting text was read for UK ties (HIR-534) but not for the US ones these carry.

**Decision 1: US ties.** A posting is not EU-remote when it shows any of:

- "W2 candidates", "W-2 only", "on W2": the US tax status a staffing firm hires on;
- "Remote United States" written with nothing between the words (a JoinStartup header);
- a 401(k) plan, but only, as for pay in pounds, when the title and text name no EU-wide
  region or Germany and the posting is not worldwide remote (HIR-575): a US company hiring
  across Europe may list its US benefits;
- a link on JobLeads' US site (jobleads.com/us/).

**Decision 2: a remote posting's own city.** A remote posting whose location names no tracked
city counts under the tracked city it names elsewhere: its own "Location:" line, the part of
its title after the role ("Gen AI Engineer - Austin, TX"), an office sentence ("based in our
White Plains office or New York office"), or the town in a JobLeads link ("…--chicago--").
This is "Berlin or remote is Berlin" (2026-10-26) and "our office in Berlin" (HIR-534)
applied to more of the posting. It holds whether or not the posting is open to the EU, so a
US-tied job naming Chicago lands in Chicago instead of nowhere.

**Not changed: dollar pay.** The ticket listed "pay in USD with no EU pay". The standing rule
(2026-10-26, the HIR-109 paragraph; restated in HIR-534) keeps a USD band out because EU
companies quote dollars, and says promoting it is a policy change for Chandler; the rule
wins. None of the nine jobs needed it. Job 1842 (Together AI, "US base salary range") is
taken out of Remote (EU) by hand in the cleanup, as the ticket names it.

**Stored jobs.** `scripts/untag_non_eu_remote.py` applies both decisions to stored jobs:
it reads each sighting's link, takes Remote (EU) off and adds the named city.
`scripts/untag_us_remote_hir647.py` runs it with 1842 named by hand, so the repair
workflow (which passes no options) can run the whole cleanup after the merge.

**To undo:** in `app/geo.py`, drop the W2 / "Remote United States" branches from
`_NON_EU_EVIDENCE`, `_US_BENEFIT` from `text_ties_to_non_eu`, and the `named_cities` /
`link_us` lines from `places_of`. For a stored job the cleanup changed: delete its
`job_place_removed` row, add its `Remote (EU)` row back to `job_place`, and remove the added
city if it had none before.
