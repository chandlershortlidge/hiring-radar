## 2026-12-29 — Launch on `e2-small` now; only upgrade if traffic spikes (HIR-803)

- **Decision (Chandler, chat, 29 Dec 2026):** "Launch on e2-small now and only upgrade if traffic spikes."
- **Context:** The 18 Dec live load test on `e2-small` (`HIR-803`) held 20 concurrent visitors cleanly (`0.24 s` median, `0.8 s` p95) and saturated CPU at 40 (`5.0 s` p95, `4%` errors) and 80 (`48%` errors). Rather than paying ~$60/month upfront for a 2-vCPU VM (`e2-standard-2`) before launch demand is proven, launch on `e2-small` and keep `.github/workflows/resize-server.yml` (`deploy/resize-server.sh`) ready if real traffic approaches the ceiling.
- **Effect on related work:** `HIR-814` (background cache pre-warming) remains paused in `Todo` unless/until the server moves off `e2-small`. `HIR-803` is closed with this decision.
- **Undo / revisit:** If live traffic approaches ~20–30 concurrent visitors or p95 rises persistently, run `resize-server.yml` to move to `e2-medium` or `e2-standard-2` and re-run `tools/loadtest.py` after refreshing `tools/loadtest_actions.json`.
