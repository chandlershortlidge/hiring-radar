## 2026-12-26 — Current enrolment is not a required degree; clarify preferred and field-of-study wording (HIR-571)

**What happened.** Open internship/student postings saying "currently studying" (such as
job `2972`, Tracebay AI Engineer Intern) were stored as `degree: "bachelor"`,
`degree_requirement: "required"`, gating out candidates without a completed degree. Preferred
degree markers (including Dutch `"bij voorkeur"`) and German `"oder vergleichbar"` following
a list of study fields (job `3068`, Deloitte) were also misread.

**Decision (Chandler, 2026-12-26: Option (a)).**
1. **Current enrolment is `null`, not a completed required degree.** Updated
   `evals/LABELING.md`, `evals/goldens/golden_002.json` ("Currently studying or recently
   completed a degree…"), and `PRINCIPLES` in `app/extract.py` so `"currently studying"`,
   `"enrolled in"`, `"currently pursuing"`, and `"currently studying or recently completed"`
   yield `degree: null`, `degree_requirement: null`, `degree_or_equivalent: false`,
   `degree_signal: null`.
2. **Preferred markers across languages** (`preferred`, `preferably`, `ideally`, `plus`,
   `bonus`, `advantage`, Dutch `bij voorkeur`, German `von Vorteil`, `wünschenswert`,
   `idealerweise`) mark `degree_requirement` as `nice_to_have`.
3. **Field-of-study phrasing is not experience equivalence.** `"or a related field"`,
   `"or a comparable technical focus"`, and German `"oder vergleichbar"` /
   `"oder vergleichbare Fachrichtung"` following a list of study fields set
   `degree_or_equivalent: false`.

**Why.** `evals/LABELING.md` and `golden_002.json` previously conflicted with `HIR-571`
(`SCORE_PATHS`); aligning the labeling guide, Golden, and prompt keeps the evaluation
faithful to what a candidate must actually hold to apply.

**How to undo.** Revert the `HIR-571` merge commit (restores `evals/LABELING.md`,
`evals/goldens/golden_002.json`, and `app/extract.py`).
