## 2026-12-27 — Production wording: shipped, not just notebooks, and im produktiven Einsatz (HIR-572)

Updated `app/extract.py` (`PRINCIPLES` production rule) and added a `## Production` section to `evals/LABELING.md` so these explicit requirements-list phrasings count as `production = required`:

- `"you've shipped analytics or models into production, not just notebooks"` (e.g. `#2970`, plus `#3094` `"ship models… put it into production"` and `#3096` `"write production code, ship models"` / `"production-grade Python"`)
- German `"im produktiven Einsatz"` in a requirements list, including past work such as `"Prompts… im produktiven Einsatz verbessert"` (`#2806`, `#2953`)

Reverse cases remain `null` and are documented in `evals/LABELING.md`: duties/responsibilities only (e.g. `#1999` `"sichere, skalierbare Systeme bereitstellen"`), building a product without production wording (e.g. `#3443` `"hands-on building the product… Python, RAG, and agentic workflows"`), code-quality-only bars (`"write production-grade code"`), and knowledge-only bars (`"familiar with MLOps"`).

Because this edits `app/extract.py` and `evals/LABELING.md` (`SCORE_PATHS`), the PR stays held under `needs-chandler` for post-eval review before merge, and live re-reads of `#2970`, `#2806`, and `#2953` run in the weekly Sunday Rule 3 batched re-read (€10 cap).
