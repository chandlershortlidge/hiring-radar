## 2026-12-26 — Override PR #1159 Rule 2 eval stop due to Haiku variance against 0.940 baseline (HIR-541)

**What happened.** PR #1159 (`hir-541-remove-ambiguous-asr-alias`, removing the bare `"asr"`
alias from `speech-recognition` in `taxonomy/skills.json` and bumping `v14 → v15`) ran its
unattended dev eval twice (`run 51788404202`, €0.78 total) and was held under Rule 2
(`needs-chandler`) because `f1` dropped in both runs vs PR #1147's baseline
(`20261224T203417Z_dev_x2-81cbbd68ad`, `f1 = 0.940`):
- Run 1 (`20261225T125628Z_dev_x2-6a0410c547`): `f1 = 0.927` (`-0.013`, below `0.930` floor)
- Run 2 (`20261225T134217Z_dev_x2-6a0410c547`): `f1 = 0.932` (`-0.007`)

**Diagnosis.** Inspecting `predictions.jsonl` showed `speech-recognition` had **0 FP / 0 FN**
across the baseline, Run 1, and Run 2. No dev Golden uses `"asr"` (`golden_122` matches
`STT`). The F1 dip came from Haiku variance on unrelated Goldens (notably `golden_011`,
jumping from `0` FP to `6` FP in 2 of 3 repeats) measured against PR #1147's unusually high
`0.940` run (recent v14 runs were `0.931–0.935`). `degree_accuracy` improved from `0.981` to
`0.991` / `1.000`.

**Decision (Chandler, 2026-12-26).** Override the Rule 2 stop and merge PR #1159. Keep a
follow-up check after `HIR-571` lands on whether to rebase Rule 2's baseline/floor to a
typical median so clean PRs stop false-tripping against a single lucky high-roll.

**How to undo.** Revert PR #1159 (`2e5c11d4`), restoring `"asr"` and `version: 14`.
