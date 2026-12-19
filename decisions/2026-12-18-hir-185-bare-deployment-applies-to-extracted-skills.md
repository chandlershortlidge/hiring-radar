## 2026-12-18 — The bare word "deployment" is not AI deployment, whoever reads it: alias list or model (HIR-185)

Chandler, in chat, 15 Dec 2026, shown "Eight wrong 'deployment' skill labels: remove them
from the jobs that carry them" (through the repair workflow, dry run first): "proceed".
Recorded earlier on HIR-185 as a recommendation he approved (16 Nov, HIR-315).

- **The rule.** The 2026-11-01 entry (HIR-101, "`deployment` stays out") said bare
  "deployment" means ordinary software delivery, not getting a model into use, so it is not
  an alias of `ai-deployment`. That reasoning is about the word, not about the alias list:
  **it applies equally to a skill the model extracts.** A stored `ai-deployment` mention
  whose quote has no model, ML, AI or KI word in it ("deployment", "Deployment-Patterns",
  "deployment at scale", "including evaluation, deployment, and production support",
  "deployment, serving and inference") is wrong, and a clean-up may remove it without
  asking again.
- **What was meant to be done.** `scripts/remove_bare_deployment_hir185.py`, run through
  the repair workflow, removes the eight such mentions found on 5 Nov 2026 (jobs 18, 114,
  125, 126, 211, 213, 329, 420). Each of those jobs carried `ai-deployment` only through
  that quote, so on the November figures the skill would lose eight jobs: 36 → 28. A job
  is changed only if it still holds exactly the quote listed; anything else is skipped and
  named in the dry run.
- **What really happened (HIR-1184).** The script merged on 18 Dec but was not run then.
  By 19 Dec four of the eight (126, 211, 329, 420) no longer carried the mention, so at
  most four remained: 18, 114, 125 and 213. The script was run through the repair workflow
  on 19 Dec and removed three: 18, 114 and 125 (327 jobs carried `ai-deployment` before,
  324 after). 213 was skipped and keeps it, rightly: a later reading had stored a longer
  quote, "Experience beyond model training, including evaluation, deployment, and
  production support", which names a model, so by the rule above it is not the bare word.
  The dry run and the applied run, with every removed row, are on HIR-1184.
- **Not decided here.** Where `ai-deployment` ends and `mlops` begins (HIR-183, which chose
  not to narrow it), and the other 28 mentions, which all name a model or ML outright.
- **Not done here.** No guard in the extractor and no change to its instructions: those
  change how the score is measured and were not part of what was approved. A later re-read
  of these jobs by the model could put a bare quote back; this entry is what a future
  clean-up cites.

Undo: the dry run on the ticket prints each removed row's job, requirement and quote; put
them back with `INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,
taxonomy_version, extractor_version, alternative_group) VALUES (...)` from that list (the
applied run on HIR-1184 prints each row's group).
