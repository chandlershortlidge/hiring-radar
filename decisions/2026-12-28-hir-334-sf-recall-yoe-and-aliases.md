## 2026-12-28 — San Francisco recall: Rule 2 YoE-skill clarification and taxonomy v19 aliases (HIR-334)

### Context

On the taxonomy v18 dev eval baseline, recall on San Francisco postings trailed non-SF postings by nearly ten points (`0.848` SF vs `0.947` non-SF; 52 SF false negatives). Error analysis showed that **39 of the 52 SF false negatives** stem from two narrow gaps:

1. **Skills embedded inside years-of-experience clauses:** Rule 2 excluded "years of experience" right next to excluding academic fields inside a degree clause, causing the extractor to skip technical skills named directly inside YoE requirements (e.g. `"4+ years of software engineering, machine learning, or applied AI experience"`, `"7+ years of data science experience"`).
2. **Unlisted phrasings of five existing skills:** SF postings frequently use idiomatic phrasings (`"interpretability"`, `"ml infrastructure"`, `"retrieval systems"`, `"developing ml models"`, `"deploying llm systems"`, `"productionizing models"`, etc.) that clearly name existing skills under `evals/LABELING.md` ("A skill described in other words", HIR-384) but were not yet aliases in `taxonomy/skills.json`.

### Choice

1. **Prompt clarification (`app/extract.py`, Rule 2):** Add two sentences directly after the degree-clause sentence stating that technical skills named inside a years-of-experience requirement are still skills — report each skill named there — while keeping the year count itself and job titles (`"3+ years as a software engineer"`) excluded, matching `evals/LABELING.md`.
2. **Taxonomy alias update (`taxonomy/skills.json`, v18 → v19):** Add **12 verified aliases** across **5 existing skills** with zero new skill IDs and zero case-insensitive collisions across all 273 skills:
   - `explainable-ai`: `"interpretability"`
   - `ai-infrastructure`: `"ml infrastructure"`
   - `rag`: `"retrieval systems"`
   - `model-development`: `"developing ml models"`, `"developing ai/ml models"`, `"developing machine learning models"`
   - `ai-deployment`: `"deploying ai/ml models"`, `"deploying ml systems"`, `"deploying llm systems"`, `"deploying agent systems"`, `"integrating models into production"`, `"productionizing models"`

### Intentionally excluded aliases

- **Bare `"memory"`** (considered for `agent-state-management`): Too broad — collides with systems/RAM/GPU memory references in non-agent postings and creates dev false positives. Agent-scoped aliases (`"agent memory systems"`, `"memory systems"`) remain sufficient.
- **`"technical architectures"`** (considered for `software-architecture`): Too generic — appears in broad leadership/solutioning prose outside software architecture requirements and introduces dev false positives.

### Blast radius & revert

- **Files changed:** `app/extract.py` (Rule 2 only), `taxonomy/skills.json` (v18 → v19, aliases only; no changes to `taxonomy/added.json` or `tests/fixtures/skill_ids.json`), `tests/test_extract.py`, `tests/test_taxonomy.py`, and this decision record.
- **Revert:** `git revert <merge-sha>` on `main`.
