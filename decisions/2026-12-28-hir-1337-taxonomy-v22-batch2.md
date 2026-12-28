## 2026-12-28 — Taxonomy v22 Batch 2: add vision-language-models, multimodal-models, and ocr + dev golden updates (HIR-1337)

### Options

1. **Add all 3 high-demand multimodal & OCR skills (`version` 21 → 22, `304 → 307` skills) and update all 3 matching `dev` goldens in lockstep in a single council-eligible PR (`<= 10` non-test source files):** Promote `vision-language-models` (34 jobs / 21 open), `multimodal-models` (28 jobs / 16 open), and `ocr` (24 jobs / 16 open) from the Global Top-40 & city-audit proposed-skills backlog (`repair.yml` run `52317174651`, `scripts/audit_cities_de.py`), enforce strict alias guardrails (tight aliases only for `multimodal-models` — never bare `"multimodal"` or `"multi-modal"`), and update all 3 qualifying `dev` goldens (`golden_067`, `golden_081`, `golden_084`) strictly under `evals/LABELING.md` without touching any `heldout` golden.
2. **Add the 3 skills without updating the matching `dev` goldens:** Immediately creates unlabelled false positives on `golden_067`, `golden_081`, and `golden_084` (where Haiku already proposes `Vision-Language Models`) and risks breaching `F1_FLOOR = 0.930`.
3. **Leave the 3 skills deferred:** Keeps three high-demand, concrete engineering skills (`vision-language-models`, `multimodal-models`, `ocr`) off the chart.

### Choice

Option 1 — bump `taxonomy/skills.json` from `version` 21 → 22 (`304 → 307` skills), record all 3 IDs in `taxonomy/added.json` and `tests/fixtures/skill_ids.json`, and update the 3 qualifying `dev` goldens (`6` non-test source files total, strictly `<= 10`).

#### (a) Added skills (3 skills, audit source: `repair.yml` run `52317174651`)

| ID | Display | Aliases | Parents | Audit jobs (open) | Matching `dev` goldens |
| --- | --- | --- | --- | ---: | --- |
| `multimodal-models` | Multimodal Models | `["multimodal ai", "multimodal ai systems", "multimodal llms", "multimodal llm", "multimodal machine learning", "multimodal model", "multi-modal models", "multi-modal ai"]` | `["deep-learning"]` | 28 (16 open) | `golden_084` |
| `ocr` | OCR | `["optical character recognition"]` | `["computer-vision"]` | 24 (16 open) | none (0; see `golden_123` audit below) |
| `vision-language-models` | Vision-Language Models | `["vlm", "vlms", "vision language models", "vision-language model", "vision language model"]` | `["computer-vision", "llms"]` | 34 (21 open) | `golden_067`, `golden_081` |

#### (b) Alias guardrails & parent choices

- **`multimodal-models`**: tight phrase aliases only — explicitly omits bare `"multimodal"` and `"multi-modal"` so it never false-positives on research paper titles (such as `"Multimodal Neurons"` in `golden_087`) or domain-specific physics/sensor fusion phrases (such as `"multi-modal data fusion"` in `golden_155`). Parent `["deep-learning"]` matches sibling `diffusion-models` and `vision-language-action-models`.
- **`ocr`**: display `"OCR"` (`>= 3` chars) with alias `["optical character recognition"]` and parent `["computer-vision"]` (transitive ancestors: `{"computer-vision", "deep-learning"}`). Note `document-processing` does not exist as a taxonomy ID (`structured-data-extraction` has 0 children and `docling` is root-level).
- **`vision-language-models`**: aliases `["vlm", "vlms", "vision language models", "vision-language model", "vision language model"]` and parents `["computer-vision", "llms"]` (transitive ancestors: `{"computer-vision", "deep-learning", "llms"}`).
- All aliases are lowercase, trimmed, `>= 3` characters (matching `web/src/cvSkills.js` `MIN_PHRASE = 3`), with zero ID/display/alias collisions across all 307 skills.

#### (c) Dev golden audit & updates (3 `split: "dev"` goldens updated; 0 `heldout` goldens touched)

A full scan across all 78 `split: "dev"` goldens matched 6 postings (`golden_067`, `golden_081`, `golden_084`, `golden_087`, `golden_123`, `golden_155`). Every candidate was audited strictly against `evals/LABELING.md`:

**Updated (`3` dev goldens):**

1. **`evals/goldens/golden_067.json`** (`groups_reviewed: true`):
   - Added `vision-language-models` (`required`, `alternative_group: 1`, `raw_text`: `"deploying or optimizing LLM, VLM"`), grouped `llms` into `alternative_group: 1`, and renumbered the 7 inference-stack skills (`kserve`, `nvidia-dynamo`, `ray-serve`, `sglang`, `tensorrt`, `triton-inference-server`, `vllm`) from `alternative_group: 1 → 2` so groups remain 1-indexed in document order.
   - Basis: under `Required Qualifications`, bullet 2 reads `"Hands-on experience deploying or optimizing LLM, VLM, or high-throughput transformer inference systems."` — an `"X, Y, or Z"` alternative ask (`evals/LABELING.md`). Neither `llms` nor `vision-language-models` is asked standalone elsewhere in qualifications or a tech-stack section (`What You Will Do` is responsibilities, and the job title is not a requirement).
2. **`evals/goldens/golden_081.json`** (`groups_reviewed: true`):
   - Added `vision-language-models` (`required`, `alternative_group: 2`, `raw_text`: `"Vision-Language Models (VLMs)"`): under `We’re excited about you because…` → `Deep expertise in at least one of the following areas:` → `Large Language Models (LLMs) or Vision-Language Models (VLMs)`, joining existing `alternative_group: 2` (`llms`, `reinforcement-learning`). The `required` mention overrides the later optional bullet `"Hands-on experience with LLMs or VLMs is a strong plus."`
   - **Omitted `multimodal-models`**: `"multimodal AI"` appears only in `About the Role` (responsibilities) and `You're excited about this opportunity because...` (role-pitch blurb: `"You're excited to work across a diverse set of ML techniques—from neural networks and optimization to multimodal AI."`), never in `We’re excited about you because…` (qualifications) or a tech-stack section. All 18 existing criteria in `golden_081` come strictly from `We’re excited about you because…` (omitting responsibilities/pitch mentions like `feature engineering`, `online experiments`, and `neural networks`), per `evals/LABELING.md` (and worked case `golden_037`).
3. **`evals/goldens/golden_084.json`** (`groups_reviewed: true`):
   - Added `multimodal-models` (`nice_to_have`, `raw_text`: `"multimodal AI systems"`): from `"- Familiarity with multimodal AI systems and frontier foundation models."` under `Preferred Qualifications` → `Applied AI` (Rule 1 optional section heading → `nice_to_have`; joined with `"and"`, so ungrouped; existing groups 1–5 unchanged).

**Audited & intentionally NOT updated (`3` dev goldens):**

- **`evals/goldens/golden_123.json`**: `"- Du konzipierst und entwickelst maßgeschneiderte Lösungen unter Einsatz von LLMs, OCR-Technologien und Automatisierung."` sits strictly under `DEINE Rolle` (responsibilities), never in `DEINE Skills` (requirements) or a tech-stack section. Under `evals/LABELING.md` ("A technology that appears only in the responsibilities or the company description is not labeled unless the candidate is also asked for it" and Adjudication Rule 5), responsibilities-only tools are omitted — matching all 20 existing criteria in `golden_123` (all drawn exclusively from `DEINE Skills`, omitting `DEINE Rolle`-only mentions like `Automatisierung` and `visuell auf`).
- **`evals/goldens/golden_087.json`**: `"Multimodal Neurons"` appears only in the company description (`How we're different` suggested reading list of prior research papers), not a candidate qualification or tech-stack entry, and is a mechanistic-interpretability paper title rather than `multimodal-models`.
- **`evals/goldens/golden_155.json`**: `"Experience with multi-modal data fusion and high-flux particle tracking"` refers to particle-physics / muon-tomography multi-sensor data fusion, not `multimodal-models` AI/ML modeling — the same domain-sense boundary already documented on `golden_155` for `"ASR"` (tomography reconstruction, not `speech-recognition`) under `evals/LABELING.md` / HIR-541.

### Why

These 3 skills are among the highest-demand, unambiguous concrete technical skills in the Global Top-40 & 8-city audit (`repair.yml` run `52317174651`) that remained deferred from v21. Landing them together with the 3 lockstep `dev` golden updates expands taxonomy coverage (`304 → 307` skills) while keeping the PR strictly within the `<= 10` non-test source file scope cap (`6` non-test files), preserving strict `evals/LABELING.md` discipline, and protecting `F1_FLOOR = 0.930`.

### Blast radius & cost

- **Non-test source files changed (6):** `taxonomy/skills.json` (v21 → v22), `taxonomy/added.json`, `evals/goldens/golden_067.json`, `evals/goldens/golden_081.json`, `evals/goldens/golden_084.json`, and this decision record.
- **Test files changed (3):** `tests/fixtures/skill_ids.json`, `tests/test_taxonomy.py`, `tests/test_new_goldens.py`.
- **Held-out goldens touched:** 0.
- **Dev eval:** Automated via `eval-run.yml` (`~€0.40`).
- **Live re-read:** Batched under Rule 3 (targeted re-read applies only to postings naming the new skills).

### How to revert

Run `git revert <merge-sha>` on `main`.
