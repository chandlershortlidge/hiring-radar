## 2026-12-28 — Degree fields are not standalone skills; bare infrastructure "orchestration" is not `llm-orchestration` (HIR-148)

### Options

1. **Tighten rules 2 and 3 in `app/extract.py`:** Explicitly state that academic fields inside a degree requirement (`"Master's or PhD in machine learning, computer science, statistics, or related fields"`) are part of the degree rather than standalone skills, and that bare `"orchestration"` / `"workflow orchestration"` in an infrastructure or data-pipeline list (`"Distributed systems, model serving, orchestration"`) is not `llm-orchestration` unless the context is LLM or agent orchestration.
2. **Leave prompt unchanged:** Continue absorbing false-positive `statistics` and `llm-orchestration` mentions from degree clauses and infrastructure lists.

### Choice

Option 1 — tighten rules 2 and 3 in `app/extract.py`.

For the third case noted on `HIR-148` (`"design and evaluate experiments"` → `a-b-testing` on job 553): do not add a special inference rule for `a-b-testing`. Rule 3 already requires reporting a skill only when the text names it (or clearly means that skill); inferring `a-b-testing` from general experimentation phrasing is too broad across ML/research postings.

### Why

New York's launch classification (`HIR-139`) found only two clear extractor mistakes out of 35 unagreed extras, both caused by mapping a word without checking its surrounding clause:
- `llm-orchestration` mapped from `"Distributed systems, model serving, orchestration, or high-throughput research infrastructure"` (job 550) and `"workflow orchestration"` (`golden_063`).
- `statistics` mapped solely from `"Master's or PhD in machine learning, computer science, statistics, or related fields"` (job 545).

### Blast radius & cost

- **Files changed:** `app/extract.py`, `tests/test_extract.py`, and this decision record.
- **Dev eval:** Measured by automated `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched weekly/end-of-wave under Rule 3 (`€3.41` for `4,033` open jobs measured on `2026-12-27`, `repair.yml` run `52169118209`).

### How to revert

Run `git revert <merge-sha>` on `main`.
