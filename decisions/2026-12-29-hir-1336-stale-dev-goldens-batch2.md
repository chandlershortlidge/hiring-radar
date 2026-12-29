## 2026-12-29 — Fix stale dev golden labels batch 2 (golden_020–golden_127) (HIR-1336)

### Options

1. **Apply all 11 confirmed stale-label additions and 3 mandatory companion consistency edits across 9 `dev` goldens (`golden_020`–`golden_127`) in a single council-eligible PR (`10 <= 10` non-test source files, `0` heldout files):** Cleans up stale answer-key omissions surfaced by the `HIR-1336` `--extras-judge` dev audit while enforcing full `evals/LABELING.md` consistency on every edited golden (`alternative_group` contiguity, parent-skill exclusion, and `HIR-507` multi-option requirement rules).
2. **Add only the 11 missing labels without the 3 companion consistency edits:** Leaves `golden_074` with an ungrouped `n8n` beside grouped `azure-ai-foundry`, leaves `golden_075` violating `evals/LABELING.md` lines 41–45 with stale parent `openai-api` quoting `"Azure OpenAI"`, and leaves `golden_077` violating `HIR-507` line 249 with `business-intelligence` still `nice_to_have` despite two taxonomy-ID options.
3. **Leave the stale dev labels untouched:** Keeps 11 valid extractor predictions mis-scored as false positives on the dev split, masking genuine extractor regressions and dragging dev F1 below true accuracy.

### Choice

Option 1 — update the 9 `split: "dev"` goldens (`golden_020`, `golden_063`, `golden_067`, `golden_070`, `golden_072`, `golden_074`, `golden_075`, `golden_077`, `golden_127`), add this decision record (`10 <= 10` non-test source files total), and add isolated regression tests in `tests/test_hir1336_stale_goldens_b2.py` (leaving `tests/test_new_goldens.py` untouched so Batch 1 and Batch 2 do not collide). Zero `heldout` goldens, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` are touched.

### Why & Per-Golden Rulings (`evals/LABELING.md`)

All 11 additions and 3 companion edits were verified against the verbatim `job_description` text, `taxonomy/skills.json`, and `evals/LABELING.md`:

1. **`evals/goldens/golden_020.json` (`dev`):**
   - **ADD** `machine-learning` (`required`, `raw_text: "ML libraries"`).
   - **Basis:** Under `Your Profile`, bullet 3 reads `"You have basic knowledge of ML libraries (e.g., scikit-learn) and are eager to dive deep into LangChain, LLM orchestration, and vector databases."` Per `evals/LABELING.md` Rule 1 (requirements heading → `required`), Rule 3 lines 143–146 (appetite `"eager to dive deep into"` governs only the trailing clause), and `HIR-507` lines 243–248 (the broad skill named by the ask keeps `required`, while lone named example `scikit-learn` remains `nice_to_have`).

2. **`evals/goldens/golden_063.json` (`dev`):**
   - **ADD** `data-governance` (`nice_to_have`, `raw_text: "usage controls, data governance"`).
   - **Basis:** Under `NICE TO HAVE`, bullet 3 reads `"Familiarity with AI gateways, model routing, usage controls, data governance, or enterprise AI deployment."` Per `evals/LABELING.md` Rule 1 (optional section heading → `nice_to_have`) and Broad and specific skills lines 38–40 (explicitly named alongside `data-privacy-and-security` in `WHAT YOU'LL BRING`).

3. **`evals/goldens/golden_067.json` (`dev`, `groups_reviewed: true`):**
   - **ADD** `structured-outputs` (`nice_to_have`, `raw_text: "structured outputs"`).
   - **Basis:** Under `Preferred Qualifications`, bullet 3 reads `"Experience with agentic workloads, including tool calling, structured outputs, streaming APIs, high concurrency, and multi-step orchestration."` Per `evals/LABELING.md` Rule 1 (`Preferred Qualifications` → `nice_to_have`) and lines 232–234 (joined with `"and"`, so ungrouped — matching `agents`, `apis`, `llm-orchestration`, and `tool-calling` from the same bullet; existing groups `1..2` stay unchanged).

4. **`evals/goldens/golden_070.json` (`dev`):**
   - **ADD** `ai-deployment` (`required`, `raw_text: "deploying machine learning models"`).
   - **Basis:** Under `Qualifications`, bullet 3 reads `"Extensive experience with training and deploying machine learning models, particularly within the NLP/LLM domain."` Per `evals/LABELING.md` Rule 1 (`required`) and "A broad skill counts only when named" lines 65–66 ("AI deployment counts when the text names deploying, or bringing into production, an AI or ML system").

5. **`evals/goldens/golden_072.json` (`dev`, `groups_reviewed: true`):**
   - **ADD** `context-engineering` (`required`, `raw_text: "orchestration and context engineering"`).
   - **ADD** `datadog` (`nice_to_have`, `raw_text: "Datadog"`).
   - **ADD** `nestjs` (`nice_to_have`, `raw_text: "Nest.js"`).
   - **Basis:** Under `ABOUT YOU`, bullet 2 asks for `"real depth in orchestration and context engineering"` (Rule 1 → `required`; joined with `"and"`, ungrouped). Under `OUR TECH STACK`, `"Backend: Node.js, Nest.js"` and `"Observability: Datadog"` sit in the company tech-stack section (Rule 4 lines 156–177 → `nice_to_have`, matching existing `node-js`, `mysql`, `postgresql`, `kubernetes`, and `aws`).

6. **`evals/goldens/golden_074.json` (`dev`, `groups_reviewed: true`):**
   - **ADD** `azure-ai-foundry` (`nice_to_have`, `alternative_group: 4`, `raw_text: "n8n, Azure AI Foundry"`).
   - **COMPANION EDIT:** Update existing `n8n` (`nice_to_have`, `raw_text: "n8n"`) to `alternative_group: 4`.
   - **Basis:** Under `A plus for this role`, bullet 1 reads `"Familiarity with LLM frameworks (LangChain, LangGraph, or similar) and workflow automation tools (n8n, Azure AI Foundry, or similar)."` Per `evals/LABELING.md` Rule 1 (`nice_to_have`) and `alternative_group` lines 215–234: `azure-ai-foundry` and `n8n` form `alternative_group: 4` (contiguous `1..4` in document order, each with ≥2 members), while broad parent `workflow-automation` stays ungrouped (lines 232–234). Keeping `n8n`'s `raw_text` as `"n8n"` alongside `azure-ai-foundry`'s `"n8n, Azure AI Foundry"` matches Group 3 in the same sentence (`langchain`: `"LangChain"`, `langgraph`: `"LangChain, LangGraph"`).

7. **`evals/goldens/golden_075.json` (`dev`):**
   - **ADD** `azure-openai` (`nice_to_have`, `raw_text: "idealerweise erste praktische Erfahrung mit Azure OpenAI"`).
   - **COMPANION EDIT:** **REMOVE** stale parent `openai-api` (previously quoting `"idealerweise erste praktische Erfahrung mit Azure OpenAI"`).
   - **Basis:** Under `Das wünschen wir uns`, bullet 9 reads `"Interesse an KI-Anwendungen und idealerweise erste praktische Erfahrung mit Azure OpenAI, LLMs, RAG-Architekturen, Prompt Engineering oder agentischen Systemen"`. Inline optional marker `"idealerweise"` makes `azure-openai` `nice_to_have` (Rule 2). The posting never names standalone OpenAI API anywhere; once child skill `azure-openai` (parent `openai-api` in `taxonomy/skills.json`) is labeled, keeping `openai-api` on the `"Azure OpenAI"` quote directly violates `evals/LABELING.md` lines 41–45 ("Never add a broad or parent skill the text does not ask for... If the only phrase you can quote names the specific skill, the broad one is not asked for").

8. **`evals/goldens/golden_077.json` (`dev`):**
   - **ADD** `data-engineering` (`required`, `raw_text: "Data Engineering"`).
   - **COMPANION EDIT:** Promote existing `business-intelligence` from `nice_to_have` → `required`.
   - **Basis:** Under `Das bringst Du mit:`, bullet 1 reads `"Du hast einen starken technischen Hintergrund, beispielsweise aus der Datenanalyse, dem Data Engineering, Business Intelligence oder als Data Scientist..."`. After `HIR-516` removed `data-science` (role title), `business-intelligence` had been the lone taxonomy-ID example and therefore `nice_to_have`. Adding `data-engineering` brings the example list to two taxonomy-ID options (`business-intelligence`, `data-engineering`), so per `evals/LABELING.md` line 249 (`HIR-507`: "Two or more options with ids form a group as above and keep the ask's label"), both take the ask's `required` label. `groups_reviewed` remains unset on `golden_077`.

9. **`evals/goldens/golden_127.json` (`dev`):**
   - **ADD** `webhooks` (`nice_to_have`, `raw_text: "REST APIs, JSON oder Webhooks"`).
   - **Basis:** Under `Be our forward thinker`, bullet 3 reads `"hast Kenntnisse in Python, JavaScript oder TypeScript und Erfahrung mit REST APIs, JSON oder Webhooks"`. Because `HIR-517` removed consuming `apis` and `JSON` has no taxonomy ID, `webhooks` is the sole taxonomy-ID option in an `"X, Y oder Z"` alternative ask → `nice_to_have` per `evals/LABELING.md` lines 240–248 (`HIR-507`).

### Blast radius & cost

- **Non-test source files changed (10, strictly `<= 10`):** 9 `dev` goldens (`evals/goldens/golden_020.json`, `golden_063.json`, `golden_067.json`, `golden_070.json`, `golden_072.json`, `golden_074.json`, `golden_075.json`, `golden_077.json`, `golden_127.json`) plus this decision record.
- **Test files changed (1):** `tests/test_hir1336_stale_goldens_b2.py` (isolated; `tests/test_new_goldens.py` untouched).
- **Held-out goldens touched:** 0.
- **Council eligibility (`HIR-1322`):** Only verified `"split": "dev"` goldens under `SCORE_PATHS` plus this decision doc and an isolated test file; `always_hard == []`, `scope_creep_stops == []`.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
