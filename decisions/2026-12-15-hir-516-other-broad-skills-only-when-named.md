## 2026-12-15 — The other broad skills in the answer keys re-read under "a broad skill counts only when named" (HIR-516)

**What was done.** HIR-87 applied the rule "a skill is credited only when the posting names
it, or names something that clearly is that skill" to three broad skills (AI/ML, AI
deployment, software engineering). This change applies the same rule, unchanged, to every
other broad skill in the practice (dev) and held-back (held-out) answer keys. The labelling
guide is not edited: its rule already covers these skills; they had simply not been re-read.

**Approval.** Chandler, 2026-12-15, in chat, the blanket yes recorded on the ticket under
"Authorized": changing the practice and held-back answer keys as the ticket describes. The
extractor's instructions and the skill list are untouched.

**How the labels were read.** Every label whose quote contains none of the skill's id,
display name or listed spellings (312 across all skills, the HIR-87 count) was listed, and
the ones on broad skills were read by hand against the posting. A broad skill here is an
umbrella field or practice (architecture, evaluation, security, automation, ML engineering,
infrastructure, agents and the like), not a single tool, language, product or narrow
technique. A label was kept when its quote names the skill by a word form, an abbreviation,
a translation or a plain synonym ("agentic systems", "KI-Agenten", "ML frameworks",
"Informationssicherheit", "Fullstack", "across the stack (frontend, backend, …)"). It was
removed when the quote only describes the skill, names a narrower or a different skill, or is
a job title. Before removing, the whole posting was searched for a line that does name the
skill in a section that asks the candidate for it; where one exists, the label stays and its
quote points at that line.

**What it changes** (each changed Golden carries a `relabeled` entry with ticket HIR-516,
the reason and the criterion as it was):

- Removed, 15 labels:
  - evaluation: dev golden_052 ("interpret model performance"); held-out golden_088
    ("offline and online metrics"), golden_135 ("überprüfst KI-generierte Ergebnisse
    systematisch").
  - ML engineering: dev golden_011 ("production ML"), golden_052 ("building, deploying, and
    improving machine learning systems").
  - data science: dev golden_053 ("industry experience as a Data Scientist"), golden_077
    ("… oder als Data Scientist") — a job title, adjudication rule 2.
  - data privacy and security: dev golden_132 ("encryption at rest/transit (CMEK)"), a
    specific technique.
  - inference optimization: held-out golden_040 ("optimizing models for edge or embedded
    environments"), golden_137 ("Model Optimization").
  - software architecture: dev golden_059 ("software design").
  - workflow automation: dev golden_075 ("Automatisierungslösungen"), golden_092 ("internal
    automation"); held-out golden_030 ("Automatisierungslösungen"), golden_147
    ("Automatisierung"). A bare "automation" does not name workflow automation, as a bare
    "AI" does not name AI/ML.
- Requoted, 2 labels (kept, quote moved to the line that names the skill):
  - evaluation, dev golden_013: "Experience with evaluation, testing, validation, or quality
    checks for AI-generated outputs" (was "how to design, test, validate, and improve AI
    outputs").
  - software architecture, dev golden_070: "modern service architectures" (was "system
    design").
- Kept after reading: every remaining label on agents, multi-agent systems, AI coding tools,
  AI infrastructure, APIs, API design, BI, CI/CD, containerization, cybersecurity,
  distributed systems, full-stack development, LLM orchestration, LLMs, machine learning,
  MLOps, model development, model serving, networking, observability, statistics, testing
  and the other software-architecture and evaluation labels: each quote names the skill.

**Effect on the score** (stored predictions rescored against the new keys; no model call):
dev run `20261215T072053Z_dev_x2-8bb044f7d3`, F1 0.932 → 0.934 (precision 0.941 → 0.939,
recall 0.924 → 0.930). Held-out run `20261122T152055Z_heldout_x2-209e1f3c7d`, F1 0.930 →
0.932 (precision 0.952 → 0.951, recall 0.909 → 0.914); the "before" is that run already
rescored against the HIR-87 keys.

**How to undo.** For each Golden with a `relabeled` entry of ticket HIR-516: for `removed`,
put the `was` criterion back into `expected`; for `requoted`, put the `was` criterion's
`raw_text` back; then drop those entries.
