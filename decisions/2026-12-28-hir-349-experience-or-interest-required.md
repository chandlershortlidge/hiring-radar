## 2026-12-28 — Experience-or-interest wording under a requirements heading is required (HIR-349)

### Options

1. **Drop the appetite rule:** everything under a requirements heading is `required`, regardless of inline appetite wording. Moves pure-wish skills ("eager to learn X", "interest in X") into `required` and would touch ~8 answer keys (~28 labels).
2. **Keep the appetite rule for pure appetite, and reclassify `"experience or (strong) interest / eagerness"` under a requirements heading as `required`:** lines asking *only* for interest, eagerness, curiosity, or readiness to learn stay `nice_to_have`; lines under a requirements heading that explicitly ask for experience **or** a strong interest/eagerness in a skill count as `required` because the posting demands one of the two and both name the skill.
3. **Keep `evals/LABELING.md` as written:** leaves Chandler's 2026-11-19 ruling on the Ramp internship (`"Strong Interest or Experience with AI"` under `"WHAT YOU NEED"`) out of step with the guide.

### Choice

Option 2 — authorized by Chandler on `HIR-349` (`approved` label + `## Authorized`, 2026-12-15).

### Why

- Preserves the `HIR-178` principle that pure wish wording (`"eager to dive deep into X"`, `"Interest in X"`, `"curious about X"`) is `nice_to_have`.
- Aligns `evals/LABELING.md` and the `dev` answer keys with Chandler's 2026-11-19 ruling (`HIR-349` / `HIR-374`): when a posting under a requirements heading asks for experience **or** a strong interest / eagerness in X, X is on the must-bring list in one form or the other.
- Keeps rules 1 and 2 intact: an inline optional marker on the same line (`"idealerweise"`, `"a plus"`) still overrides to `nice_to_have` (e.g. `golden_026`, `golden_075`), and an optional heading still makes items under it `nice_to_have` (e.g. `golden_138`).

### Updated `dev` goldens (4 keys, 13 labels: `nice_to_have` → `required`)

All 134 goldens in `evals/goldens/` were scanned. Only `split: "dev"` goldens are updated in this PR so the change stays 100% council-eligible under `HIR-1322`:

1. `evals/goldens/golden_020.json` (`dev`, ZDF Sparks): `llms` (`"initial experience or a very strong interest in designing algorithms and building Generative AI applications"` under `Your Profile`). Pure appetite items (`langchain`, `llm-orchestration`, `vector-databases` under `"are eager to dive deep into..."`) remain `nice_to_have`.
2. `evals/goldens/golden_065.json` (`dev`, ZDF Sparks): `llms` (same bullet under `Your Profile`). Pure appetite items (`langchain`, `llm-orchestration`, `vector-databases`) remain `nice_to_have`.
3. `evals/goldens/golden_068.json` (`dev`, NTT DATA): `llms`, `embeddings`, `llm-guardrails`, `prompt-engineering`, `rag`, `vector-databases` (`"Du hast Erfahrung oder großes Interesse an Generative AI und Large Language Models, beispielsweise in den Bereichen RAG, Embeddings, Vector Stores, Prompt Engineering und Guardrails"` under `Dein Skillset`; all 5 `beispielsweise` examples map to taxonomy IDs, so under `HIR-507` they take the ask's `required` label). `kubernetes` (`"idealerweise Kubernetes"`) stays `nice_to_have`.
4. `evals/goldens/golden_092.json` (`dev`, Brain Co.): `llms`, `prompt-engineering`, `agents`, `evaluation`, `ai-developer-tooling` (`"Have hands-on experience building with LLMs, or are eager to: prompting, agents, evals, or AI-assisted developer tooling."` under `YOU MIGHT BE A GREAT FIT IF YOU…`; quotes updated to the determining required line, winning over the `BONUS POINTS FOR` mentions of `agents` and `evaluation`).

### `heldout` goldens & prompt follow-up (NOT touched in this PR)

- **`evals/goldens/golden_046.json` (`heldout`, Deichmann):** under `Dein Profil:`, `"Begriffe wie OpenAPI, Model Context Protocol (MCP), Agenten-Frameworks oder Retrieval-Pipelines sind für Dich keine Fremdwörter oder Du hast großes Interesse, Dich strukturiert in diese Themen einzuarbeiten."` (`mcp`, `rag`, and `agents` via `Agenten-Frameworks` are currently `nice_to_have`). Untouched here per the sealed `heldout` rule (`HIR-1322`); requires a separate Chandler-reviewed held-out update.
- **Checked and unaffected `heldout` goldens:** `golden_026` (`"idealerweise erste Berührungspunkte ... oder großes Interesse"` stays `nice_to_have` via rule 2 `idealerweise`), `golden_138` (`"Vertrautheit mit Model Context Protocol (MCP) oder Bereitschaft..."` sits under `**KI & ML (Nice-to-have, aber Lernbereitschaft ist Pflicht):**` and stays `nice_to_have` via rule 1), and `golden_024` / `golden_108` / `golden_117` (pure appetite).
- **Extractor prompt (`app/extract.py`):** intentionally untouched in this PR (keeps `extractor_version` unchanged and avoids a live re-read). Updating `PRINCIPLES` rule 6 in `app/extract.py` to mirror this guide exception is a separate follow-up once the labeling rule is merged.

### Blast radius & cost

- **Files changed:** `evals/LABELING.md`, 4 `dev` goldens (`golden_020.json`, `golden_065.json`, `golden_068.json`, `golden_092.json`), `tests/test_new_goldens.py` (update `test_no_golden_quotes_appetite_wording_and_calls_it_required` to exempt experience-or-interest wording while still blocking pure appetite labeled `required`, plus a regression test), and this decision record.
- **Held-out goldens:** zero modified.
- **Extractor / taxonomy / live re-read:** none (`app/extract.py` and `taxonomy/skills.json` untouched; €0).

### How to revert

Run `git revert <merge-sha>` on `main`.
