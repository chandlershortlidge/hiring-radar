## 2026-12-28 — Add alternative groups to the 10 dev San Francisco goldens (HIR-323)

### Options

1. **Add `alternative_group` annotations and `groups_reviewed: true` to the 10 `dev`-split San Francisco goldens (`golden_079`, `081`, `082`, `084`, `085`, `086`, `087`, `089`, `091`, `092`) without modifying any other fields or any `heldout` golden:** Makes all 10 `dev` SF keys eligible for `group_f1` scoring under `evals/LABELING.md`, keeps the diff 100% council-eligible under `HIR-1322`, and leaves the 5 sealed `heldout` SF goldens untouched for Chandler's held-out pass.
2. **Edit all 15 SF goldens (including the 5 `heldout` keys) in one PR:** Violates the sealed `heldout` policy (`HIR-1322`), disqualifying council auto-merge.
3. **Leave the SF goldens ungrouped:** Keeps `group_f1` blind to the entire San Francisco dev set.

### Choice

Option 1 — `dev`-only `alternative_group` + `groups_reviewed: true` pass across all 10 `dev` SF goldens, leaving skills, `requirement`, `raw_text`, `seniority`, `german`, `degree`, and `production` unchanged per `HIR-323`'s Out of Scope.

### Per-Golden Group Summary (10 `dev` SF goldens, 19 groups total: 18 added + 1 existing)

All 10 `dev` SF goldens now carry `"groups_reviewed": true`, 1-indexed contiguous integer `alternative_group` IDs, `>= 2` members per group, and uniform `requirement` within every group:

1. **`evals/goldens/golden_079.json`** (Figma — `Software Engineer - AI Product`, 1 group):
   - **Group 1 (`nice_to_have`):** `nlp`, `rag` — `"Demonstrated expertise in AI indexing, retrieval systems, personalization, and/or natural language processing"` (`and/or`).
   - Note: `(e.g., GitHub Copilot, ChatGPT, Claude)` has only 1 labeled skill (`github-copilot`), so no group can be formed; `ai-developer-tooling` is the broad parent.
2. **`evals/goldens/golden_081.json`** (DoorDash — `Senior Machine Learning Engineer, Drive`, 3 groups):
   - **Group 1 (`required`):** `airflow`, `apache-spark` — `"distributed data processing technologies such as Spark and Airflow"` (`such as` example pair, matching `golden_149` / `golden_154`).
   - **Group 2 (`required`):** `llms`, `reinforcement-learning` — `"Deep expertise in at least one of the following areas: Deep Learning / Reinforcement Learning / Optimization / Operations Research / Large Language Models (LLMs) or Vision-Language Models (VLMs)"`. `deep-learning` leaves the group because it is asked standalone in bullet 2 (`"modern deep learning frameworks"`).
   - **Group 3 (`nice_to_have`):** `claude-code`, `codex`, `cursor` — `"Proficiency using AI-assisted development tools (e.g. Claude Code, Codex, Cursor)"`; broad parent `ai-developer-tooling` stays out.
3. **`evals/goldens/golden_082.json`** (Cognition — `Research Engineer, Safety & Alignment`, 2 groups):
   - **Group 1 (`required`):** `evaluation`, `explainable-ai` — `"Safety or alignment research experience: Hands-on work on evaluations, red-teaming, alignment, or interpretability"`.
   - **Group 2 (`required`):** `jax`, `pytorch` — `"Proficiency in Python and PyTorch (or JAX)"` (`python` stays standalone).
4. **`evals/goldens/golden_084.json`** (Scale AI — `Frontier Agents Engineer (Applied AI)`, 6 groups):
   - **Group 1 (`required`):** `ai-ml`, `software-engineering` — `"4+ years of software engineering, machine learning, or applied AI experience."` `machine-learning` leaves because it is asked standalone in bullet 5 (`"Strong understanding of machine learning fundamentals"`).
   - **Group 2 (`nice_to_have`):** `anthropic-api`, `mcp`, `openai-api` and **Group 3 (`required`):** `agents`, `rag`, `vector-databases` — `"Experience with modern AI tooling, including OpenAI, Claude, MCP, agent frameworks, vector databases, or retrieval systems."` Because `HIR-323` leaves the pre-`HIR-507` `requirement` labels untouched (`anthropic-api`/`mcp`/`openai-api` are `nice_to_have` while `agents`/`rag`/`vector-databases` are `required`), splitting into two uniform-requirement groups preserves both genuine alternative sets without mixing `required` and `nice_to_have` in one group. (If a future `HIR-507` pass ever aligns all 6 to `required`, Groups 2 and 3 would merge.)
   - **Group 4 (`nice_to_have`):** `knowledge-graphs`, `vector-search` — `"Experience with RAG, semantic search, knowledge graphs, customer intelligence systems, or structured knowledge representations."` (`rag` is already `required` above).
   - **Group 5 (`nice_to_have`):** `fine-tuning`, `knowledge-distillation`, `reinforcement-learning` — `"Experience with fine-tuning, distillation, reinforcement learning, small language models, or model optimization."`
   - **Group 6 (`nice_to_have`):** `aws`, `azure`, `gcp` — `"Experience with cloud platforms such as AWS, Azure, or GCP."` (broad parent `cloud` stays out).
5. **`evals/goldens/golden_085.json`** (Clera — `Applied AI Engineer (Matching & Search)`, 0 groups):
   - Reviewed and marked `groups_reviewed: true`; no multi-skill `"any of"` asks in qualifications or tech stack.
6. **`evals/goldens/golden_086.json`** (Cognition — `Applied AI Engineer`, 2 groups: 1 existing + 1 added):
   - **Group 1 (`required`, pre-existing):** `javascript`, `python`, `typescript` — `"strong coding proficiency (Python, JavaScript/TypeScript, or similar)"`.
   - **Group 2 (`nice_to_have`, added):** `agents`, `llms` — `"Have deployed or integrated LLM or agent-based systems in production settings"` (matching `golden_154`; `ai-deployment` stays standalone).
7. **`evals/goldens/golden_087.json`** (Anthropic — `Applied AI, Research Engineer`, 1 group):
   - **Group 1 (`required`):** `agents`, `ai-deployment` — `"Meaningful experience building with large language models -- whether shipping LLM-powered products, developing agents or workflows, or integrating models into production systems"` (`llms` is the overarching parent ask and stays standalone; `"Experience designing evals, building prototypes, or developing technical enablement"` has only 1 labeled skill `evaluation`).
8. **`evals/goldens/golden_089.json`** (Chime — `Lead Data Scientist, Credit Risk`, 0 groups):
   - Reviewed and marked `groups_reviewed: true`; no multi-skill `"any of"` asks with `>= 2` labeled skills (`Looker` is not in `expected`; `SQL and Python` and `statistics and machine learning` are conjunctive).
9. **`evals/goldens/golden_091.json`** (CAE AI startup — `AI/ML Engineer`, 1 group):
   - **Group 1 (`nice_to_have`):** `jax`, `pytorch`, `tensorflow` — `"Proficiency in Python and modern AI/ML frameworks (e.g., PyTorch, JAX, TensorFlow)."` (`python` and broad parent `ai-ml` stay standalone).
10. **`evals/goldens/golden_092.json`** (Brain Co. — `AI Security Engineer, 2027 New Grad`, 4 groups):
    - **Group 1 (`required`):** `bash`, `cpp`, `go`, `java`, `python` — `"Write reliable code in Python, Go, Java, C++, Bash, or similar."`
    - **Group 2 (`required`):** `agents`, `ai-developer-tooling`, `evaluation`, `prompt-engineering` — `"Have hands-on experience building with LLMs, or are eager to: prompting, agents, evals, or AI-assisted developer tooling."` (overarching ask `llms` stays standalone).
    - **Group 3 (`nice_to_have`):** `docker`, `github-actions`, `kubernetes`, `terraform` — `"Exposure to Kubernetes, Docker, Terraform, GitHub Actions, or a major cloud (AWS, GCP, Azure)."` (`cloud` is already `required` standalone from `"version control, CI/CD, containers, cloud"`).
    - **Group 4 (`nice_to_have`):** `aws`, `azure`, `gcp` — nested cloud provider list `"a major cloud (AWS, GCP, Azure)"`, matching `golden_151`'s convention.
    - Note: `degree` fields on `golden_092` are intentionally untouched (handled separately by PR #1243 / `HIR-1310`).

### Sealed `heldout` SF Goldens (NOT touched or inspected)

The 5 `heldout` San Francisco goldens — **`golden_080`, `golden_083`, `golden_088`, `golden_090`, `golden_093`** — remain completely sealed and untouched in this PR so the change stays 100% council-eligible under `HIR-1322`. They are left for Chandler's separate held-out pass under `HIR-323`.

### Blast radius & cost

- **Files changed:** 10 `dev` SF goldens (`golden_079`, `081`, `082`, `084`, `085`, `086`, `087`, `089`, `091`, `092`), `tests/test_new_goldens.py`, and this decision record.
- **Untouched:** `app/extract.py`, `taxonomy/skills.json`, `evals/LABELING.md`, all `heldout` goldens, `GOVERNANCE_PATHS`, `INFRA_BILLING_PATHS`, and all non-group fields (`requirement`, `raw_text`, `seniority`, `german`, `degree`, `production`) on the 10 edited goldens.
- **Existing baselines & noise check:** `tests/test_eval_noise.py` continues to pass because `eval_noise` rescores attribute accuracy (unchanged) and does not break on newly `groups_reviewed` keys.
- **Live re-read:** None (`€0`).

### How to revert

Run `git revert <merge-sha>` on `main`.
