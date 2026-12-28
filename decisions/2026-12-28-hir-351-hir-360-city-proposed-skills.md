## 2026-12-28 — City-batch proposed-skills triage for Austin, Boston, London, Amsterdam, Seattle, Los Angeles, Chicago, and San Jose (taxonomy v20, HIR-351, HIR-360)

### Options

1. **Add 22 zero-FP, unambiguous technical skills (covering 23 unique pending labels) and record exact dispositions for the remaining 35 labels:** Review all 35 pending `proposed_skill` labels (`>= 3` jobs) across `HIR-351` (`1,520` jobs in Austin, Boston, London, Amsterdam) and all 35 pending labels across `HIR-360` (`1,503` jobs in Seattle, Los Angeles, Chicago, San Jose) from the live DB audit (`repair.yml` run `52317174651`, 58 unique labels in the union). Promote only concrete, unambiguous technical skills with **zero dev-golden false-positive hits** (protecting `F1_FLOOR = 0.930` on the 74 `dev` goldens without touching any golden labels).
2. **Add all unresolved labels (including those with dev-golden hits or broad umbrellas):** Introduces unlabelled false positives on `dev` goldens (`golden_003`, `golden_052`, `golden_053`, `golden_067`, `golden_079`, `golden_081`, `golden_089`, `golden_123`, `golden_126`, `golden_133`, `golden_149`), risks breaching `F1_FLOOR = 0.930`, and re-introduces previously rejected ambiguous/umbrella terms (`triton`, `responsible ai`, `data structures and algorithms`, `gpu computing`).
3. **Leave both city queues untouched:** Keeps high-frequency, zero-collision AI/ML and infrastructure skills (`rlhf` 33 global jobs, `anomaly detection` 31, `imitation learning` 30, `diffusion models` 29, `infiniband` 24, `neo4j` 23, `graph databases` 23, `azure machine learning` 22, `hpc` 16 across `hpc`/`high-performance computing`, `scipy` 11, etc.) off the chart.

### Choice

Option 1 — bump `taxonomy/skills.json` from `version` 19 → 20 (`273 → 295` skills) and add the **22** verified, zero-dev-FP technical skills below (all `reviewed: true`, zero ID/display/alias collisions, all aliases lowercase and `>= 3` chars for `web/src/cvSkills.js`, recorded in `tests/fixtures/skill_ids.json` and `taxonomy/added.json`).

#### (a) Already added in v17/v18 (10 labels in the 58-label union)

| Label | HIR-351 jobs | HIR-360 jobs | Global Top 40 | Resolved skill ID |
| --- | ---: | ---: | ---: | --- |
| `azure openai` | 19 | 29 | 79 | `azure-openai` (v18, `HIR-475`) |
| `claude agent sdk` | 14 | 11 | 37 | `claude-agent-sdk` (v18, `HIR-475`) |
| `ai governance` | 9 | 9 | 25 | `ai-governance` (v18, `HIR-475`) |
| `lora` | 9 | 7 | 32 | `lora` (v18, `HIR-475`) |
| `salesforce` | 9 | 0 | 35 | `salesforce` (v18, `HIR-475`) |
| `webhooks` | 9 | 0 | 39 | `webhooks` (v18, `HIR-475`) |
| `structured outputs` | 0 | 9 | 46 | `structured-outputs` (v18, `HIR-475`) |
| `data governance` | 0 | 8 | — | `data-governance` (v18, `HIR-475`) |
| `servicenow` | 0 | 8 | 22 | `servicenow` (v18, `HIR-475`) |
| `bicep` | 7 | 0 | — | `azure-bicep` (alias `bicep`, v18, `HIR-475`) |

*(Note: the Global Top 40 audit in run `52317174651` also lists `datadog` [36 jobs, already added in v17 `HIR-131`] and `delta lake` [23 jobs, already added in v18 `HIR-475`].)*

#### (b) Added in this PR (22 skills covering 23 unique union labels — all 0 dev-golden hits)

| ID | Display | Aliases | Parents | HIR-351 | HIR-360 | Global Top 40 | Dev-golden hits |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| `amazon-eks` | Amazon EKS | `["aws eks", "eks"]` | `["aws", "kubernetes"]` | 9 | 0 | — | 0 |
| `amazon-sqs` | Amazon SQS | `["aws sqs", "sqs"]` | `["aws"]` | 8 | 0 | — | 0 |
| `anomaly-detection` | Anomaly Detection | `[]` | `["machine-learning"]` | 8 | 9 | 31 | 0 |
| `azure-machine-learning` | Azure Machine Learning | `["azure ml", "azureml"]` | `["azure"]` | 7 | 0 | 22 | 0 |
| `diffusion-models` | Diffusion Models | `["diffusion model"]` | `["deep-learning"]` | 0 | 13 | 29 | 0 |
| `dpo` | DPO | `["direct preference optimization"]` | `["fine-tuning"]` | 8 | 0 | — | 0 |
| `feature-stores` | Feature Stores | `["feature store"]` | `["mlops"]` | 8 | 0 | — | 0 |
| `graph-databases` | Graph Databases | `["graph database", "graph db"]` | `[]` | 8 | 0 | 23 | 0 |
| `hpc` | HPC | `["high-performance computing", "high performance computing"]` | `[]` | 9 + 7 | 0 | — | 0 |
| `imitation-learning` | Imitation Learning | `[]` | `["machine-learning"]` | 0 | 9 | 30 | 0 |
| `infiniband` | InfiniBand | `[]` | `["networking"]` | 12 | 0 | 24 | 0 |
| `microsoft-graph` | Microsoft Graph | `["microsoft graph api", "ms graph"]` | `["apis"]` | 9 | 0 | — | 0 |
| `milvus` | Milvus | `[]` | `["vector-databases"]` | 0 | 7 | — | 0 |
| `mlir` | MLIR | `[]` | `[]` | 0 | 7 | — | 0 |
| `neo4j` | Neo4j | `[]` | `["graph-databases"]` | 9 | 8 | 23 | 0 |
| `off-policy-evaluation` | Off-Policy Evaluation | `[]` | `["evaluation"]` | 0 | 8 | — | 0 |
| `powershell` | PowerShell | `[]` | `[]` | 0 | 7 | — | 0 |
| `rdma` | RDMA | `["remote direct memory access"]` | `["networking"]` | 0 | 9 | — | 0 |
| `rlhf` | RLHF | `["reinforcement learning from human feedback"]` | `["fine-tuning", "reinforcement-learning"]` | 9 | 10 | 33 | 0 |
| `scipy` | SciPy | `[]` | `["python"]` | 11 | 0 | — | 0 |
| `spark-ml` | Spark ML | `["spark mllib", "mllib"]` | `["apache-spark", "machine-learning"]` | 0 | 8 | — | 0 |
| `synthetic-data-generation` | Synthetic Data Generation | `["synthetic data"]` | `["machine-learning"]` | 0 | 7 | — | 0 |

Notes:
- `hpc` merges both `hpc` (`9` jobs) and `high-performance computing` (`7` jobs) from `HIR-351` as spelling variants of the same technical discipline.
- `neo4j` was left out at 2 postings in `HIR-219` (`DECISIONS 2026-11-11`) and now graduates with `23` distinct jobs globally (`9` in `HIR-351`, `8` in `HIR-360`) under `graph-databases`, matching the `weaviate`/`pgvector` → `vector-databases` pattern.
- `diffusion-models` deliberately omits bare `"diffusion"` to avoid physics/chemistry prose collisions.
- `rlhf` deliberately omits bare `"alignment"` to avoid stakeholder/safety-alignment prose collisions (`golden_051`, `golden_059`, `golden_063`, `golden_074`, `golden_082`).
- `feature-stores` deliberately omits `"feast"` to avoid English noun collisions (`golden_073`).

#### (c) Turned down / deferred (25 labels in the 58-label union)

| Label | HIR-351 | HIR-360 | Global Top 40 | Disposition & reason (including 74-dev-golden FP check) |
| --- | ---: | ---: | ---: | --- |
| `triton` | 14 | 15 | 39 | **Turned down (permanently unresolvable):** Ambiguous between NVIDIA Triton Inference Server (`triton-inference-server` already exists) and OpenAI Triton GPU kernels; explicitly rejected in `DECISIONS 2026-10-20`, `HIR-72`, `HIR-128`, and pinned by `test_ambiguous_bare_labels_still_resolve_to_nothing` (2 dev hits: `golden_050`, `golden_067`). |
| `responsible ai` | 8 | 12 | 36 | **Turned down:** Broad ethics/policy umbrella already rejected in `HIR-475` (2 dev hits: `golden_004`, `golden_151`); concrete governance is tracked by `ai-governance`. |
| `c` | 0 | 15 | 28 | **Turned down:** Single-letter label with severe collision risk against `C++`/`C#` (6 dev goldens match `C++`/`C#`), list markers, and `cvSkills.js`'s `MIN_PHRASE = 3` rule. |
| `data structures and algorithms` | 0 | 12 | 29 | **Turned down:** Generic CS curriculum topic already rejected in `HIR-475` and pinned by `test_hir475_turned_down_fde_labels_stay_out` (1 dev hit: `golden_054`). |
| `simulation` | 8 | 8 | — | **Turned down:** Overly broad noun spanning physics/CAE (`golden_091`), security (`security-simulation`, `golden_019`), and general modeling (`golden_054`; 3 dev hits). |
| `workflow orchestration` | 9 | 0 | — | **Turned down:** Generic umbrella overlapping `llm-orchestration`, `workflow-automation`, `airflow`, `dagster`, `prefect`, and `temporal` (16 broad orchestration dev hits; proposed on `golden_078`). |
| `performance profiling` | 0 | 10 | 25 | **Turned down:** Generic engineering practice umbrella without a clean skill boundary (overlaps `observability`, `inference-optimization`, and general systems engineering). |
| `performance optimization` | 0 | 7 | — | **Turned down:** Generic engineering practice umbrella (1 dev hit: `golden_008`). |
| `caching` | 0 | 8 | — | **Turned down:** Generic systems concept overlapping `redis` and KV-cache inference optimization (1 dev hit: `golden_067`). |
| `embedded systems` | 0 | 7 | — | **Turned down:** Broad hardware/domain umbrella; `"embedded"` appears in 6 dev goldens (`golden_051`, `golden_053`, `golden_058`, `golden_063`, `golden_068`, `golden_089`), mostly as an ordinary English adjective. |
| `gpu computing` | 0 | 9 | 26 | **Turned down:** Broad umbrella covered by `cuda`, `nccl`, `distributed-training`, and `ai-infrastructure`; explicitly left unlanded in `HIR-72`/`HIR-128` (`test_v8_parents_follow_the_existing_precedents` asserts `"gpu-computing" not in t.skills`) and `"GPU"` appears in 5 dev goldens (`golden_050`, `golden_067`, `golden_071`, `golden_129`, `golden_150`). |
| `microsoft 365` | 7 | 0 | — | **Turned down:** General office productivity suite rather than an engineering skill (1 dev hit: `golden_125`, `"Office 365 Administrator"`). |
| `jira` | 0 | 7 | 27 | **Turned down / deferred:** Issue-tracking/project-management tool rather than a core engineering technology; also explicitly asked for in `golden_133` (proposed by Haiku in dev eval). |
| `vision-language models` | 8 | 11 | 34 | **Deferred (golden-aware batch):** Valid multimodal specialty, but explicitly named in 2 dev goldens (`golden_081` `"vision-language models (VLMs)"`, proposed by Haiku; `golden_067` `"VLM endpoints"`); adding without relabeling dev goldens risks `F1_FLOOR = 0.930`. |
| `multimodal models` | 8 | 0 | 28 | **Deferred (golden-aware batch):** Mentioned in 3 dev goldens (`golden_081`, `golden_084`, `golden_087`); defer alongside `vision-language models`. |
| `information retrieval` | 0 | 9 | 26 | **Deferred (golden-aware batch):** Proposed by Haiku on 2 dev goldens (`golden_052`, `golden_079`) and partially overlaps `rag` and `vector-search`. |
| `aws lambda` | 9 | 8 | 25 | **Deferred (golden-aware batch):** Valid AWS serverless skill, but explicitly listed in `golden_003` (`"AWS (Lambda, S3, ECS, and more)"`, proposed by Haiku in dev eval); defer until `golden_003` is updated together. |
| `a2a` | 0 | 7 | 25 | **Deferred (golden-aware batch):** Valid agent-to-agent protocol, but explicitly named in `golden_003` (`"agent-to-agent (A2A) communication"`, proposed by Haiku in dev eval). |
| `microsoft copilot studio` | 8 | 0 | 25 | **Deferred (golden-aware batch):** Explicitly named in `golden_133` (proposed by Haiku in dev eval); already deferred in `HIR-475`. |
| `ocr` | 8 | 0 | 24 | **Deferred (golden-aware batch):** Mentioned in `golden_123` (`"OCR-Technologien"`) and adjacent to `structured-data-extraction` ("Document processing & extraction"). |
| `looker` | 8 | 0 | 22 | **Deferred (golden-aware batch):** Valid BI tool, but proposed by Haiku on **3** dev goldens (`golden_053`, `golden_089`, `golden_149`); adding without relabeling would add 3 FPs and threaten `F1_FLOOR = 0.930`. |
| `amazon redshift` | 8 | 0 | — | **Deferred (golden-aware batch):** Valid AWS data warehouse, but explicitly listed in `golden_053` (`"Redshift, Snowflake, BigQuery"`, proposed by Haiku in dev eval). |
| `amazon ecs` | 7 | 0 | — | **Deferred (golden-aware batch):** Valid AWS container service, but explicitly listed in `golden_003` (`"AWS (Lambda, S3, ECS, and more)"`, proposed by Haiku in dev eval). |
| `sharepoint` | 8 | 0 | — | **Deferred (golden-aware batch):** Enterprise collaboration platform mentioned in `golden_126` (`"SharePoint-Lösungen"`). |
| `perl` | 0 | 7 | — | **Deferred:** Legacy scripting language heavily concentrated in a single city (`Seattle=6, San Jose=1`), low priority for core AI/ML demand; revisit if broader SWE demand grows. |

### Why

Auditing all 8 expansion cities (`HIR-351`: Austin, Boston, London, Amsterdam; `HIR-360`: Seattle, Los Angeles, Chicago, San Jose; `3,023` total city-batch postings in run `52317174651`) reveals strong, recurring demand for LLM post-training (`rlhf`, `dpo`), generative/embodied ML (`diffusion-models`, `imitation-learning`, `anomaly-detection`, `synthetic-data-generation`, `off-policy-evaluation`), HPC/GPU networking and compilers (`hpc`, `infiniband`, `rdma`, `mlir`), graph and vector databases (`graph-databases`, `neo4j`, `milvus`), cloud AI/infra services (`azure-machine-learning`, `amazon-eks`, `amazon-sqs`, `microsoft-graph`), and core Python/MLOps/data tooling (`scipy`, `feature-stores`, `spark-ml`, `powershell`). Every single one of the 22 promoted skills has **0 hits** across all 74 `dev` goldens, maximizing taxonomy coverage across the 8 cities while protecting the `F1_FLOOR = 0.930` quality gate. Valid high-demand skills that already appear in `dev` goldens (`aws lambda`, `a2a`, `vision-language models`, `multimodal models`, `looker`, `ocr`, `information retrieval`, `amazon redshift`, `amazon ecs`, `microsoft copilot studio`, `sharepoint`) are cleanly deferred to a golden-aware batch where the corresponding `dev` goldens can be relabeled in lockstep.

### Blast radius & cost

- **Files changed:** `taxonomy/skills.json` (v19 → v20), `taxonomy/added.json`, `tests/fixtures/skill_ids.json`, `tests/test_taxonomy.py`, and this decision record.
- **Dev eval:** Automated via `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched weekly/end-of-wave under Rule 3 (targeted re-read applies only to postings naming the new skills).

### How to revert

Run `git revert <merge-sha>` on `main`.
