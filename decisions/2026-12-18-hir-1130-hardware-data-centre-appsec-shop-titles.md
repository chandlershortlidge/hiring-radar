## 2026-12-18 — Hardware, data-centre, application-security and web-shop titles leave the AI families (HIR-1130)

The data-quality audit of 2026-12-18 named eight jobs filed under AI engineer only because
the title contains "AI". Same rule as before: the title decides. "Leaves" means the software
engineer track, which is collected but not shown.

**Titles that leave.** "Memory Systems Engineer" for accelerators (4508), an architect of
"Infrastructure Deployment" (4512), "AI Fabric Architect" (1588), "Engineer, E-commerce
(AI-Native)" (4475), "Hardware Production" (3880), "Factory Test Infrastructure" (2706) and
"Application Security Engineer" with no AI word before it and no AI-security focus after it
(3762: the job reviews code for security holes, with AI as its tool).

**Kept, although the ticket listed it.** 3888, "AI Staff Application Security Engineer"
(Grafana Labs). Its posting asks for "a hands-on AI Security Engineer" who threat-models
agents and builds prompt-injection defences. HIR-701 keeps jobs that secure AI systems in the
AI track, and a written rule wins over a ticket.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run first).
Undo: revert the pull request, then run the repair again, which moves every job back.
