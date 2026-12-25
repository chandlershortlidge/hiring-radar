## 2026-12-25 — Software Engineer cities must clear a `top-3 employer share <= 20%` launch-readiness gate (HIR-1300)

Chandler, 25 Dec 2026: "Add a `top-3 employer share <= 20%` launch-readiness gate to the
SWE corpus audit (we will hold back NYC or any other skewed city from public SWE launch
until it clears this gate)."

**Why.** Because `software-engineer` incubates with `finds_boards=False`, it inherits the
ATS boards discovered for the AI tracks. In Berlin, JSearch + Arbeitnow + broad boards kept
top-3 employer share at 11.0% (212 employers). In New York, Anthropic (77), OpenAI (29) and
Ramp (27) accounted for 34.3% of clean SWE postings, and the other 13 hubs showed similar
AI-lab concentration on our existing ATS boards. Launching a skewed city would measure
three employers' stacks instead of the city's software engineering market.

**Decision.**

- `app/admin.py` defines `MAX_TOP3_EMPLOYER_SHARE = 0.20`, pure `employer_concentration()`,
  and DB readers `track_employer_skew()` / `incubating_track_skew()`.
- A city clears the gate only when it has stored non-duplicate postings on the track and
  its top 3 employers (grouped case-insensitively after trimming whitespace) represent
  `<= 20%` of postings (`passes = postings > 0 and top3_share <= 0.20`).
- `/admin` displays an "Employer concentration (incubating tracks)" table showing postings,
  distinct employers, top-3 share, top-3 employers, and a PASS/HOLD verdict per city.
- `scripts/swe_readiness_audit.py` prints the same audit from the CLI (and is compatible
  with `.github/workflows/repair.yml` as a read-only check).
- Any skewed city is held back from public SWE launch until mainstream non-AI boards bring
  its top-3 employer share to `<= 20%`.

**To undo:** revert `app/admin.py`, `app/api.py`, and remove `scripts/swe_readiness_audit.py`.
