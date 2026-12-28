## 2026-12-28 — Add `datadog` to the skill taxonomy under `observability` (HIR-131)

### Options

1. **Add `datadog` under `observability` in `taxonomy/skills.json` (v17):** Meets the 3-job bar (`DECISIONS 2026-10-20`) with `37` distinct jobs (`54` pending `proposed_skill` rows verified on `2026-12-27`, `repair.yml` run `52172727612`). `fsdp` already landed in v11 (`HIR-219`).
2. **Leave `datadog` in the proposed-skills queue:** Keeps a 37-job observability tool off the chart.

### Choice

Option 1 — add `datadog` (`display: "Datadog"`, `parents: ["observability"]`) in `taxonomy/skills.json` (`version` 16 → 17) and record it in `tests/fixtures/skill_ids.json`.

### Why

- Live DB audit (`2026-12-27`, `repair.yml` run `52172727612`) confirmed `37` distinct jobs (`54` rows) proposing `datadog`, well above the 3-job threshold.
- Placement under `observability` was already settled in `HIR-72` triage.
- `fsdp` is already present in `taxonomy/skills.json` under `distributed-training` (landed in v11, `HIR-219`).
- `evals/goldens/golden_072.json` (`dev`) and `evals/goldens/golden_037.json` (`heldout`) mention Datadog; neither golden is modified in this PR to keep `SCORE_PATHS` and `tests/test_eval_noise.py` baselines intact (adding `datadog` to `golden_072` is tracked as a follow-up).

### Blast radius & cost

- **Files changed:** `taxonomy/skills.json`, `tests/fixtures/skill_ids.json`, `tests/test_taxonomy.py`, and this decision record.
- **Dev eval:** Automated via `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched weekly/end-of-wave under Rule 3 (`€3.41` for `4,033` open jobs measured on `2026-12-27`, `repair.yml` run `52169118209`).

### How to revert

Run `git revert <merge-sha>` on `main`.
