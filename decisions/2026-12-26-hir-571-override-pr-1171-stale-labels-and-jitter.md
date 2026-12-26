## 2026-12-26 — Override-merge PR #1171 eval stops and keep Rule 2 floor at 0.930 (HIR-571)

**Decided by:** Chandler Shortlidge (2026-12-26).

**What was decided:**
1. **Override-merge PR #1171 (`HIR-571`)** after updating `tests/test_eval_noise.py` to the new matched dev eval pair (`20261226T133247Z_dev_x2-bc9e8e96f2` and `20261226T141902Z_dev_x2-bc9e8e96f2`), so it lands ahead of Sunday's 03:00 Berlin Rule 3 batched live re-read.
2. **Open a follow-up ticket** to adjudicate `golden_062.json` (`dev`), `golden_092.json` (`dev`), and `golden_033.json` (`heldout`) against the Option (a) current-enrolment rule.
3. **Keep Rule 2's `F1_FLOOR = 0.930`** unchanged.

**Why:**
- Skill and overall metrics improved on PR #1171 (`f1`: `0.932 → 0.933 / 0.937`, `precision`: `+0.010 / +0.012`, `group_f1`: `+0.015 / +0.019`, `seniority_accuracy`: `+0.005 / +0.009`, `german_accuracy`: `±0.000 / +0.005`).
- The confirmed `degree_accuracy` stop (`1.000 → 0.967 / 0.977`) came from stale `attrs_reviewed: false` labels on `golden_062` and `golden_092` (plus a 1/3 flake on `golden_086` in R1 only). Target `golden_002` fixed `0/3 → 3/3`, `golden_054` preserved `3/3`, and `golden_082` improved `1/3 → 3/3` in both runs (`degree.level` is `221/222 = 99.5%` under Option (a) vs baseline `219/222 = 98.6%`).
- The confirmed `production_accuracy` stop (`0.883 → 0.850 / 0.833`) is within normal 20-golden Haiku jitter (`0.817–0.900` in Dec 2026 runs; all three runs tied `16/18` on `production_reviewed=True` goldens).
- Across the last 11 dev runs, median `f1` is `0.932` (mean `0.933`), and `eval-run.yml` compares against main's newest run (`0.932`) rather than the `0.940` high-roll (`#1147`), so `F1_FLOOR = 0.930` remains well-calibrated.
