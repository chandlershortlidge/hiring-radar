## 2026-12-29 — Add 8 v23-only Data Engineer dev goldens batch 2 (HIR-1336)

### Options

1. **Add 8 `v23`-only Data Engineer `split: "dev"` goldens (`golden_168`–`golden_175`) in a dedicated, council-eligible PR (`9 <= 10` non-test source files):** Expands the `dev` evaluation split with 8 diverse Data Engineer postings across German, English, and Dutch (`Berlin`, `Frankfurt`, `London`, `Amsterdam`, `Remote (EU)`), labeled strictly against `evals/LABELING.md` and `taxonomy/skills.json` v23 (319 skills) with zero dependency on `v24` skills, formatted via `app.extract.extraction_input(title, description_text)`, and isolated in a dedicated test file (`tests/test_hir1336_de_goldens_b2.py`) so it merges cleanly in parallel with Batch 1.
2. **Wait for taxonomy v24 or combine both Data Engineer batches into a single PR:** Either delays `v23` Data Engineer dev-split coverage unnecessarily or exceeds the `SCOPE_MAX_SOURCE_FILES = 10` scope-creep tripwire in `scripts/merge_reviewed.py`.

### Choice

Option 1 — add `evals/goldens/golden_168.json`–`evals/goldens/golden_175.json` alongside this decision record (`9 <= 10` non-test source files; zero `heldout` goldens, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` touched), keeping the PR strictly council-eligible under `HIR-1322`.

### Why & Key Rulings

All 8 postings are formatted with `app.extract.extraction_input(title, description_text)` for `job_description`, hashed with `sha256(description_text)` for `source_sha256` (matching `scripts/new_goldens.py` and `golden_156`–`golden_160`), marked `split: "dev"`, `groups_reviewed: true`, and `seniority_reviewed: false` / `production_reviewed: false` / `attrs_reviewed: false` (remaining eligible for human spot-checks per `evals/LABELING.md`), and verified to contain zero `v24` skill mentions (`airbyte`, `amazon-athena`, `amazon-kinesis`, `apache-beam`, `apache-hudi`, `apache-iceberg`, `duckdb`, `fivetran`, `great-expectations`, `metabase`, `polars`, `trino`):

- **`golden_168` (job `4146`, ANGEHEUERT GmbH — `Data Platform Engineer (m/w/d)`, Berlin, `source_sha256=6ab2ecded3e16f7b9257131a74d9dc0f13ab0c05428b370c2f7d42b110778bbd`):**
  - `seniority: "mid"` (`inferred`, `"Mindestens\u00a03–5 Jahre Berufserfahrung"`, midpoint 4.0 per `HIR-634`; posting invites both Senior and Mid); `german: "required"` (`stated`, minimum B1 even with fluent English); `degree: null`; `production: "required"` (`stated`, `"Aufbau und Betrieb von Datenpipelines oder Datenplattformen"`, `HIR-572`).
  - **14 skills** with 2 contiguous alternative groups: group 1 (`azure-data-factory`, `azure-synapse-analytics`, `required`), group 2 (`azure-devops`, `github-actions`, `nice_to_have`). Consuming `"API-basierten Datenintegrationen"` omitted per Adjudication Rule 3 (`HIR-517`); responsibilities-only `dbt` / `Airflow` omitted per Rule 5.
- **`golden_169` (job `2327`, Clera — `Lead Data Platform Engineer`, Berlin, `source_sha256=89d2583ad91bfb54aabd4b5b714725ef64343e4efd7a2e76c5d1282f5a624c58`):**
  - `seniority: "senior"` (`stated`, `"Lead Data Platform Engineer"` — harmonized after wrapping `job_description` with `extraction_input(title, description_text)`); `german: null`; `degree: null`; `production: "required"` (`stated`, `"building and operating production data systems"`, `HIR-572`).
  - **6 skills** (`access-control`, `data-modeling`, `data-pipelines`, `observability`, `python`, `sql`, all `required`). Bare `"orchestration"` omitted (`HIR-148`); responsibilities-only `"AI-powered development tools"` omitted per Rule 5.
- **`golden_170` (job `2209`, 7NXT GmbH — `Senior Data Engineer- Data & AI Platform (f/m/d)`, Berlin, `source_sha256=82327e2e995e67ee92bbcd44889e150f1dd37b584da9c7d014a869a627aa8629`):**
  - `seniority: "senior"` (`stated`, `"Senior Data Engineer- Data & AI Platform (f/m/d)"`); `german: null`; `degree: "master"` (`nice_to_have`, `degree_or_equivalent: false`); `production: "required"` (`stated`, `"building and running a production data warehouse"`, `HIR-572`).
  - **27 skills** with 1 alternative group (`agents`, `mcp`, `nice_to_have`). Stack-only `claude-code` and `github-actions` are `nice_to_have` (Rule 4); single-ID alternatives `airflow` (`"Airflow or a similar orchestrator"`) and `gcp` (`"GCP (BigQuery, GCS) or comparable cloud services"`) are `nice_to_have` (`HIR-507`), while standalone `bigquery` stays `required`. Consuming third-party APIs omitted (`HIR-517`); degree-field `Statistics` omitted (`HIR-148`).
- **`golden_171` (job `1592`, GENO Broker GmbH — `Data Engineer – Data Warehouse & AI Foundation (m/w/d)`, Frankfurt, `source_sha256=15368619dd01531b76b7d70f9e9a000326e3e3d16ce8f4a3085c7c0c08d42ad3`):**
  - `seniority: null`; `german: null` (German prose with no stated language ask, `HIR-535`); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: "required"` (`stated`, `"in den produktiven Einsatz gebracht"`, `HIR-572`).
  - **17 skills** with 3 contiguous `nice_to_have` alternative groups: group 1 (`apache-spark`, `azure`, `databricks`), group 2 (`rag`, `vector-search`), group 3 (`power-bi`, `tableau`). `"Zugriffsrechte"` maps to `required` `access-control` (`golden_135`/`golden_157` precedent).
- **`golden_172` (job `993`, Constructor — `Data Engineer: Merchant Intelligence Agent`, Remote (EU), `source_sha256=a4609439477a9565b2bfeb6085eb7c75e298159f70a4d52f3258b06a64dca4ea`):**
  - `seniority: null`; `german: null`; `degree: null`; `production: null`.
  - **19 skills** with 1 alternative group (`frontend-development`, `full-stack-development`, `nice_to_have`). `clickhouse` is `required` from Must-have (overrides Nice-to-have per Adjudication Rule 4); `"feed dashboards and APIs"` omitted from `apis` (`HIR-517`); bare `"tools"`/`"prompts"`/`"context"` omitted while `"evaluations"` maps to `evaluation`.
- **`golden_173` (job `2734`, Corriculo Ltd — `Senior AI & Data Engineer, Databricks, Microsoft Fabric, Python, COR7760`, London, `source_sha256=50d062ec42f50ea50adee7540896333833cd34d5900dc2fb7f615cc7ca592da6`):**
  - `seniority: "senior"` (`stated`, `"Senior AI & Data Engineer"`); `german: null`; `degree: null`; `production: null` (production support appears only in `The Role` responsibilities).
  - **10 skills** with 2 contiguous required alternative groups: group 1 (`azure`, `databricks`, `microsoft-fabric` — broad `cloud` stays outside the group), group 2 (`pyspark`, `python`). `"pipeline development"` maps to `required` `data-pipelines`; bare `"AI-powered solutions"` omitted from `ai-ml` (`HIR-87`); responsibilities-only `OpenAI`/`Claude`/production omitted per Rule 5.
- **`golden_174` (job `4534`, statworx — `Data Engineer NLP (m/w/d)`, Remote (EU), `source_sha256=9eb9300259299735c65d108d389c53aa3b83dd61721582fc98705006bbf29737`):**
  - `seniority: "senior"` (`inferred`, `"mindestens fünf Jahre einschlägige Berufserfahrung"`); `german: "nice_to_have"` (`stated`, `"verfügst über fortgeschrittene Deutschkenntnisse – oder bist bereit, diese aktiv auszubauen"`); `degree: "master"` (`required`, `degree_or_equivalent: false`); `production: null`.
  - **25 skills** with 3 contiguous required alternative groups: group 1 (`aws`, `azure`, `gcp`), group 2 (`databricks`, `snowflake`), group 3 (`azure-devops`, `github-actions`, `gitlab-ci`). Single-ID alternatives `data-engineering` (`"Data Engineering oder Data Architecture"`) and `terraform` (`"z. B. Terraform, Pulumi"`) are `nice_to_have` (`HIR-507`); responsibilities-only `Embeddings`/`Monitoring` omitted per Rule 5.
- **`golden_175` (job `5179`, Athora Netherlands — `Interim - Azure Data Platform Engineer`, Amsterdam, `source_sha256=eca18c439f96d8bfea2bd8a3d6256e319b42407f74ee6cd0fbf1c85c65546168`):**
  - `seniority: "mid"` (`inferred`, Dutch `"Aantoonbare ervaring met Azure cloud services en data engineering"` = `"proven experience"`; title `"Interim"` is a freelance contract, not `intern`); `german: null`; `degree: null`; `production: null`.
  - **10 skills** with 1 required alternative group (`azure-devops`, `databricks`, `terraform` from `"tools zoals Databricks, Azure DevOps en Terraform"`, `HIR-507`). `"Azure cloud services"` maps to `azure` only (no parent `cloud` per `evals/LABELING.md` lines 41–45 and `golden_017.json`); `"bouwen en beheren van webservices"` maps to `apis`.

### Blast radius & cost

- **Files changed (9 non-test source files + 1 new test file):**
  - `evals/goldens/golden_168.json`–`evals/goldens/golden_175.json` (`dev` split)
  - `decisions/2026-12-29-hir-1336-de-goldens-batch2.md`
  - `tests/test_hir1336_de_goldens_b2.py`
- **Merge gate note:** All 8 new `golden_*.json` files are `split: "dev"` goldens eligible for council clearance under `HIR-1322` (`9 <= 10` non-test source files, zero `heldout` files touched, zero `GOVERNANCE_PATHS` or `INFRA_BILLING_PATHS` touched).
- **Existing eval baselines:** Purely additive `dev` goldens; no existing golden is modified.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
