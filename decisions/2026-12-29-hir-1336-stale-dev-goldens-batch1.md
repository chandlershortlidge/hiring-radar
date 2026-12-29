## 2026-12-29 — Fix stale dev golden labels batch 1 (golden_001–golden_019) (HIR-1336)

### Options

1. **Relabel the 9 confirmed stale `dev` goldens in Batch 1 (`golden_001`–`golden_019`, 13 confirmed stale-label ADDs) in a single council-eligible PR (`10 <= 10` non-test source files):** Add the 13 missing skills identified by the `HIR-1336` `--extras-judge` audit (skills added to `taxonomy/skills.json` after the earliest `dev` goldens were originally labeled, or missed explicit qualification mentions) strictly under `evals/LABELING.md`, keep every `expected` list sorted by `skill_id`, append a `relabeled` audit entry (`ticket: "HIR-1336"`, `date: "2026-12-29"`) to each updated golden, and leave `heldout` goldens, `app/extract.py`, and `taxonomy/skills.json` untouched.
2. **Batch all stale `dev` goldens across the full `dev` split into one PR:** Exceeds `SCOPE_MAX_SOURCE_FILES = 10` in `scripts/merge_reviewed.py`, triggering a scope-creep stop.
3. **Leave stale `dev` goldens un-updated:** Penalizes the extractor with false-positive deductions on genuinely requested taxonomy skills (`testing`, `tool-calling`, `aws-s3`, `context-engineering`, `chain-of-thought`, `ai-deployment`, `data-pipelines`, `agent-state-management`, `machine-learning`) and distorts the `dev` eval signal.

### Choice

Option 1 — update the 9 `split: "dev"` goldens (`golden_001`, `golden_003`, `golden_004`, `golden_005`, `golden_006`, `golden_008`, `golden_012`, `golden_017`, `golden_019`) with 13 confirmed ADDs (`10 <= 10` non-test source files: 9 `dev` goldens + this decision record, plus isolated tests in `tests/test_hir1336_stale_goldens_b1.py` so there is zero conflict with parallel Batch 2).

### Summary of 9 `dev` Goldens & 13 Confirmed ADDs

Every addition was audited against `evals/LABELING.md` and verified verbatim in `job_description` and present in `Taxonomy.load()` (`taxonomy/skills.json`):

| Golden | Added `skill_id` | `requirement` | Verbatim `raw_text` | `evals/LABELING.md` citation |
| --- | --- | --- | --- | --- |
| `golden_001` | `machine-learning` | `required` | `"with data and AI, machine learning, or software development"` | Rule 1 (under `Profile:`), "A broad skill counts only when named" (`HIR-87`: explicit `"machine learning"`), Adjudication Rule 1. Also sorted `expected` by `skill_id` (moving existing `devops` into alphabetical order). |
| `golden_003` | `aws-s3` | `nice_to_have` | `"AWS (Lambda, S3, ECS, and more)"` | Rule 4 (`HIR-389`: tool named only in `"Tech stack you will work with:"` under `Role Requirements` -> `nice_to_have`), matching sibling entries `amazon-ecs` and `aws-lambda` verbatim and ungrouped (`groups_reviewed: true` unchanged). |
| `golden_004` | `testing` | `required` | `"test automation"` | Rule 1 (under `Your Profile`), "What counts as a skill" (`"test automation"` is a taxonomy alias of `testing`), matching sibling `ci-cd` and `git` from the same bullet. |
| `golden_005` | `testing` | `required` | `"testing"` | Rule 1 (under `Your profile`), "What counts as a skill" (`"testing"` is a taxonomy alias of `testing`), matching conjunctive siblings `ci-cd` and `git` (`"version control, CI/CD, and testing"`). |
| `golden_006` | `ai-deployment` | `required` | `"deployment of AI applications"` | Rule 1 (under `This is what you bring with you`) & "A broad skill counts only when named" (`HIR-87`: `ai-deployment` counts when text explicitly names deploying an AI/ML system). |
| `golden_006` | `chain-of-thought` | `required` | `"Chain-of-Thought"` | Rule 1 (under `This is what you bring with you`) & `HIR-507` (3 mapped options in `"(e.g., ReAct, Tool Use, Chain-of-Thought)"` keep the ask's `required` label, matching existing `react-agent-pattern`). |
| `golden_006` | `tool-calling` | `required` | `"Tool Use"` | Rule 1 (under `This is what you bring with you`) & `HIR-507` (`"tool use"` is a taxonomy alias of `tool-calling`; 3 mapped options in `"(e.g., ReAct, Tool Use, Chain-of-Thought)"` stay `required`, matching existing `react-agent-pattern`). |
| `golden_008` | `testing` | `required` | `"comprehensive testing"` | Rule 1 (under `What we're looking for` -> `Must-haves`) & "One criterion per skill per JD" (the `required` Must-haves bullet wins over the later `"Genuine interest in testing"` appetite line, and `raw_text` quotes the determining mention). |
| `golden_012` | `context-engineering` | `required` | `"context engineering"` | Rule 1 (under `Become a part of our team if you`), explicit ask `"prompt and context engineering"` matching existing `prompt-engineering`. |
| `golden_012` | `testing` | `required` | `"testing practices"` | Rule 1 (under `Become a part of our team if you`), explicit ask `"solid debugging and testing practices"`. |
| `golden_017` | `data-pipelines` | `required` | `"data pipelines"` | Rule 1 (under `Required Skills and Qualifications:`), explicit ask `"Hands-on expertise with AWS cloud services for ML applications and data pipelines"`, matching existing `aws`. |
| `golden_019` | `agent-state-management` | `required` | `"state management"` | Rule 1 (under `What we're looking for` -> `Essential`), explicit agentic ask `"Hands-on experience building LLM-powered agents — planning loops, tool use, memory, state management"`, matching `agents` and `llms`. |
| `golden_019` | `tool-calling` | `required` | `"tool use"` | Rule 1 (under `What we're looking for` -> `Essential`), explicit alias `"tool use"` in `"Hands-on experience building LLM-powered agents — planning loops, tool use, memory, state management"`, matching `agents` and `llms`. |

### Why

During the `HIR-1336` `--extras-judge` audit of the `dev` split, early goldens (`golden_001`–`golden_019`) were found to be missing 13 clearly requested skills that were either introduced to `taxonomy/skills.json` after those goldens were first labeled (`aws-s3`, `testing`, `chain-of-thought`, `tool-calling`, `context-engineering`, `agent-state-management`, `data-pipelines`, `ai-deployment`) or omitted during initial labeling (`machine-learning` in `golden_001`). Fixing these 9 `dev` goldens brings the `dev` answer key back into alignment with `evals/LABELING.md` and `taxonomy/skills.json` without touching any `heldout` golden.

### Blast radius & cost

- **Non-test source files changed (10 <= 10):**
  - `evals/goldens/golden_001.json` (`dev`)
  - `evals/goldens/golden_003.json` (`dev`)
  - `evals/goldens/golden_004.json` (`dev`)
  - `evals/goldens/golden_005.json` (`dev`)
  - `evals/goldens/golden_006.json` (`dev`)
  - `evals/goldens/golden_008.json` (`dev`)
  - `evals/goldens/golden_012.json` (`dev`)
  - `evals/goldens/golden_017.json` (`dev`)
  - `evals/goldens/golden_019.json` (`dev`)
  - `decisions/2026-12-29-hir-1336-stale-dev-goldens-batch1.md`
- **Test files changed (1, isolated):** `tests/test_hir1336_stale_goldens_b1.py` (`tests/test_new_goldens.py` untouched).
- **Held-out goldens touched:** 0.
- **Merge gate note:** All 9 modified goldens are `split: "dev"` (council-clearable under `HIR-1322`), `10 <= 10` non-test source files, zero `heldout`, `app/extract.py`, `taxonomy/skills.json`, `GOVERNANCE_PATHS`, or `INFRA_BILLING_PATHS` files touched.
- **Live re-read:** None (`app/extract.py` and `taxonomy/skills.json` are unchanged).

### How to revert

Run `git revert <merge-sha>` on `main`.
