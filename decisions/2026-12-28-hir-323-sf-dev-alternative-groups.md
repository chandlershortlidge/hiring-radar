## 2026-12-28 — Add alternative groups to the grouped dev San Francisco goldens (HIR-323)

### Options

1. **Add `alternative_group` annotations and `groups_reviewed: true` to the 8 grouped `dev`-split San Francisco goldens (`golden_079`, `081`, `082`, `084`, `086`, `087`, `091`, `092`) without modifying any other fields or any `heldout` golden:** Makes all 8 grouped `dev` SF keys eligible for `group_f1` scoring under `evals/LABELING.md`, stays within the 10-non-test-file scope cap (`9` non-test files: `8` goldens + `1` decision record), keeps the diff 100% council-eligible under `HIR-1322`, and leaves the 5 sealed `heldout` SF goldens untouched for Chandler's held-out pass.
2. **Also mark the 2 zero-group `dev` SF goldens (`golden_085`, `golden_089`) in the same PR:** Pushes non-test files to 11 (`> SCOPE_MAX_SOURCE_FILES = 10`) while adding 0 groups.
3. **Edit all 15 SF goldens (including the 5 `heldout` keys) in one PR:** Violates the sealed `heldout` policy (`HIR-1322`), disqualifying council auto-merge.

### Choice

Option 1 — `dev`-only `alternative_group` + `groups_reviewed: true` pass across all 8 grouped `dev` SF goldens, leaving skills, `requirement`, `raw_text`, `seniority`, `german`, `degree`, and `production` unchanged per `HIR-323`'s Out of Scope.

### Per-Golden Group Summary (8 grouped `dev` SF goldens, 18 groups total: 17 added + 1 existing)

All 8 grouped `dev` SF goldens now carry `"groups_reviewed": true`, 1-indexed contiguous integer `alternative_group` IDs, and `>= 2` members per group. Per `evals/LABELING.md`, *"Each member keeps its own criterion and label. A group changes no `requirement`."*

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
4. **`evals/goldens/golden_084.json`** (Scale AI — `Frontier Agents Engineer (Applied AI)`, 5 groups):
   - **Group 1 (`required`):** `ai-ml`, `software-engineering` — `"4+ years of software engineering, machine learning, or applied AI experience."` `machine-learning` leaves because it is asked standalone in bullet 5 (`"Strong understanding of machine learning fundamentals"`).
   - **Group 2 (6 members, existing `requirement` labels preserved):** `agents`, `anthropic-api`, `mcp`, `openai-api`, `rag`, `vector-databases` — `"Experience with modern AI tooling, including OpenAI, Claude, MCP, agent frameworks, vector databases, or retrieval systems."` Single 6-skill `"or"` ask; existing pre-`HIR-507` `requirement` labels (`nice_to_have` on `anthropic-api`/`mcp`/`openai-api`, `required` on `agents`/`rag`/`vector-databases`) stay untouched per `evals/LABELING.md` (*"A group changes no `requirement`"*).
   - **Group 3 (`nice_to_have`):** `knowledge-graphs`, `vector-search` — `"Experience with RAG, semantic search, knowledge graphs, customer intelligence systems, or structured knowledge representations."` (`rag` is already `required` above).
   - **Group 4 (`nice_to_have`):** `fine-tuning`, `knowledge-distillation`, `reinforcement-learning` — `"Experience with fine-tuning, distillation, reinforcement learning, small language models, or model optimization."`
   - **Group 5 (`nice_to_have`):** `aws`, `azure`, `gcp` — `"Experience with cloud platforms such as AWS, Azure, or GCP."` (broad parent `cloud` stays out).
5. **`evals/goldens/golden_086.json`** (Cognition — `Applied AI Engineer`, 2 groups: 1 existing + 1 added):
   - **Group 1 (`required`, pre-existing):** `javascript`, `python`, `typescript` — `"strong coding proficiency (Python, JavaScript/TypeScript, or similar)"`.
   - **Group 2 (`nice_to_have`, added):** `agents`, `llms` — `"Have deployed or integrated LLM or agent-based systems in production settings"` (matching `golden_154`; `ai-deployment` stays standalone).
6. **`evals/goldens/golden_087.json`** (Anthropic — `Applied AI, Research Engineer`, 1 group):
   - **Group 1 (`required`):** `agents`, `ai-deployment` — `"Meaningful experience building with large language models -- whether shipping LLM-powered products, developing agents or workflows, or integrating models into production systems"` (`llms` is the overarching parent ask and stays standalone; `"Experience designing evals, building prototypes, or developing technical enablement"` has only 1 labeled skill `evaluation`).
7. **`evals/goldens/golden_091.json`** (CAE AI startup — `AI/ML Engineer`, 1 group):
   - **Group 1 (`nice_to_have`):** `jax`, `pytorch`, `tensorflow` — `"Proficiency in Python and modern AI/ML frameworks (e.g., PyTorch, JAX, TensorFlow)."` (`python` and broad parent `ai-ml` stay standalone).
8. **`evals/goldens/golden_092.json`** (Brain Co. — `AI Security Engineer, 2027 New Grad`, 3 groups):
   - **Group 1 (`required`):** `bash`, `cpp`, `go`, `java`, `python` — `"Write reliable code in Python, Go, Java, C++, Bash, or similar."`
   - **Group 2 (`required`):** `agents`, `ai-developer-tooling`, `evaluation`, `prompt-engineering` — `"Have hands-on experience building with LLMs, or are eager to: prompting, agents, evals, or AI-assisted developer tooling."` (overarching ask `llms` stays standalone).
   - **Group 3 (`nice_to_have`, 7 members):** `aws`, `azure`, `docker`, `gcp`, `github-actions`, `kubernetes`, `terraform` — `"Exposure to Kubernetes, Docker, Terraform, GitHub Actions, or a major cloud (AWS, GCP, Azure)."` Single 7-skill `"or"` ask (`cloud` is already `required` standalone from `"version control, CI/CD, containers, cloud"`, unlike `golden_151` where `cloud` sits inside the outer group).
   - Note: `degree` fields on `golden_092` are intentionally untouched (handled separately by PR #1243 / `HIR-1310`).

### Audited Zero-Group `dev` SF Goldens & Sealed `heldout` SF Goldens (NOT modified in this PR)

- **Audited zero-group `dev` SF goldens (`golden_085` Clera, `golden_089` Chime):** Both were inspected and confirmed to contain **0 multi-skill `"any of"` alternative groups** (`golden_085` has conjunctive `TypeScript and React` plus a company tech stack; `golden_089` has conjunctive `SQL and Python` and `statistics and machine learning`, and `Looker` is not in `expected`). Both are left untouched in this PR to stay within the 10-non-test-file scope cap (`SCOPE_MAX_SOURCE_FILES = 10`).
- **Sealed `heldout` SF goldens (`golden_080`, `golden_083`, `golden_088`, `golden_090`, `golden_093`):** Completely sealed, uninspected, and untouched in this PR so the change stays 100% council-eligible under `HIR-1322`. Left for Chandler's separate held-out pass under `HIR-323`.

### Blast radius & cost

- **Files changed:** 8 grouped `dev` SF goldens (`golden_079`, `081`, `082`, `084`, `086`, `087`, `091`, `092`), `tests/test_new_goldens.py`, and this decision record (`9` non-test source files `<= 10`).
- **Untouched:** `app/extract.py`, `taxonomy/skills.json`, `evals/LABELING.md`, all `heldout` goldens, `golden_085`, `golden_089`, `GOVERNANCE_PATHS`, `INFRA_BILLING_PATHS`, and all non-group fields (`requirement`, `raw_text`, `seniority`, `german`, `degree`, `production`) on the 8 edited goldens.
- **Existing baselines & noise check:** `tests/test_eval_noise.py` continues to pass because `eval_noise` rescores attribute accuracy (unchanged) and does not break on newly `groups_reviewed` keys.
- **Live re-read:** None (`€0`).

### How to revert

Run `git revert <merge-sha>` on `main`.
