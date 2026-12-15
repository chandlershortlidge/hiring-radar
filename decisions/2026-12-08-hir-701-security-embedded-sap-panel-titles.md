## 2026-12-08 — Security, embedded, lakehouse, web full-stack, SAP and paid-panel titles leave the AI families (HIR-701)

The data-quality audit of 2026-12-08 found more non-AI roles in the AI families after
HIR-688 (decisions/2026-12-07-hir-688-more-non-ai-titles.md). Same rule, same limits: the
title alone decides, stored jobs move through the repair workflow, and each title word
was added only after the suspects it moves were checked: the ticket's seven and three
"Security Engineer" titles on their posting text, two more ("Agent Security", "GRC
Frameworks & AI Governance") on their stored skills.

**New non-AI words → the software engineer track:**

- A title that opens with "Security Engineer" (after seniority words such as "Staff /
  Principal"). The role is security engineering, whatever AI area follows ("Security
  Engineer, AI Platform", "Security Engineer (AI Red Team)"). "Applied AI" security titles
  stay out of scope, as in HIR-688.
- A security title tied to a cloud platform ("AI Security Engineer – Azure & GCP"),
  widening HIR-688's "Security Engineer – Identity".
- Embedded Linux and device work: "Linux Device/Kernel/Driver", device drivers, Yocto,
  firmware, "Embedded Linux/Software/Firmware".
- SAP development: ABAP, "SAP SD/MM/FI/CO/Basis".
- A full-stack title whose subject is a web stack ("Full Stack Software Engineer – React,
  Node.js …"), and "UI Engineer".

**Leave even when the title names an AI engineer:** a data-lakehouse title ("Data AI
Engineer … Lakehouse" is data engineering on Databricks) and a paid expert / survey panel
(a gig, like the AI-trainer gigs of HIR-536).

**Kept, because the title alone cannot tell them apart:** titles that open with "AI
Security Engineer" stay in the AI families (Plaid's, the Reply junior GenAI security role,
Carlyle's agent security role build or secure LLM systems); only the cloud-platform form
moves. Full-stack titles that put AI first ("Full Stack Engineer - AI", "Full Stack AI
Engineer", "Founding Full Stack Engineer, AI") stay. SAP titles that name an AI engineer or
developer ("SAP Cloud AI Developer", "SAP Senior Consultant / Data & AI Engineer") stay.

**Follow-up, same day (after the repair dry run).** Every posting the dry run listed was
read. Six security titles are AI-security roles whose main work is securing AI or LLM
systems (agent guardrails, AI red teaming, AI platform security, AI safety threat
modelling), so they stay in the AI track: 448, 936, 2207, 3053, 3560, 3566. The rule now
moves a title that opens with "Security Engineer" only when it names no AI-security focus
(agents, AI platform, AI safety, AI red team, model or LLM security, GenAI, "AI &
Application Security"); "Security Engineer, GRC Frameworks & AI Governance" still moves.
The cloud-platform form ("AI Security Engineer – Azure & GCP") is dropped: that posting
secures AI platforms. "Senior Full-stack Engineer (React/Python) | AI-native Scale-up"
(2928) moves under the web-stack full-stack words, checked on its posting.

Undo: remove the words from `_NOT_AI_ROLE` and `_NOT_AI_EVEN_IF_NAMED` in app/ingest.py,
then run the stored-job repair again.
