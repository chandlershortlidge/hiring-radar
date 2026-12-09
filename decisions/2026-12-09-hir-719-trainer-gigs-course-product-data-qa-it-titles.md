## 2026-12-09 — AI-trainer gig, training-course, product, data, QA and IT titles leave the AI families (HIR-719)

The data-quality audit of 2026-12-09 found nine more non-AI roles in the AI families after
HIR-701 (decisions/2026-12-08-hir-701-security-embedded-sap-panel-titles.md). Same rule,
same limits: the title alone decides, stored jobs move through the repair workflow, and
each title word was added only after every stored title sharing its words was looked up
(search by title over all jobs) and the ticket's jobs were read on their posting text.

**New non-AI words → the software engineer track:**

- "Software Engineer — Agentic Coding" as the whole title (an Alignerr AI-trainer gig).
  Titles that add other work ("Full Stack Software Engineer - AI-Driven Development &
  Agentic Coding", "Software Engineer AI-driven Development / Agentic Coding") stay.
- "Prompt Engineer/AI Consultant" (a seven-month funded training course, not a job). "AI
  Prompt Engineer" stays.
- A title that opens with "Product Engineer - AI Finance" (a product-owner role). Other
  "Product Engineer, AI" titles (Intercom, Qonto, Caspar Health and others) build AI
  products and stay.
- "Data and Cloud Engineer" (cloud data pipelines).
- "Qualitätsingenieur" (QA test automation), also written "Qualitaetsingenieur".
- "on-prem … Infrastruktur" (IT operations on VMware, Citrix, Windows/AD).

**Leave even when the title names a research role** (AI-trainer gigs, like HIR-536's): an
expert wanted for a framework ("ML Research Engineer PyTorch Expert") and a title ending in
"- PhD" ("ML Research Scientist - PhD"). PhD internships end in a bracket ("(Internship,
Masters or PhD)", "2027 Start (PhD)") and stay.

**Kept, because the title alone cannot tell them apart:** "Senior Software Engineer
(Machine Learning)" (1689) is data engineering on its posting (Databricks, Spark, Airflow,
dbt), but its title names an ML role outright, and moving that title shape would move real
ML software engineers. It stays in the AI track, like 3052 "Senior AI Engineer" (HIR-649).
The Mercor model-training contract (3217), Accenture's "AI Native Engineer – Quality &
Testing" (1996) and Conductor's "Staff Software Engineer, Applied AI" (1824) stay.

Undo: remove the words from `_NOT_AI_ROLE` and `_NOT_AI_EVEN_IF_NAMED` in app/ingest.py,
then run the stored-job repair again.
