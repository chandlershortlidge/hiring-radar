## 2026-12-28 — Read open-ended years floor at its lowest number and relabel `golden_050` to `junior` (HIR-243)

### Options

1. **Match the model and existing Goldens (read open-ended years floors at N):** Clarify `evals/LABELING.md` that an open-ended count (`"N+ years"`, `"N or more years"`, `"at least N years"`, `"mindestens N Jahre"`) is read at `N` (`0–2` `junior`, `3` or `4` `mid`, `5` and above `senior`) and relabel `evals/goldens/golden_050.json` (`"Must have two or more years work experience building deep learning systems"`) from `"mid"` to `"junior"`.
2. **Keep `golden_050` as `"mid"` and prompt the model to bump open-ended 2+ floors up to `mid`:** Contradicts `app/extract.py` rule 11, `golden_049` (`"1+ year of professional experience"` → `junior`), `golden_093` (`"2+ years of software engineering experience"` → `junior`), and `golden_148` (`"Mindestens zwei Jahre Erfahrung"` → `junior`).

### Choice

Option 1 — authorized by Chandler on `HIR-243` (`approved` label + `## Authorized`, 2026-12-23).

### Why

- `evals/goldens/golden_050.json` (`dev`) rests on the posting quote `"Must have two or more years work experience building deep learning systems"` (`seniority_basis: "inferred"`, `seniority_signal: "two or more years work experience"`).
- `app/extract.py` rule 11 already reads an open-ended count (`"X or more years"`, `"X+ years"`) at `X` (under 3 `junior`, 3 to under 5 `mid`, 5 or more `senior`), matching `golden_049` (`dev`, `"1+ year of professional experience"` → `junior`), `golden_093` (`heldout`, `"2+ years of software engineering experience"` → `junior`), and `golden_148` (`heldout`, `"Mindestens zwei Jahre Erfahrung"` → `junior`).
- Relabeling `golden_050` eliminates the sole golden outlier without modifying `app/extract.py` or any `heldout` golden.
- `evals/LABELING.md` also removes the stale slash-marker caveat on line 248 (already shipped in `HIR-414` / PR #1226) and spells out the `0–2` / `3–4` / `5+` bands for open-ended counts.
- `tests/test_goldens_consistency.py` locks the open-ended 1–2 year floor invariant across all 134 goldens.
- Because `golden_050` is in `dev`, `tests/test_eval_noise.py` is updated to the fresh 2-run dev eval pair on `x2-3ad4711b59` (`20261228T092833Z` & `20261228T101626Z`, `€0.79` total, `f1=0.934/0.933`, `top10_overlap=1.000`, zero confirmed stops).

### Blast radius & cost

- **Files changed:** `evals/LABELING.md`, `evals/goldens/golden_050.json` (`dev` only; no `heldout` goldens touched), `tests/test_goldens_consistency.py`, `tests/test_eval_noise.py`, the fresh 2-run dev eval pair (`evals/results/20261228T092833Z_dev_x2-3ad4711b59/` & `evals/results/20261228T101626Z_dev_x2-3ad4711b59/`) + red-team run, and this decision record.
- **Dev eval:** 2 fresh dev runs via `eval-run.yml` (`52266194648`, measured `€0.79` total, within the `€5/day` cap) to refresh the matched baseline pair for `tests/test_eval_noise.py`.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
