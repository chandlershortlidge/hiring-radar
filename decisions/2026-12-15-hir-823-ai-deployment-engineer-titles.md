## 2026-12-15 — "AI Deployment Engineer" is forward-deployed, except on edge devices (HIR-823)

The data-quality audit of 2026-12-15 found "AI Deployment Engineer" jobs filed as AI
engineer. Their postings describe leading customer implementations (4258, 4212, 3981, 4070),
which is the customer-facing work HIR-536 files as Forward Deployed Engineer.

**"AI Deployment Engineer" or "AI Deployment Engineering" in a title is Forward Deployed
Engineer**, unless the title also says "edge": those roles put models onto devices (2590,
279) and stay AI engineer.

**A full-stack internship in an "AI for Social Impact" or "AI for Good" programme is not an
AI job** (4214, a JavaScript and React internship). Only those programme names count: "AI
for" a field or product can be real AI work, so it stays.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run
first). Undo: remove the two HIR-823 patterns in app/ingest.py, then run the repair again,
which moves every job back.
