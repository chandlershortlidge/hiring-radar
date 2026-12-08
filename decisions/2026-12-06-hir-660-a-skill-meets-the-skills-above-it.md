## 2026-12-06 — a profile skill meets the skills above it in the skill list (HIR-660)

**What.** When the match (the badge, Best match, "your gaps", the chart's "you have this",
the city counts and the `match_profile` tool) asks whether a profile has a skill, it now
counts every skill above the profile's skills in `taxonomy/skills.json`, parents of
parents included: AWS meets Cloud, PostgreSQL meets SQL, Vertex AI meets GCP and Cloud.
Machine Learning gets AI/ML as its parent, so it meets AI/ML.

A lone required skill that is a **direct** parent of every member of a group of
alternatives is folded into that group: "cloud platforms, e.g. Azure and AWS" is stored as
Cloud plus "AWS or Azure", and now counts as one requirement, not two. Only a direct
parent: LLMs next to "LangChain or LlamaIndex" (two steps below LLMs) stays its own ask,
because folding it away would take credit from someone who has LLMs but neither framework.

**Why.** The persona walk-throughs of 6 Dec showed profiles with AWS told they lack Cloud
and profiles with Machine Learning told they lack AI/ML. The skill list already says
"parents are broader skills this one implies" (taxonomy/README.md); the match ignored it.
On the 125 hand-labelled postings with required skills, a sample profile with Python, AWS,
PostgreSQL, Docker, LLMs and RAG scores higher on 69 and lower on none.

**Undo.** Drop `parents` from the profile the match reads (`withParents` in web/src/App.jsx,
the `parents` line in app/mcp_server.py's match_profile): with no parents the match is
exactly as before. The Machine Learning → AI/ML link is one line in the skill list.
