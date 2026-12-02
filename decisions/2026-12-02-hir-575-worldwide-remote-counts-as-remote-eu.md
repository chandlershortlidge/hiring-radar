## 2026-12-02 — Worldwide remote counts as Remote (EU) (HIR-575)

**The rule (Chandler, 2 Dec: "sure", to "worldwide remote counts as Remote (EU), because
someone in the EU can take it").** A posting open to remote workers anywhere in the world
keeps Remote (EU).

**Why it came up.** The HIR-534 cleanup ran on the live data on 2 Dec and took Remote (EU)
off 35 jobs. Seven of them (GitLab 1993, 2721; Tether 307, 309, 311, 312; Zone & Co 409)
say they hire worldwide. They lost the tag only because they were collected from
arbeitnow's UK site, whose page ends "Find Jobs in United Kingdom on Arbeitnow". That
footer says what the board is, not where the job can be done. They were put back by hand
the same day.

**How it is applied.** `geo.worldwide_remote` recognises the phrases those postings use
("Remote-Global", "100% Remote Worldwide", "working remotely from every corner of the
world", "hires new team members in countries around the world", "fully remote, global
team"). For such a posting, the board footer and pay in pounds or francs are no longer
non-EU evidence. A residence rule in the text (UK right to work, a UK office to attend, a
US clearance) still is: "worldwide" in a slogan does not outrank "must be based in the UK".
A company that is merely global ("customers worldwide") is not worldwide remote.

**Not changed: a city still wins over remote** (`places_of`, the "remote-or-office"
invariant). Nebius 299–305, whose location lists "Remote - Europe" next to Amsterdam and
London, were also put back by hand, but a new posting of that shape still counts under
its cities only. Changing that undoes the HIR-289 / HIR-495 rule and is a separate call.
