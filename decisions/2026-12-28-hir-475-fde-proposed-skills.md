## 2026-12-28 — Forward Deployed Engineer proposed-skills triage (taxonomy v18, HIR-475)

### Options

1. **Add 17 verified technical skills and record turn-down reasons for the remaining 13:** Review the top 30 pending `proposed_skill` labels across `571` Forward Deployed Engineer jobs from the live DB audit (`repair.yml` run `52270343298`), adding only concrete, unambiguous technologies, tools, or technical practices meeting the 3-job bar (`DECISIONS 2026-10-20`).
2. **Add all 30 labels blindly:** Pollutes the chart with duplicates (`datadog`), generic umbrellas (`databases`, `ai apis`), consumer products (`chatgpt`), and CS curriculum terms (`data structures and algorithms`).
3. **Leave the FDE queue untouched:** Keeps high-frequency FDE technologies (`azure openai` 11 jobs, `webhooks` 9 jobs, `claude agent sdk` 8 jobs, `salesforce` 7 jobs, `servicenow` 6 jobs) off the chart.

### Choice

Option 1 — bump `taxonomy/skills.json` from `version` 17 → 18 and add the **17** verified technical skills below (all `reviewed: true`, zero ID/alias collisions, recorded in `tests/fixtures/skill_ids.json` and `taxonomy/added.json`).

#### Added (17 skills)

| ID | Display | Aliases | Parents | FDE jobs (`52270343298`) |
| --- | --- | --- | --- | --- |
| `ai-governance` | AI Governance | `[]` | `["data-privacy-and-security"]` | 4 |
| `azure-bicep` | Azure Bicep | `["bicep"]` | `["azure", "infrastructure-as-code"]` | 3 |
| `azure-openai` | Azure OpenAI | `["azure openai service"]` | `["azure", "openai-api"]` | 11 |
| `azure-synapse-analytics` | Azure Synapse Analytics | `["azure synapse"]` | `["azure", "data-warehousing"]` | 3 |
| `claude-agent-sdk` | Claude Agent SDK | `["claude agents sdk"]` | `["agents"]` | 8 |
| `clickhouse` | ClickHouse | `[]` | `["sql"]` | 3 |
| `data-governance` | Data Governance | `[]` | `["data-privacy-and-security"]` | 7 |
| `delta-lake` | Delta Lake | `[]` | `["data-engineering"]` | 3 |
| `expressjs` | Express.js | `[]` | `["node-js", "apis"]` | 3 |
| `lora` | LoRA | `["qlora", "low-rank adaptation"]` | `["fine-tuning"]` | 4 |
| `opc-ua` | OPC UA | `["opcua"]` | `[]` | 4 |
| `openai-agents-sdk` | OpenAI Agents SDK | `["openai agent sdk"]` | `["agents"]` | 4 |
| `salesforce` | Salesforce | `[]` | `[]` | 7 |
| `servicenow` | ServiceNow | `[]` | `[]` | 6 |
| `structured-outputs` | Structured Outputs | `["structured output", "json mode"]` | `["llms"]` | 7 |
| `webhooks` | Webhooks | `["webhook"]` | `["apis"]` | 9 |
| `windsurf` | Windsurf | `[]` | `["ai-developer-tooling"]` | 4 |

Note: `expressjs` uses display `"Express.js"` and empty aliases so bare `"express"` does not collide with the English verb (e.g. `golden_054`).

#### Turned down / deferred (13 labels)

| Label | FDE jobs | Reason |
| --- | --- | --- |
| `datadog` | 7 | Already added in taxonomy v17 (`HIR-131`, PR #1229). |
| `llama` | 4 | Single open-weights model family; excluded rather than tracking individual base models. |
| `responsible ai` | 4 | Broad ethics/policy umbrella rather than a concrete technical tool or practice. |
| `spec-driven development` | 4 | Emerging methodology buzzword without stable skill-list definition. |
| `ai apis` | 3 | Redundant umbrella already covered by `llms` + `apis`. |
| `aws cdk` | 3 | Bare 3-job count with existing dev-golden mention (`golden_076`); deferred to a golden-aware batch. |
| `copilot studio` | 3 | Bare 3-job count with existing dev-golden mention (`golden_133`); deferred to a golden-aware batch. |
| `bpmn` | 3 | Non-core business-process modeling notation. |
| `cad` | 3 | Non-core mechanical/industrial CAD software category. |
| `chatgpt` | 3 | Consumer product rather than an engineering skill. |
| `data structures and algorithms` | 3 | Generic CS curriculum topic, not a tracked tool/framework/practice. |
| `databases` | 3 | Overly generic umbrella already represented by specific database skills and `sql`. |
| `ethercat` | 3 | Niche industrial PLC fieldbus protocol. |

### Why

Forward Deployed Engineer postings (`571` live jobs) concentrate on enterprise integration platforms (`salesforce`, `servicenow`, `webhooks`), managed cloud AI/data stacks (`azure-openai`, `azure-synapse-analytics`, `azure-bicep`, `clickhouse`, `delta-lake`), agent SDKs and structured generation (`claude-agent-sdk`, `openai-agents-sdk`, `structured-outputs`), AI coding tools (`windsurf`), governance (`ai-governance`, `data-governance`), fine-tuning techniques (`lora`), web APIs (`expressjs`), and industrial telemetry (`opc-ua`). Filtering out the 13 ambiguous, redundant, or non-core items keeps the taxonomy sharp and preserves the 3-job quality bar.

### Blast radius & cost

- **Files changed:** `taxonomy/skills.json` (v17 → v18), `taxonomy/added.json`, `tests/fixtures/skill_ids.json`, `tests/test_taxonomy.py`, and this decision record.
- **Dev eval:** Automated via `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched weekly/end-of-wave under Rule 3 (`€3.41` for `4,033` open jobs measured on `2026-12-27`, `repair.yml` run `52169118209`; `3,845` re-read on `2026-12-28`, `batched-reread.yml` run `52266872242`).

### How to revert

Run `git revert <merge-sha>` on `main`.
