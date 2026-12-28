## 2026-12-28 — Add four misread HIR-541 jobs as dev answer keys (HIR-1214)

### Options

1. **Add all four remaining `HIR-541` misread jobs as new `dev` goldens (`golden_152`–`golden_155`) labeled under the current `evals/LABELING.md` and taxonomy v18:** Closes the final "Done when" item of `HIR-541` (alongside `golden_006` for job `24`, UNITY AG) using the untruncated live DB texts fetched in `repair.yml` run `52270343298` (`scripts/audit_remaining_hir1326.py`), without modifying `app/extract.py`, `taxonomy/skills.json`, or any `heldout` golden.
2. **Defer adding the goldens until a future `app/extract.py` change:** Leaves nice-to-have flattening (`1063`), `"ideally"` (`393`), `"feature management"` (`2856`), and tomography `"ASR"` (`2814`) uncovered by the dev eval suite.

### Choice

Option 1 — council-eligible `dev`-only golden addition under `HIR-1322` (`evals/goldens/golden_152.json`–`golden_155.json` all declare `"split": "dev"` and are brand-new files; zero `heldout` goldens, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` are touched).

### Why & Key Rulings

All four postings were fetched untruncated from a copy of the live database (`repair.yml` run `52270343298`), hashed via `sha256(description_text)` for `source_sha256` (matching `scripts/new_goldens.py`), formatted with `app.extract.extraction_input(title, description_text)` for `job_description`, and labeled strictly against `evals/LABELING.md` (including `HIR-541`, `HIR-349` Option 2, `HIR-243`, `HIR-507`, `HIR-571`, `HIR-572`) and `taxonomy/skills.json` v18 (273 skills):

- **`golden_152` (job `1063`, via Jobgether — `Middle AI Analytics Engineer`, `source_sha256=ffdc9dc13450b9ed158c71b3999c1eff188967e4201983a89f1cf6909edc66ba`):**
  - **HIR-1214 rule:** `dbt` (`"Previous experience working with dbt"`) and `business-intelligence` (`"Familiarity with Business Intelligence platforms"`) — along with `agents`, `llms` (`"LLM APIs"`), and `tableau` (`"Experience with Metabase or Tableau is an advantage"`) — are `nice_to_have` under the `"Nice to have:"` sub-list at the end of `Requirements`.
  - **Other skills (9 `required`):** `claude-code`, `context-engineering`, `evaluation`, `mcp`, `observability` (`"model drift monitoring"`), `python`, `rag`, `sql`, `testing` (`"regression testing"`). Bare `"Claude"` is not mapped to `anthropic-api`, and `"LLM APIs"` maps to `llms` (not `apis`).
  - **Attributes:** `seniority: "mid"` (`stated`, `"Middle AI Analytics Engineer"`), `german: null`, `degree: null`, `production: null`, `groups_reviewed: true` (no 2+ taxonomy-id alternative groups).
- **`golden_153` (job `393`, Sport Alliance GmbH — `AI-First Analytics Engineer (m/f/d)`, `source_sha256=d91c8451be72cb51eb7b6db923b07b9bf000b35b0f014bc4146dc1bba92ce444`):**
  - **`data-warehousing` (`required`, Adjudication Rule 4):** While the original `HIR-541` audit noted bullet 1 (`"ideally with a strong focus on data warehousing"`), the untruncated posting's bullet 2 right below is an unmarked requirement: `"Strong SQL skills and hands-on experience with dbt and a cloud data warehouse."` Under `evals/LABELING.md` Adjudication Rule 4 ("Any `required` mention wins") and matching `golden_149` (`"SQL in cloud data warehouses"` → `data-warehousing` `required`), `data-warehousing` is labeled `required` quoting bullet 2 (`"hands-on experience with dbt and a cloud data warehouse"`). `"cloud data warehouse"` adds no `cloud` (matching `golden_149`).
  - **`data-modeling` (`required`, `HIR-349` Option 2):** Bullet 3 is a standalone requirement under `**Your profile**` with no inline optional marker (`"ideally"` sits in bullet 1 only): `"A solid understanding of data modelling concepts such as dimensional modelling, slowly changing dimensions and incremental patterns — or the motivation to deepen that expertise quickly."` Under `evals/LABELING.md` Rule 3's `HIR-349` Option 2 exception (merged on `main`), a requirements-section bullet asking for understanding/experience **or** motivation/interest in a skill counts as `required`.
  - **Other skills:** `dbt`, `python`, `sql` (`required`). Bare `"AI-assisted tools"` does not map to `ai-developer-tooling` (`HIR-181`).
  - **Attributes:** `seniority: "mid"` (`stated`, `"strong mid-level engineer"` from the opening paragraph), `german: null` (English C1 only), `degree: null`, `production: null`, `groups_reviewed: true`.
- **`golden_154` (job `2856`, KAYAK — `Machine Learning Engineer Manager`, `source_sha256=0ab7573ce5e9fa6a6de5929d2e3892b2ab6d200e325cf2a7c14d2e0e3fd2470e`):**
  - **HIR-1214 rule:** **No `feature-engineering`** — `"feature management"` in an ML lifecycle platform list is not `feature-engineering`.
  - **Skills:** `machine-learning`, `mlops` (exact v18 alias `"building and operating production ML systems"`), `model-serving`, `observability` (`"monitoring"`), `software-engineering` (`required`); under `BONUS QUALIFICATIONS`, `alternative_group: 1` (`airflow`, `aws`, `github-actions`, `kafka`, `kubernetes`, `python` — all `nice_to_have`, `"such as ..."`) and `alternative_group: 2` (`agents`, `llms` — both `nice_to_have`, `"building LLM or agent workflows"`).
  - **Attributes:** `seniority: "senior"` (`stated`, `"This is a senior, hands-on technical leadership role"`), `german: null`, `degree: null`, `production: "required"` (`stated`, `"hands-on experience building and operating production ML systems"`), `groups_reviewed: true`.
- **`golden_155` (job `2814`, via People Hive — `Reconstruction-AI Engineer`, `source_sha256=bb4f6d71d60d017a8c9eb359f1fa80ee3cff92ca7bbe99a8c8a75ed83cb5c9f2`):**
  - **HIR-1214 rule:** **No `speech-recognition`** — `"ASR"` in `"Experience with POCA, ASR or comparable reconstruction methods"` is a muon scattering-tomography reconstruction method, not Automatic Speech Recognition (`HIR-541`).
  - **Skills (2 `required`):** `software-engineering` (`"Strong software engineering skills"`), `statistics` (exact v18 alias `"statistical modelling"`). Bare `"AI"` adds no `ai-ml`.
  - **Attributes:** `seniority: "senior"` (`stated`, `"Seniority: Senior"`), `german: "nice_to_have"` (`stated`, `"Proficiency in German or Estonian"` under `Nice to Have`), `degree: "phd"` (`required`, `degree_or_equivalent: false`, `"PhD or doctorate in a relevant scientific or technical discipline"`), `production: "required"` (`stated`, `"Strong software engineering skills to translate research into production-ready tools"`, `HIR-572`), `groups_reviewed: true`.

### Blast radius & cost

- **Files changed:** `evals/goldens/golden_152.json`–`golden_155.json` (`dev` split only), `tests/test_new_goldens.py`, and this decision record.
- **Council eligibility (`HIR-1322`):** Only newly added `"split": "dev"` goldens under `SCORE_PATHS` (plus non-stopped tests and this decision record). Cleared for auto-merge once `council-approved`, `**Judge: approved**` on exact head SHA, `review-passed`, and required CI checks pass.
- **Existing eval baselines:** Adding four new `dev` goldens does not modify any existing golden, so `tests/test_eval_noise.py` continues to pass against the committed `x2-3ad4711b59` baseline pair. A dev eval run covering the expanded 78-posting dev split should be run by the coordinator/workflow before merge.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
