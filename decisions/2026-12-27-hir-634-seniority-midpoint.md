## 2026-12-27 — Align prompt, LABELING.md, and golden_057 to seniority years-range midpoint (HIR-634)

Implemented Option 1 from `HIR-634` (approved 2026-12-15):

- Updated `app/extract.py` (seniority inferred bands and rule 11) and `evals/LABELING.md` (`## Seniority`) to read years ranges at their midpoint — matching `app/seniority.py` (`HIR-537`): under 3 `junior`, 3 to under 5 `mid`, 5 or more `senior`; `0/1 to 10+` or "depending on seniority level" → `null`; open-ended `N+` / `N or more` read at `N`.
- Updated the `app/seniority.py` docstring note (no behavior change).
- Relabeled the only affected dev golden: `evals/goldens/golden_057.json` (`"3-7 years of experience"`, midpoint `5.0`) from `"mid"` to `"senior"`. Verified `golden_069`, `golden_139`, `golden_149` (`3–5` → midpoint `4.0`) remain `"mid"`, and no `heldout` goldens rest on an inferred years range.

Because this edits `app/extract.py`, `evals/LABELING.md`, and `evals/goldens/golden_057.json` (`SCORE_PATHS`), the PR stays held under `needs-chandler` for post-eval review (and `tests/test_eval_noise.py` baseline update if needed) before merge.
