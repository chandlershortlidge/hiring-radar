## 2026-12-25 — Widen `software-engineer` incubation to all 15 live places with daily JSearch SWE queries (HIR-1299)

Chandler, 25 Dec 2026: "Widen SWE incubation to all 15 live places: remove the 2-city cap
on `TRACKS["software-engineer"]` (`places=None`), add the 2 daily JSearch SWE queries for
the remaining 13 places, and keep the track hidden and unread (`READ_LATER`) while history
builds."

**Why.** After four weeks of the Berlin + New York trial (HIR-397, 736 clean postings at
15.8/day and €0 model spend), keeping `places=("Berlin", "New York")` discarded SWE
postings from all 13 other live places on boards we already poll. Widening collection now
builds history across every live place before the SWE track launches.

**Decision.**

- `TRACKS["software-engineer"]` in `app/scope.py` sets `places=None`, while remaining
  `INCUBATING`, `read=READ_LATER`, and `finds_boards=False`.
- `config/feeds.json` adds 2 daily JSearch SWE queries for each of the 13 remaining live
  places (26 queries total): English (`software engineer in <city>` + `software developer
  in <city>`) for US, UK and NL cities, and bilingual (`software engineer in <city>` +
  `Softwareentwickler in <city>`) for German cities and Remote (EU). That brings daily
  JSearch queries from 31 to 57 (~1,710/month against the 5,000/month cap).
- Cost now: €0 model spend (still `READ_LATER`).

**To undo:** restore `places=("Berlin", "New York")` on `TRACKS["software-engineer"]` in
`app/scope.py` and remove the 26 added JSearch entries in `config/feeds.json`.
