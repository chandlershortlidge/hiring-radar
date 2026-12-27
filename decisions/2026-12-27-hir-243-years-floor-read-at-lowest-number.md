## 2026-12-27 — "N or more years" is read at N (HIR-243)

### Options

1. **Match the model (read an open-ended floor at N):** Treat `"2+ years"`, `"2 or more years"`, `"at least 2 years"`, and `"mindestens zwei Jahre"` as `junior` (`3` or `4` → `mid`, `5+` → `senior`). Update `evals/LABELING.md` and dev golden `evals/goldens/golden_050.json`; leave `app/extract.py` and held-out goldens untouched.
2. **Match the earlier 3 Nov ruling (shift band edges up by one):** Edit `app/extract.py` rule 11, relabel both held-out goldens (`golden_093` and `golden_148`) toward the model's outputs, run dev eval, and re-read live stored jobs.
3. **Leave inconsistent:** Keep `golden_050` as `mid` while `golden_093` and `golden_148` stay `junior`, leaving noise in seniority evaluation.

### Choice

Option 1 — read an open-ended count (`"N+ years"`, `"N or more years"`, `"at least N years"`, `"mindestens N Jahre"`) at `N`: `2` is `junior`, `3` or `4` is `mid`, `5` and above is `senior`.

- Authorized by Chandler on **2026-12-23** (**Option 1 — match the model**, `## Authorized` on `HIR-243`).
- Updated `evals/LABELING.md` (Seniority → Basis `inferred`) and `evals/goldens/golden_050.json` (`"seniority": "mid"` → `"junior"`).
- Exact posting quote in `evals/goldens/golden_050.json` (Hudson River Trading, `dev` split):
  > `"Must have two or more years work experience building deep learning systems"`
  (`seniority_signal`: `"two or more years work experience"`).

### Why

It is the single rule under which all four existing sources agree without modifying any held-out golden or re-reading live jobs:
- `app/extract.py` rule 11 already reads open-ended counts at their lowest number.
- `evals/goldens/golden_049.json` (`dev`, `"1+ year of professional experience"`) is `junior`.
- `evals/goldens/golden_093.json` (`heldout`, `"2+ years of software engineering experience"`) is `junior`.
- `evals/goldens/golden_148.json` (`heldout`, `"Mindestens zwei Jahre Erfahrung"`) is `junior`.

Closed ranges (`"X–Y years"`) remain governed by the midpoint rule (`HIR-634` / `HIR-537`) and are unchanged.

### Blast radius & cost

- **Files changed:** `evals/LABELING.md`, `evals/goldens/golden_050.json` (`dev` split only), `tests/test_goldens_consistency.py`, and this decision record.
- **Held-out goldens touched:** None.
- **Extractor / taxonomy / live DB impact:** None. No `app/extract.py` or `taxonomy/skills.json` changes, no dev eval run, and no live job re-reads.
- **Cost:** €0.00.
- **Eval note:** `scripts/eval_table.py` may report seniority flips as uncountable against pre-change baselines until the next extractor PR commits a fresh dev eval run; this is expected.

### How to revert

Revert the PR (`git revert <merge-sha>`). Because no database rows or extractor versions change, reverting restores `evals/LABELING.md` and `evals/goldens/golden_050.json` immediately with zero follow-up repair.
