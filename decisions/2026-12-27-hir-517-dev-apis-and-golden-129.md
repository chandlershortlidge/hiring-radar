## 2026-12-27 — Relabel dev `apis` criteria and `golden_129.json` summary skills (HIR-517, HIR-994)

Strictly **dev-split** golden relabels only (zero held-out goldens touched, zero `app/extract.py` or `taxonomy/` changes):

- **HIR-517** (`HIR-87` rule 3 — consuming or calling a model's API is not `apis`): audited all 20 dev `apis` criteria. Removed `apis` from 12 dev goldens where the quote is consuming/integrating outside APIs, discussing APIs, or calling LLM/model APIs (`002`, `003`, `004`, `007`, `008`, `011`, `051`, `063`, `069`, `092`, `122`, `127`; all LLM-API postings already carry `llms`). Kept 8 dev goldens that build/design APIs or are ambiguous (`006`, `018`, `067`, `068`, `075`, `076`, `126`, `151`).
- **HIR-994** (approved 2026-12-23): updated dev `evals/goldens/golden_129.json` (short job-board summary) from `[]` to four `nice_to_have` skills verbatim from the JD: `docker`, `kubernetes`, `llms`, `observability`.
