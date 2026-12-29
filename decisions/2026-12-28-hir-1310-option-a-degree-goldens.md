## 2026-12-28 — Adjudicate golden_062, golden_092, and golden_033 under Option (a) degree rule (HIR-1310)

**Decided by:** Chandler Shortlidge (2026-12-26, Option (a) degree rule in `HIR-571` / PR #1171; follow-up `HIR-1310`).

**What was adjudicated.** Following `decisions/2026-12-26-hir-571-currently-studying-is-not-degree-required.md` and `decisions/2026-12-26-hir-571-override-pr-1171-stale-labels-and-jitter.md`, the three remaining Goldens whose degree clause accepts current students or degree candidates were adjudicated against Option (a) in `evals/LABELING.md` (`degree: null`, `degree_requirement: null`, `degree_or_equivalent: false`, `degree_signal: null`, matching `golden_002.json`):

1. **`evals/goldens/golden_062.json` (`dev`)**
   - Verbatim clause: `"Bachelor, Master’s or PhD graduate or candidate in computer science or another quantitative discipline"`
   - Change: `degree: "bachelor" -> null`, `degree_requirement: "required" -> null`, `degree_or_equivalent: false` (unchanged), `degree_signal: <clause> -> null`; `attrs_reviewed: false -> true`; moved `"degree"` from `adjudicated_by_model` to `adjudicated` (no German/language mentions in the posting, so `german: null` is also confirmed).
   - Rationale: explicitly accepts a current Bachelor, Master's, or PhD **candidate** without requiring a completed degree.

2. **`evals/goldens/golden_092.json` (`dev`)**
   - Verbatim clause: `"Expect to complete a bachelor's or master's degree in Computer Science, Engineering, or a related technical field in Spring 2027"` (also `"This full-time, entry-level role is designed for candidates completing a bachelor's or master's degree in Spring 2027"` and `"Eligibility: Completing a bachelor's or master's degree in Spring 2027"`)
   - Change: `degree: "bachelor" -> null`, `degree_requirement: "required" -> null`, `degree_or_equivalent: false` (unchanged), `degree_signal: <clause> -> null`; `attrs_reviewed: false -> true`; added `"degree"` to `adjudicated` (no German/language mentions in the posting, so `german: null` is also confirmed).
   - Rationale: targets current students still completing their degree in a future term (Spring 2027), not holders of a completed degree.

3. **`evals/goldens/golden_033.json` (`heldout`)**
   - Verbatim clause: `"Open to current undergraduate students, graduate students, and recent graduates of a Computer Science, Software Engineering, or related program."`
   - Change: `degree: "bachelor" -> null`, `degree_requirement: "required" -> null`, `degree_or_equivalent: false` (unchanged), `degree_signal: <clause> -> null` (`attrs_reviewed: true` and `"degree"` in `adjudicated` were already set).
   - Rationale: an internship role explicitly open to current undergraduate students without a completed degree, matching `golden_002.json`.
   - **Held-out hygiene:** only `golden_033.json`'s degree clause and degree fields were inspected for this Option (a) adjudication; no other `heldout` fields or expected skills were inspected or tuned against. Because this PR modifies a `heldout` Golden (`SCORE_PATHS`), it requires Chandler's 1-click merge.

**Eval noise baseline note.** Relabeling `golden_062` and `golden_092` (`dev`) changes the current dev answer keys relative to the historical `x2-3ad4711b59` dev eval pair pinned in `tests/test_eval_noise.py`. Per `HIR-1310`, `tests/test_eval_noise.py` is not hacked against stale numbers; a fresh matched dev eval pair must be run on this PR via `eval-run.yml` and pinned in `tests/test_eval_noise.py` before merge.

**How to undo.** Revert the `HIR-1310` merge commit (restores `golden_062.json`, `golden_092.json`, `golden_033.json`, `tests/test_goldens_consistency.py`, and this decision record).
