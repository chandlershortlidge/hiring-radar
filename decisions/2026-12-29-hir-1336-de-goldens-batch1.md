## 2026-12-29 — Add Data Engineer dev goldens batch 1 (golden_161–golden_167) (HIR-1336)

### Options

1. **Add 7 strictly `v23`-only Data Engineer postings as `dev` goldens (`golden_161`–`golden_167`) in Batch 1 (`8 <= 10` non-test source files):** Expands the `dev` split with 7 verified Data Engineer postings covering German and English markets (Berlin/Germany and New York/US), using only skills already in `taxonomy/skills.json` v23 (319 skills), with zero `v24`-only skill mentions and zero edits to `heldout` goldens, `app/extract.py`, or `taxonomy/skills.json`. Keeps the PR strictly inside the `10`-file scope-creep threshold and council-eligible under `HIR-1322`.
2. **Wait for `taxonomy/skills.json` v24 or combine all Data Engineer goldens into one oversized PR:** Either delays `HIR-1336` `dev` coverage for `v23`-clean postings or exceeds `SCOPE_MAX_SOURCE_FILES = 10` in `scripts/merge_reviewed.py`.

### Choice

Option 1 — land the 7 `v23`-clean Data Engineer `dev` goldens (`golden_161`–`golden_167`) as Batch 1 (`8 <= 10` non-test source files: 7 new `dev` goldens + this decision record, plus isolated unit tests in `tests/test_hir1336_de_goldens_b1.py` so there is zero conflict with parallel Batch 2).

### Why & Key Rulings

All 7 postings are formatted with `app.extract.extraction_input(title, description_text)` for `job_description`, hashed with `sha256(description_text.encode("utf-8"))` for `source_sha256` (matching `scripts/new_goldens.py` and `golden_156`–`golden_160`), marked `split: "dev"`, `groups_reviewed: true`, and `seniority_reviewed: false` / `production_reviewed: false` / `attrs_reviewed: false` (remaining eligible for human spot-checks per `evals/LABELING.md`), with zero `v24` skills (`airbyte`, `amazon-athena`, `amazon-kinesis`, `apache-beam`, `apache-hudi`, `apache-iceberg`, `duckdb`, `fivetran`, `great-expectations`, `metabase`, `polars`, `trino`) labeled or mentioned in any of the 7 postings:

- **`golden_161` (job `5220`, H&R InfoTech GmbH — `Data Engineer BI / Softwareentwickler BI (m/w/d)`, `source_sha256=e56e2c46d5a49c34829db8c865a92ef22308fc5e97dca0cbfed62941e524f1c7`):**
  - `seniority: null`; `german: "required"` (`stated`, `"Verhandlungssichere Deutschkenntnisse"`); `degree: "bachelor"` (`required`, `degree_or_equivalent: true` — accepts `Berufsausbildung` alongside `Studium`); `production: null`.
  - **10 skills** with `alternative_group: 1` (`java`, `python`, `scala`, all `required` from `"mindestens einer Programmiersprache, zum Beispiel Python, Java oder Scala"`; `Verwendete Technologien` is a tech-stack list under Rule 4 / `HIR-389`, so it adds nothing over the requirements ask). Responsibilities-only mentions (`JavaScript`, `APIs`) are omitted per Rule 5.
- **`golden_162` (job `4824`, Wells Fargo — `Data Engineer & Scientist / Researcher, Spread Products AI/ML & Quantitative Pricing`, `source_sha256=7f8b3cf4e99c603e11579763a5a2ec6a2b1b921bc5e3936db787d4eff40f8cd1`):**
  - `seniority: "mid"` (`inferred`, `"4+ years..."`, open-ended `4+` -> `mid` per `HIR-243`); `german: null`; `degree: "master"` (`nice_to_have`, `degree_or_equivalent: false`, lowest level named under `Desired Qualifications` per `HIR-245`); `production: "required"` (`stated`, `"the ability to translate quantitative research into reliable production applications"`, `HIR-572`).
  - **34 skills** with 3 contiguous alternative groups: group 1 (`data-science`, `software-engineering` — `machine-learning` leaves because it is asked standalone), group 2 (`nosql`, `relational-databases` using v23 `relational-databases`), group 3 (`a2a`, `google-adk`, `langchain`, `langgraph`, `mcp`, all `nice_to_have`). `aws` and `data-pipelines` are `nice_to_have` under `HIR-507`.
- **`golden_163` (job `5027`, 23DATA — `Cloud AI & Data Engineer – Snowflake m/w/d - remote - deutschlandweit`, `source_sha256=88295ce611a6d16bbaa870c7b4bf403c81aea49f7ab1d14a01c97321f1a1339b`):**
  - `source_sha256` harmonized to `sha256(description_text)` (matching `scripts/new_goldens.py`).
  - `seniority: "mid"` (`inferred`, `"Mindestens 3 Jahre Berufserfahrung..."`, open-ended `3+` -> `mid` per `HIR-243`); `german: "required"` (`stated`, C1); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: "required"` (`stated`, `"Praktische Projekterfahrung mit Snowflake in produktiven Umgebungen"`, `HIR-572`).
  - **31 skills** with 7 contiguous alternative groups: group 1 (`cloud`, `data-engineering`, `data-warehousing`), group 2 (`embeddings`, `rag`), group 3 (`claude-code`, `codex`), group 4 (`aws`, `azure`, `gcp`), group 5 (`aws-bedrock`, `aws-s3`, `azure-data-lake-storage`, `azure-openai`), group 6 (`airflow`, `dagster`), group 7 (`mcp`, `streamlit`). All `Von Vorteil` items are `nice_to_have`.
- **`golden_164` (job `2992`, Fearless — `Senior AI and Data Engineer, (1099 Contractor)`, `source_sha256=c6438b658b3155b96315d61d11d518d1f12cd4ebc8b97f5f81c0094ef6466fcb`):**
  - `source_sha256` harmonized to `sha256(description_text)` (matching `scripts/new_goldens.py`).
  - `seniority: "senior"` (`stated`, `"Senior AI and Data Engineer"`); `german: null`; `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: "required"` (`stated`, `"2+ years building or operating LLM applications in production"`, `HIR-572`).
  - **24 skills** with 2 contiguous alternative groups: group 1 (`model-serving`, `openai-api`) and group 2 (`triton-inference-server`, `vllm`). `docling`, `llmops`, and `pgvector` are `nice_to_have` under `HIR-507`.
- **`golden_165` (job `2294`, LawZero — `Senior Data Platform Engineer`, `source_sha256=570e8bd5ceb16c3e3cffb9c7309f91834d187a6dfc59191640b1f6dc2440ee4d`):**
  - `seniority: "senior"` (`stated`, `"Senior Data\u00a0Platform Engineer"`); `german: null`; `degree: "bachelor"` (`required`, `degree_or_equivalent: false`); `production: null`.
  - **9 skills** with 2 contiguous alternative groups: group 1 (`apache-spark`, `ray`, both `required`, Bullet 2 — `ray` is not asked standalone in Bullet 7, so under `HIR-507` and `_stronger`/`_settle_groups` the first mention at equal strength wins) and group 2 (`kubernetes`, `slurm`, both `required`, Bullet 7). `docker` and `vector-databases` remain `nice_to_have` under `HIR-507`. Responsibilities-only `Data Governance` and `observability` are omitted per Rule 5.
- **`golden_166` (job `2132`, PTA — `Data Engineer (m/w/d) Data Platforms & AI`, `source_sha256=454638521a4941e710035d06556dac7413f9f787c53863cc4d797cbe7e18a3e9`):**
  - `seniority: "mid"` (`inferred`, `"Mindestens drei Jahre Erfahrung..."`, open-ended `3+` -> `mid` per `HIR-243`); `german: "required"` (`stated`, C1); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: null`.
  - **14 skills** with 2 contiguous alternative groups: group 1 (`data-engineering`, `software-engineering`) and group 2 (`apache-spark`, `databricks`, `kafka`, `microsoft-fabric`, `relational-databases`, `snowflake`). `python` (`"Python oder einer vergleichbaren Sprache"`) and `data-privacy-and-security` (single listed example in `z. B.` list) are `nice_to_have` under `HIR-507`.
- **`golden_167` (job `1000`, via Futuri GmbH — `Data Engineer / KI-Entwickler (m/w/d) – Geodaten & GIS`, `source_sha256=b4b1f37a544135347b052c4478ec3f05ef422f32397911ae7ea465a21153cc3b`):**
  - `job_description` wrapped with `extraction_input(title, description_text)` (`"Data Engineer / KI-Entwickler (m/w/d) – Geodaten & GIS\n\n..."`) and re-verified against `evals/LABELING.md`: title contains no seniority word (`seniority: null`) and adds no skills (Adjudication Rule 2).
  - Written in German, asks only `"Englischkenntnisse von Vorteil"` -> `german: null` (`HIR-535`); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: null`.
  - **2 skills** (`python`, `software-engineering`, both `required`). Responsibilities-only ETL/Data Warehouses/ML/PostGIS are omitted per Rule 5; bare `"KI"` is omitted per `HIR-87`.

### Blast radius & cost

- **Files changed (8 non-test source files + 1 new test file):**
  - `evals/goldens/golden_161.json`–`evals/goldens/golden_167.json` (`dev` split, `v23`-only)
  - `decisions/2026-12-29-hir-1336-de-goldens-batch1.md`
  - `tests/test_hir1336_de_goldens_b1.py`
- **Merge gate note:** All 7 new `golden_*.json` files are council-clearable `dev` goldens under `HIR-1322`, with `8 <= 10` non-test source files and zero `heldout`, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` files touched.
- **Existing eval baselines:** Adds 7 new `dev` goldens (expanding the `dev` split from 85 to 92) without modifying any existing golden or baseline.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
