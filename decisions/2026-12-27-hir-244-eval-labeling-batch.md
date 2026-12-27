## 2026-12-27 — Apply four approved labeling-guide rules and dev golden_017 (HIR-244, HIR-247, HIR-354, HIR-375)

Strictly `evals/LABELING.md` and dev-split `evals/goldens/golden_017.json` (zero held-out goldens touched, zero `app/extract.py`, `taxonomy/`, or test edits):

- **HIR-247** (`## What counts as a skill`): added the CV test ("would a developer or engineer put this, or something close to it, on their CV?"). Guide only.
- **HIR-375** (`## requirement`, rule 1): single `"DESIRABLE CANDIDATES"` qualification heading does not make its whole list `nice_to_have`; bullet-level markers decide. Guide only.
- **HIR-244** (`## requirement`, rule 2): distinguish ranking inside one requirement (`required`) from softening an addition (`nice_to_have`); moved `python`, `java` on dev `golden_017.json` to `nice_to_have`.
- **HIR-354** (`## Degree`): German postings record a degree only when a degree word is present (`Studium`, `Hochschulabschluss`, `Bachelor`, `Master`, `Diplom`); `"Bildungsweg"`, `"Ausbildung"`, `"Qualifikation"` alone record `null`. Guide only (held-out `golden_110` remains locked).

*Deferred out of this PR:*
- **HIR-243** (dev `golden_050.json` `mid` → `junior`): changes `seniority_accuracy`, so `tests/test_eval_noise.py` requires a fresh 2-run dev eval baseline.
- **HIR-349** (`"experience or a strong interest"` → `required`): conflicts with enforced assertion `tests/test_new_goldens.py::test_no_golden_quotes_appetite_wording_and_calls_it_required` — held separately so Chandler explicitly signs off on updating that test.
