## 2026-12-29 — Promote 2 unparked intern dev goldens and add 5 German-text/English-asked dev goldens (HIR-816, HIR-241)

### Options

1. **Promote `golden_055` and `golden_056` out of `evals/goldens/excluded.json` as `dev` goldens and add 5 unique `HIR-816` German-text/English-asked postings as `dev` goldens (`golden_156`–`golden_160`), skipping job `135`:** Closes the parked `HIR-241` NY intern postings now that `intern` seniority has landed on `main` (`#1246`), adds 5 `HIR-816` regression cases for the `HIR-535` German-language rule (postings written in German that ask only for English or no spoken language → `german: null`), and preserves sealed `heldout` integrity by skipping job `135` whose `source_sha256` already lives in `evals/goldens/golden_024.json`.
2. **Keep `golden_055`/`golden_056` parked in `excluded.json` or include job `135` as a dev golden:** Either leaves two pre-approved NY intern postings stale in `excluded.json` or violates the `dev`/`heldout` SHA uniqueness boundary by duplicating sealed `golden_024.json`.

### Choice

Option 1 — unpark `golden_055` and `golden_056` cleanly in one atomic PR alongside the 5 unique `HIR-816` `dev` goldens (`9 <= 10` non-test source files; zero `heldout` goldens, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` touched).

### Why & Key Rulings

All 7 postings are formatted with `app.extract.extraction_input(title, description_text)` for `job_description`, hashed with `sha256(description_text)` for `source_sha256` (matching `scripts/new_goldens.py`), marked `split: "dev"`, `groups_reviewed: true`, and `seniority_reviewed: false` / `production_reviewed: false` / `attrs_reviewed: false` (keeping them eligible for human spot-checks per `evals/LABELING.md`, matching `golden_152`–`155`), and labeled strictly against `evals/LABELING.md` and `taxonomy/skills.json` v23 (319 skills):

#### Unparked `HIR-241` NY Intern Goldens (removed from `evals/goldens/excluded.json`)

- **`golden_055` (job `564`, Ramp — `Applied Scientist Intern`, `source_sha256=26894eeb294503525996df6fd4f4884e5a34ce0425afdf3e3478e7e171436b65`):**
  - `seniority: "intern"` (`stated`, `"Applied Scientist Intern"`, `HIR-241`); `degree: null` (`"currently pursuing a degree"`, `HIR-571` current student rule); `german: null`; `production: null` (`"Production ML Mindset"` is a knowledge/code-quality bar only, `HIR-572`).
  - **26 skills** with 3 contiguous alternative groups: group 1 (`numpy`, `pandas`, `pytorch`, `scikit-learn`), group 2 (`amazon-redshift`, `bigquery`, `clickhouse`, `snowflake`), group 3 (`airflow`, `dagster`, `metaflow`, `prefect`, all `nice_to_have`). `llms` and `agents` are `required` under `HIR-349` Option 2 (`"Strong Interest or Experience with AI: curiosity and drive to integrate cutting edge LLMs and agents"` under `WHAT YOU NEED`). `ai-ml` is `nice_to_have` from `"applying AI/ML"` under `NICE TO HAVES` (bare `"AI"` excluded per `HIR-87`). `WHAT YOU'LL DO` mentions (`causal-inference`, `deep-learning`, `feature-engineering`, `monitoring`) are responsibilities only and excluded.
- **`golden_056` (job `542`, Point72 — `Machine Learning Researcher - Intern`, `source_sha256=fb2201a9406383c71cdc8cb3cd63511e02fa04d55d09d6e355eb7f2bbcc5af8c`):**
  - `seniority: "intern"` (`stated`, `"Machine Learning Researcher - Intern"`, `HIR-241`); `degree: null` (`"Students enrolled in a PhD program"`, `HIR-571`); `german: null`; `production: null`.
  - **2 skills** (`python`, `r-lang`, both `required`, `alternative_group: 1`; `"DESIRABLE CANDIDATES"` stays `required` per `HIR-375`; Matlab is not in taxonomy v23; ML/NLP/CV/testing/evaluation appear only in `JOB DESCRIPTION` responsibilities or degree fields).

#### New `HIR-816` German-Text / English-Asked (or No-Language) `dev` Goldens (`HIR-535`)

- **`golden_156` (job `2240`, Vestas — `AI Innovation Engineer NCE`, `source_sha256=09864f4a750376388c14ee2bb93847da9d6f9406c401fdca04f4b346d9618599`):**
  - Written in German, asks only `"Fließende Englischkenntnisse in Wort und Schrift"` → `german: null` (`HIR-535`).
  - `seniority: "mid"` (`inferred`, `"Etwa 2–5 Jahre Erfahrung"`, midpoint 3.5 per `HIR-634`); `degree: "bachelor"` (`required`, `degree_or_equivalent: false`); `production: null`.
  - **3 skills** (`apis`, `testing`, `workflow-automation`, all `required`). Bare `"Künstliche Intelligenz"` / `"KI-gestützte Lösungen"` excluded from `ai-ml` per `HIR-87`.
- **`golden_157` (job `3990`, CARIAD SE — `(Senior) AI System & Agent Architect (w/m/d)`, `source_sha256=5b0c86cd8c1a398e173a8ae8633d8f2a0d020aea1014e896a9541056cad5d43e`):**
  - Written in German, asks only `"Sehr gute Englischkenntnisse"` → `german: null` (`HIR-535`).
  - `seniority: "senior"` (`stated`, `"(Senior) AI System & Agent Architect (w/m/d)"`); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: "required"` (`stated`, `"Konzeption und Implementierung produktiver LLM-Anwendungen und agentenbasierter KI-Systeme"`, `HIR-572`).
  - **22 skills**, including `alternative_group: 1` (`langgraph`, `semantic-kernel`, both `required`). `azure` and `databricks` are `nice_to_have` via `"idealerweise Microsoft Azure und Databricks"` (joined by `"und"`, no alternative group).
- **`golden_158` (job `4153`, SIXT — `(Senior) AI Engineer Pricing & Yield Manager (m/w/d)`, `source_sha256=e2fd740c8cb3b7f712d5323c5191a85abaafeeac03621ac49d9570e3ba7c9a72`):**
  - Written in German, asks only `"fließende Englischkenntnisse in Wort und Schrift"` → `german: null` (`HIR-535`).
  - `seniority: "senior"` (`stated`, `"Senior Pricing & Yield Manager (m/w/d)"`); `degree: "bachelor"` (`required`, `degree_or_equivalent: true`); `production: null` (production phrases sit only in intro/`YOURS TO OWN` responsibilities).
  - **0 skills** (`expected: []`; `"Vibecoding"` is not in taxonomy v23, and `"Forecasting-Modelle"` appears only in responsibilities).
- **`golden_159` (job `4155`, primaholding GmbH — `Leiter KI-Transformation und Softwareentwicklung (m/w/d) - Head of AI Transformation & Engineering`, `source_sha256=5e9d8b2c067a5717de465325acc8228960ac27d97da43271d8c25d4edb6a0d28`):**
  - Written in German, asks no spoken language → `german: null` (`HIR-535`).
  - `seniority: "senior"` (`stated`, `"Head of AI Transformation & Engineering"`); `degree: "bachelor"` (`nice_to_have`, `degree_or_equivalent: true`); `production: null` (`"produktiven Einsatz von KI-Coding-Assistenten"` is tool usage and `"Sie verstehen ... Produktionsumgebungen"` is knowledge only, `HIR-572`).
  - **6 skills** (`ai-developer-tooling`, `apis`, `ci-cd`, `git`, `testing` `required`; `codex` `nice_to_have` as a single example `"agentischen Entwicklungswerkzeugen wie Codex"` per `HIR-507`).
- **`golden_160` (job `2852`, Capgemini Invent — `(Senior) Manager AI Systems & Platform Architecture/Developer (w/m/d)`, `source_sha256=7645ef45f2362880a8eca3f67fc238af053e669d2afa021e2167362db016ad9d`):**
  - Written in German, asks no spoken language → `german: null` (`HIR-535`).
  - `seniority: "senior"` (`stated`, `"(Senior) Manager AI Systems & Platform Architecture/Developer (w/m/d)"`); `degree: "bachelor"` (`required`, `degree_or_equivalent: false`, lowest level named per `HIR-245` with optional Promotion omitted); `production: "required"` (`stated`, `"nachweisliche Umsetzung produktionsreifer KI-Systeme von der Konzeption bis zum Betrieb, einschließlich erfolgreicher Produktivsetzung über die Prototypenphase hinaus"`, `HIR-572`).
  - **17 skills** with 2 contiguous alternative groups: group 1 (`llmops`, `mlops`, `"LLMOps/MLOps"` per `HIR-390`) and group 2 (`aws`, `azure`, `gcp`). `"als AI/ML Engineer"` is a job title (Adjudication Rule 2) and `"Promotion im Bereich AI oder Machine Learning"` is a degree field → no `ai-ml` or `machine-learning`.

#### Skipped Candidate (Sealed `heldout` Deduplication)

- **Job `135`** (`(Junior) Machine Learning Engineer (all genders)`, `source_sha256=5d864fbb60b54e57c979bbcd9d188af751f5f9fecfbbf794248e4ff3e1198f14`) was intentionally **skipped** because its `source_sha256` already exists as sealed `heldout` [`evals/goldens/golden_024.json`](../evals/goldens/golden_024.json). No `heldout` file was read for labeling or modified, and `tests/test_new_goldens.py` locks in that job `135`'s SHA remains exclusively in `golden_024.json`.

### Blast radius & cost

- **Files changed (9 non-test source files + 1 test file):**
  - `evals/goldens/excluded.json` (removes ONLY `golden_055` and `golden_056`; keeps `golden_039` and `golden_048` intact)
  - `evals/goldens/golden_055.json`, `evals/goldens/golden_056.json` (`dev` split)
  - `evals/goldens/golden_156.json`–`golden_160.json` (`dev` split)
  - `decisions/2026-12-29-hir-816-intern-and-german-dev-goldens.md`
  - `tests/test_new_goldens.py`
- **Merge gate note:** All 7 new `golden_*.json` files are council-clearable `dev` goldens under `HIR-1322`. Editing `evals/goldens/excluded.json` remains in `SCORE_PATHS` outside `_is_dev_golden` (so `merge_reviewed.py` flags `excluded.json` for Chandler unless cleared), keeping the unparking of `golden_055` and `golden_056` atomic as pre-approved by Chandler.
- **Existing eval baselines:** Adding 7 new `dev` goldens expands the `dev` split from 78 to 85 without modifying any existing golden, so `tests/test_eval_noise.py` continues to pass (`25/25`) against the committed baseline pair.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
