## 2026-12-29 — Tighten skill boundaries and production precision in extractor prompt (HIR-1336)

Promoted the winning **#2 Prompt Hillclimb** changes into `app/extract.py` (`PRINCIPLES`), following a 4-way controlled A/B experiment on the cleaned 180-golden dev set:

| Arm | GitHub Actions run | Skill F1 | Production accuracy | Notes |
| --- | --- | --- | --- | --- |
| Control | `52528555930` | `0.938` | `0.902` | Baseline prompt (`x2-029b652215`) |
| Trial A | `52528567233` | `0.949` | — | `+1.1 pts` F1 over control |
| Trial B | `52528577080` | `0.946` | — | `+0.8 pts` F1 over control |
| Trial C (winner) | `52528587226` | `0.959` | `0.941` | `+2.1 pts` F1, `+3.9 pts` production accuracy |

### Structural choices vs. Trial C

1. **Production precision folded into the existing production block.** Rather than appending a separate production rule at the end of `PRINCIPLES`, the explicit production-wording requirement (requiring `"production"`, `"production-grade/ready/oriented"`, `"in den produktiven Einsatz"`, `"produktive Systeme"`, `"Produktivsetzung"`, or live operations / full-lifecycle deployment, and rejecting product-building, scale/reliability, internal-platform, generic maintenance, bare topic-list, and German tool-use `"produktiver Einsatz"` inferences) sits directly inside the production section right after the knowledge-bar bullet.
2. **Rule 11 (seniority) stays at the very end of `PRINCIPLES`.** The two new skill-boundary rules are inserted immediately after Rule 10 as `10a.` (skill precision overrides for `ai-ml`, `apis`, and `ai-developer-tooling`) and `10b.` (skill recall guards for `software-engineering` and `ai-deployment`), leaving `11. For seniority` in the final recency position so seniority accuracy does not regress.
3. **Precision tightenings on `ai-deployment` and `software-engineering` vs. Trial C.** Trial C surfaced 16 `ai-deployment` false positives on generic `"building production AI systems"` asks. Rule `10b.` keeps `ai-deployment` strictly scoped to explicit deploy/ship/productize/integrate-into-production asks and explicitly forbids reporting `ai-deployment` for generic `"building/implementing/operating production AI/ML systems"` without a deploy/ship/productize verb, responsibilities, or plain data/web workloads. For `software-engineering`, Rule `10b.` recovers YoE clauses, coordinated compounds, hyphenated German forms, and language-paired asks while explicitly continuing to exclude bare `"coding"`, `"programming"`, `"engineering foundation"`, `"software-related projects"`, `"software solutions"`, generic `"basic workflows"`, and job titles (`"as a software engineer"`).

### Re-read cost

Changing `PRINCIPLES` bumps `extractor_version` cleanly off `x2-029b652215`. Live `reread-cost` estimate: `~4,148 jobs, ~€3.61` at Batch API rates (well within the weekly batched re-read cap).
