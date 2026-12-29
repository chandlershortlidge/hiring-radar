## 2026-12-29 — Add 5 v24-dependent Data Engineer dev goldens batch 3 (golden_176–golden_180) (HIR-1336)

### Options

1. **Add the final 5 `v24`-dependent Data Engineer `split: "dev"` goldens (`golden_176`–`golden_180`) in a dedicated, council-eligible PR (`6 <= 10` non-test source files):** Completes the 20-posting Data Engineer `dev` evaluation suite (`golden_161`–`golden_180`) against `taxonomy/skills.json` v24 (331 skills), exercising the newly added `v24` skills `amazon-athena`, `apache-iceberg`, and `trino`, with every posting formatted via `app.extract.extraction_input(title, description_text)`, hashed with `sha256(description_text)`, verified against `app.seniority.settle()`, and covered by an isolated test suite (`tests/test_hir1336_de_goldens_b3.py`) plus updating the `v24` allowlist in `tests/test_new_goldens.py`.
2. **Leave the 5 `v24`-dependent Data Engineer postings out of the `dev` split:** Leaves `apache-iceberg`, `amazon-athena`, and `trino` under-represented in Data Engineer `dev` evaluation coverage even though taxonomy v24 is now merged on `main`.

### Choice

Option 1 — add `evals/goldens/golden_176.json`–`evals/goldens/golden_180.json` alongside this decision record (`6 <= 10` non-test source files; zero `heldout` goldens, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` touched), keeping the PR strictly council-eligible under `HIR-1322`.

### Why & Key Rulings

All 5 postings are formatted with `app.extract.extraction_input(title, description_text)` for `job_description`, hashed with `sha256(description_text.encode("utf-8"))` for `source_sha256` (matching `scripts/new_goldens.py` and `golden_156`–`golden_175`, with zero collisions across all `golden_*.json` + `excluded.json`), verified 5/5 against `app.seniority.settle()`, marked `split: "dev"`, `groups_reviewed: true`, and `seniority_reviewed: false` / `production_reviewed: false` / `attrs_reviewed: false` (remaining eligible for human spot-checks per `evals/LABELING.md`), and audited against all 331 skills in `taxonomy/skills.json` v24:

- **`golden_176` (job `2855`, KAYAK — `Staff Data Platform Engineer`, Berlin, `source_sha256=e628bf991a6b8ecad8f3acd0208c842820094621848083309112fa855bcb11a6`):**
  - `seniority: "senior"` (`stated`, `"Staff Data Platform Engineer"`); `german: null`; `degree: null`; `production: "required"` (`stated`, `"building and operating streaming data pipelines — ... in production environments"`, `HIR-572`).
  - **19 skills** with 1 contiguous alternative group (`flink`, `kafka`, `nice_to_have`), exercising `v24` **`apache-iceberg`** (`nice_to_have` via `HIR-507` single example) and **`trino`** (`nice_to_have` under `To stand out:`). `aws-s3` (`"cloud object storage (e.g. S3)"`) and `data-governance` (`"data contracts, data governance, metadata, or semantic-layer systems"`) are `nice_to_have` via `HIR-507`. `cloud` comes from `"public cloud provider"` (`nice_to_have`) rather than `"cloud object storage"` (`golden_149`/`golden_153` precedent); `"writing maintainable, testable production code"` omits `software-engineering` and `testing` (`golden_018` precedent); responsibilities-only `observability`/`monitoring` omitted (Rule 5).
- **`golden_177` (job `2287`, SumUp — `Data Platform Engineer (Mid-Level)`, Berlin, `source_sha256=f43ea27b62321478c0b08293574ae68ba71fcc8bcea99ce34e6f0bc6c2334aa0`):**
  - `seniority: "mid"` (`stated`, `"Data Platform Engineer (Mid-Level)"`); `german: null`; `degree: null`; `production: null` (`"building internal platforms consumed by other teams"` carries no production wording per `evals/LABELING.md`).
  - **21 skills** with 4 contiguous alternative groups: group 1 (`go`, `python`, `required`), group 2 (`docker`, `helm`, `kubernetes`, `terraform`, `required`), group 3 (`airflow`, `dbt`, `snowflake`, `trino`, `required` — exercising `v24` **`trino`**), group 4 (`clickhouse`, `flink`, `kafka`, `nice_to_have`). Bare `"AI-enabled systems"` omits `ai-ml` (`HIR-87`), while `"agentic SRE"` maps to `agents` (`nice_to_have`); responsibilities-only `GCP`/`ETL`/`AI/ML` omitted (Rule 5); YoE role-title line omits `data-engineering` (Rule 2).
- **`golden_178` (job `112`, EY Consulting GmbH — `Berater Snowflake Data Engineer - AI & Data (w/m/d)`, Berlin, `source_sha256=c15e10a8e58c6096580147456808348daff02a4c82967d5107f63aa7e79607c4`):**
  - `seniority: "senior"` (`inferred`, `"4–7 Jahre Berufserfahrung im Big-Data-Engineering-, Data-Warehousing- oder ETL-Umfeld"`, midpoint 5.5 per `HIR-634`); `german: "required"` (`stated`, C1); `degree: "bachelor"` (`required`, `degree_or_equivalent: true` — `"oder eine vergleichbare Qualifikation"`); `production: null`.
  - **15 skills** with 3 contiguous `required` alternative groups: group 1 (`data-engineering`, `data-pipelines`, `data-warehousing`), group 2 (`aws`, `azure` — no parent `cloud`), group 3 (`java`, `python`, `scala`), exercising `v24` **`apache-iceberg`** (`required`). `Snowflake`/`Cloud`/`Kafka`/`DBT` appear only in title / `Deine Aufgaben` and not in `Dein Skillset` (omitted per Rule 5).
- **`golden_179` (job `4920`, Aroundhome — `Senior Data Engineer - Modern Data Platform & AI (all genders)`, Berlin, `source_sha256=5e9ea4f8010dd89a824c2635ce4897c730e24a236a63c455bb8983764ba20033`):**
  - `seniority: "senior"` (`stated`, `"Senior Data Engineer"`); `german: null`; `degree: "master"` (`required`, `degree_or_equivalent: true`); `production: null`.
  - **25 skills** with 5 contiguous `required` alternative groups, exercising `v24` **`amazon-athena`** in group 3: group 1 (`databricks`, `delta-lake`, `snowflake`), group 2 (`apache-spark`, `dbt`, `python`, `sql`), group 3 (`amazon-athena`, `aws-s3`, `kafka`, `terraform`), group 4 (`feature-stores`, `mlflow`), group 5 (`airflow`, `git`). `aws` is `nice_to_have` via `HIR-507` (single cloud platform example after `"such as"`). Per `app/extract.py` `_stronger`/`_settle_groups` (and `golden_165` precedent), when a skill appears in two alternative lists at equal strength (`required`), the first occurrence in document order wins: `kafka` stays in group 3 (`MSK/Kafka`), `apache-spark` and `dbt` stay in group 2, and sole remaining streaming member `flink` (all partners `Kafka`/`Spark` are on the taxonomy, not `off_list`) drops its singleton group as `required` (`golden_074`/`golden_162` precedent). Responsibilities-only tools (`Cursor`, `ETL`, `feature engineering`, `microservices`, `model serving`, `testing`) are omitted (Rule 5).
- **`golden_180` (job `2232`, Smartly.io — `Senior Data Platform Engineer`, Berlin, `source_sha256=cf9175bd101f6db33a228d19d9ac33ebf92ef5bf1e0a98be1eb2181490c4b465`):**
  - `seniority: "senior"` (`stated`, `"Senior Data Platform Engineer"`); `german: null` (English-only requirement); `degree: null`; `production: "required"` (`stated`, `"Strong experience building and operating production software systems"`, `HIR-572`).
  - **24 skills** with 5 contiguous `nice_to_have` alternative groups, exercising `v23` `relational-databases` & `protocol-buffers` and `v24` **`apache-iceberg`** in group 1: group 1 (`apache-iceberg`, `aws-s3`, `bigquery`, `clickhouse`), group 2 (`github-actions`, `infrastructure-as-code`), group 3 (`protocol-buffers`, `testing`), group 4 (`ai-ml`, `feature-stores` from `"Experience supporting analytics, AI/ML, feature-store-style access patterns, or cross-domain product-service integrations"`), group 5 (`go`, `python`, `ruby`, `typescript`). Single-ID alternatives `backend-development` (`"preferably in platform, infrastructure, backend, or data-intensive environments"`), `postgresql`, `kafka`, and `cloud` are `nice_to_have` via `HIR-507` (and `"preferably"`). Responsibilities-only `GitOps` omitted (Rule 5).

### Blast radius & cost

- **Files changed (6 non-test source files + 2 test files):**
  - `evals/goldens/golden_176.json`–`evals/goldens/golden_180.json` (`dev` split, `v24`-dependent Data Engineer postings)
  - `decisions/2026-12-29-hir-1336-de-goldens-batch3.md`
  - `tests/test_hir1336_de_goldens_b3.py`
  - `tests/test_new_goldens.py` (extends the `v24` `allowed` dict in `test_hir1341_dev_goldens_updated_for_taxonomy_v24`)
- **Merge gate note:** All 5 new `golden_*.json` files are `split: "dev"` goldens eligible for council clearance under `HIR-1322` (`6 <= 10` non-test source files, zero `heldout` files touched, zero `GOVERNANCE_PATHS` or `INFRA_BILLING_PATHS` touched).
- **Existing eval baselines:** Purely additive `dev` goldens (expanding the `dev` split from 100 to 105); no existing golden is modified.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
