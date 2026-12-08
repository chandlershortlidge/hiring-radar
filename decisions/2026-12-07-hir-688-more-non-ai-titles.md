## 2026-12-07 — More non-AI titles leave the AI families; ML Ops and AI infrastructure reliability are ML platform (HIR-688)

The data-quality audit of 2026-12-07 found non-AI roles still in the AI families after
HIR-649 (decisions/2026-12-06-hir-649-more-non-ai-titles.md). Same rule, same limits: the
title alone decides, stored jobs move through the repair workflow, and every suspect was
read on its posting text before a title word was added for it.

**New non-AI words → the software engineer track:** a title that opens with "Operations
Engineer" (IT operations; "AI Operations Engineer", "Machine Learning Operations Engineer"
and "AI Delivery & Operations Engineer" are AI work and stay); "Test Engineer" unless "AI
Test Engineer"; "QA" as a word; Azure DevOps and "Azure Platform/Plattform Engineer";
Chromium, web rendering, browser engineer; "Dev Ops" written apart; "SoC" in that spelling
(a chip; a security "SOC" stays); quality systems / management engineer; "Security
Engineer – Identity".

**An AI-engineer title whose team after a comma is a mobile app** ("Helix AI Engineer,
Android") leaves even though it says "AI Engineer": the posting is the consumer Android
app. "Android Full-stack AI Engineer" builds on-device AI and stays.

**ML platform:** "ML Ops" written apart and "AI Infrastructure Reliability Engineer" go to
ml-platform, but only when no other rule placed the title, so "ML Engineer (Computer Vision
& ML Ops)" stays ML engineer and "Data Scientist/ML Ops Engineer" stays data scientist.

**Checked and kept, because the posting builds AI:** Fairphone's Android Full-stack AI
Engineer (two listings: fine-tuning, quantization, on-device models); Samsara's DevEx
Engineer (builds AI-driven deployment safeguards); the SDET for AI/ML quality, the AI Test
Automation Engineer and Palo Alto's AI Test Engineer (build LLM evaluation, agents and
AI test generation); IMC's Hardware ML Engineer (maps ML models to FPGA); the AI SOC
Engineer (builds LLM agents for detection). "Applied AI" titles (Mistral's SRE and DevOps
roles, Meta's two security roles) are outside this ticket and keep their family.

Undo: remove the words from `_NOT_AI_ROLE`, `_NOT_AI_EVEN_IF_NAMED` and
`_ML_PLATFORM_EXTRA` in app/ingest.py, then run the stored-job repair again.
