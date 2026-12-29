## 2026-12-28 — Taxonomy v21 Batch 1: add 9 Global Top-40 proposed skills and update matching dev goldens (HIR-1338)

### Options

1. **Add all 9 high-demand skills (`version` 20 → 21, `295 → 304` skills) and update all 6 matching `dev` goldens in lockstep in a single council-eligible PR (`<= 10` non-test source files):** Promote the 9 concrete, unambiguous technical skills deferred from `HIR-351`/`HIR-360` and the Global Top-40 proposed-skills backlog (`repair.yml` run `52317174651`, `scripts/audit_cities_de.py`), enforce strict alias guardrails (no bare `lambda`, `ecs`, `copilot`, `microsoft copilot`, or `looker studio`), and update the 6 matching `dev` goldens (`golden_003`, `golden_053`, `golden_075`, `golden_089`, `golden_133`, `golden_149`) strictly under `evals/LABELING.md` without touching any `heldout` golden.
2. **Add the 9 skills without updating the 6 matching `dev` goldens:** Immediately creates 9+ unlabelled false positives across 6 `dev` goldens (all of which Haiku already proposes in dev eval runs) and risks breaching `F1_FLOOR = 0.930`.
3. **Leave the 9 skills deferred:** Keeps high-demand, unambiguous engineering skills (`microsoft-copilot-studio` 47 jobs, `django` 28, `grpc` 25, `aws-lambda` 25, `a2a` 25, `vision-language-action-models` 24, `looker` 22, `amazon-redshift` 8, `amazon-ecs` 7) off the chart.

### Choice

Option 1 — bump `taxonomy/skills.json` from `version` 20 → 21 (`295 → 304` skills), record all 9 IDs in `taxonomy/added.json` and `tests/fixtures/skill_ids.json`, and update the 6 matching `dev` goldens (`9` non-test source files total, strictly `<= 10`).

#### (a) Added skills (9 skills, audit source: `repair.yml` run `52317174651`)

| ID | Display | Aliases | Parents | Audit jobs (open) | Matching `dev` goldens |
| --- | --- | --- | --- | ---: | --- |
| `a2a` | A2A | `["agent-to-agent", "agent2agent", "a2a protocol"]` | `["agents"]` | 25 (18 open) | `golden_003` |
| `amazon-ecs` | Amazon ECS | `["aws ecs", "amazon elastic container service", "elastic container service"]` | `["aws", "containerization"]` | 7 (5 open) | `golden_003` |
| `amazon-redshift` | Amazon Redshift | `["redshift", "aws redshift"]` | `["aws", "data-warehousing"]` | 8 (8 open) | `golden_053` |
| `aws-lambda` | AWS Lambda | `["amazon lambda"]` | `["aws", "serverless"]` | 25 (18 open) | `golden_003` |
| `django` | Django | `[]` | `["python"]` | 28 (15 open) | `golden_075` |
| `grpc` | gRPC | `[]` | `["apis"]` | 25 (21 open) | none (0) |
| `looker` | Looker | `[]` | `["business-intelligence"]` | 22 (11 open) | `golden_053`, `golden_089`, `golden_149` |
| `microsoft-copilot-studio` | Microsoft Copilot Studio | `["copilot studio"]` | `["agents"]` | 47 (28 open)* | `golden_133` |
| `vision-language-action-models` | Vision-Language-Action Models | `["vla", "vlas", "vision-language-action", "vision language action models", "vision language action"]` | `["deep-learning"]` | 24 (15 open) | none (0) |

*\*`microsoft-copilot-studio` combines `microsoft copilot studio` + `copilot studio` (`47` distinct jobs, `28` open in run `52317174651`).*

#### (b) Alias guardrails

- **`aws-lambda`**: omits bare `"lambda"` to avoid false positives on Python/Java/C++ lambdas, lambda calculus, and lambda architecture.
- **`amazon-ecs`**: omits bare `"ecs"` to avoid false positives on Entity Component System (simulation/game dev) and Elastic Common Schema (`elasticsearch` observability).
- **`microsoft-copilot-studio`**: aliases `["copilot studio"]` only — omits bare `"copilot"` (already mapped to `github-copilot`) and `"microsoft copilot"` (collides with Microsoft 365 Copilot across productivity suites).
- **`looker`**: omits `"looker studio"` (a distinct Google dashboarding product formerly called Google Data Studio).
- All aliases are lowercase, trimmed, `>= 3` characters (matching `web/src/cvSkills.js` `MIN_PHRASE = 3`), with zero ID/display/alias collisions across all 304 skills.

#### (c) Dev golden updates (6 `split: "dev"` goldens; 0 `heldout` goldens touched)

A full scan across all 78 `split: "dev"` goldens confirmed that no other `dev` golden mentions any of the 9 skills or their aliases. Every update strictly follows `evals/LABELING.md`:

1. **`evals/goldens/golden_003.json`** (`groups_reviewed: true`):
   - Added `a2a` (`nice_to_have`, `raw_text`: `"agent-to-agent (A2A) communication patterns"`): from `• Bonus: Knowledge of agent-to-agent (A2A) communication patterns and multi-agent system architectures` (Rule 2 inline `"Bonus:"` marker, matching sibling `multi-agent-systems`).
   - Added `amazon-ecs` (`nice_to_have`, `raw_text`: `"AWS (Lambda, S3, ECS, and more)"`): from `• Infrastructure: AWS (Lambda, S3, ECS, and more)` under `Role Requirements` / `Tech stack you will work with:` (Rule 4 stack-only tool, matching `docling`, `litellm`, `llm-orchestration`, and `phoenix` in the same block).
   - Added `aws-lambda` (`nice_to_have`, `raw_text`: `"AWS (Lambda, S3, ECS, and more)"`): same `Tech stack you will work with:` bullet (Rule 4 stack-only tool).
2. **`evals/goldens/golden_053.json`**:
   - Added `amazon-redshift` (`nice_to_have`, `raw_text`: `"preferably Redshift, Snowflake, BigQuery"`): from `- Strong knowledge of SQL (preferably Redshift, Snowflake, BigQuery)` (Rule 2: `"preferably"` softens parenthetical product additions while `sql` stays `required`, matching existing `bigquery` and `snowflake`).
   - Added `looker` (`nice_to_have`, `raw_text`: `"preferably Looker, Omni, Sigma, Hex or equivalent"`): from `- Familiarity with BI tools (preferably Looker, Omni, Sigma, Hex or equivalent)` (Rule 2 `"preferably"` softens addition; also appears under `NICE-TO-HAVES`).
3. **`evals/goldens/golden_075.json`**:
   - Added `django` (`required`, `raw_text`: `"beispielsweise mit Django, FastAPI oder vergleichbaren Frameworks"`) and promoted `fastapi` (`nice_to_have` → `required`, `raw_text`: `"beispielsweise mit Django, FastAPI oder vergleichbaren Frameworks"`): from `- Gute Programmierkenntnisse in Python sowie Erfahrung in der Backend-Entwicklung, beispielsweise mit Django, FastAPI oder vergleichbaren Frameworks` under `Das wünschen wir uns`. Under `evals/LABELING.md` (HIR-507), when only `fastapi` had a taxonomy ID it was downgraded to `nice_to_have`; now that two options (`django` and `fastapi`) have taxonomy IDs, both keep the ask's `required` label (matching `app/extract.py::_settle_groups`).
4. **`evals/goldens/golden_089.json`**:
   - Added `looker` (`nice_to_have`, `raw_text`: `"Looker or a similar business intelligence tool"`): from `- Excellent SQL and Python skills, advanced Microsoft Excel skills, and experience working in Looker or a similar business intelligence tool` under `To thrive in this role, you have`. Under `evals/LABELING.md` (HIR-507), a single named example with `"or a similar ..."` is `nice_to_have` while the broad ask `business-intelligence` stays `required`.
5. **`evals/goldens/golden_133.json`**:
   - Added `microsoft-copilot-studio` (`nice_to_have`, `raw_text`: `"Microsoft Copilot Studio"`): from `- Kenntnisse in AWS Bedrock AgentCore, Microsoft Foundry Agents Service und Microsoft Copilot Studio von Vorteil.` (Rule 2 inline `"von Vorteil"`, matching sibling `aws-bedrock` and `azure-ai-foundry`).
6. **`evals/goldens/golden_149.json`** (`groups_reviewed: true`):
   - Added `looker` (`required`, `alternative_group: 1`, `raw_text`: `"business intelligence tools (Looker, Tableau, Hex, or similar)"`), promoted `tableau` (`nice_to_have` → `required`, `alternative_group: 1`, same `raw_text`), and renumbered `lightgbm`/`xgboost` (`alternative_group: 1 → 2` so groups remain numbered in document order): from `- Deep, hands-on understanding of SQL in cloud data warehouses (like Snowflake SQL), including working with product usage and event data, and in business intelligence tools (Looker, Tableau, Hex, or similar)` under `What you'll bring`. Under `evals/LABELING.md` (HIR-507), with both `looker` and `tableau` now in the taxonomy alongside off-list `Hex`, two or more listed options form an alternative group and keep the ask's `required` label.

### Why

These 9 skills are among the highest-demand, unambiguous concrete technical skills in the Global Top-40 & 8-city audit (`repair.yml` run `52317174651`) that were deferred from v20 solely because they appear in `dev` goldens. Adding them together with the 6 lockstep `dev` golden updates expands taxonomy coverage (`295 → 304` skills) while keeping the PR cleanly within the `<= 10` non-test source file scope cap (`9` non-test files) and aligned with `evals/LABELING.md` (including HIR-507 group/example rules) and `F1_FLOOR = 0.930`.

### Blast radius & cost

- **Non-test source files changed (9):** `taxonomy/skills.json` (v20 → v21), `taxonomy/added.json`, `evals/goldens/golden_003.json`, `evals/goldens/golden_053.json`, `evals/goldens/golden_075.json`, `evals/goldens/golden_089.json`, `evals/goldens/golden_133.json`, `evals/goldens/golden_149.json`, and this decision record.
- **Test files changed (3):** `tests/fixtures/skill_ids.json`, `tests/test_taxonomy.py`, `tests/test_new_goldens.py`.
- **Held-out goldens touched:** 0.
- **Dev eval:** Automated via `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched under Rule 3 (targeted re-read applies only to postings naming the new skills).

### How to revert

Run `git revert <merge-sha>` on `main`.
