## 2026-12-17 — Startup Jobs counts as a sampled source, not a complete list (HIR-842)

We read only the first 3 pages of a startup.jobs keyword search that reports about 2,000
results, in an order that changes between calls. So a posting that is still live drops
out of what we read, and not seeing it again proves nothing. The 2026-10-18 entry's
premise ("list every live posting each poll") does not hold at 3 pages, and the
2026-10-19 entry already said a missing startup.jobs id is not a takedown.

Startup Jobs is now a `search` source in the source registry, like Arbeitnow since
HIR-787: a job known only from it stays open 30 days after its last sighting instead of 2.
Company boards (Greenhouse, Lever, Ashby, JOIN) remain the only complete sources.

Undo: put `startup_jobs` back to kind `feed` in app/sources/registry.py.
