## 2026-11-30 — A broad skill is credited only when the posting names it, never because a phrase implies it; AI/ML means machine learning (HIR-87)

**The rule.** A skill is credited only when the posting names it, or names something that
clearly is that skill (a listed spelling, a translation, a plain synonym). A broad skill is
never credited because the text implies it. Two readings follow, both from Chandler:

- **AI/ML means classic machine learning** (regression, decision trees and the like),
  distinct from LLM work. It is credited when the text names machine learning or AI/ML
  together ("AI/ML", "KI/ML", "AI and machine learning", "Applied AI", which is a listed
  spelling). A bare "AI" or "KI" — "AI solutions", "KI-Projekte", "AI-powered product
  features", "knowledge of Artificial Intelligence" — does not name it.
- **Software engineering is credited from "software engineering", "software development",
  "Softwareentwicklung" or "building/developing software (systems)"**, not from "coding",
  "programming", "an engineering foundation", "software-related projects", or a job title
  in a years-of-experience line ("3+ years as a software engineer", the HIR-70 adjudication
  rule that a title is a seniority signal).

Chandler, 16 Nov 2026, on HIR-87: "option 1, stricter answer keys. A skill is credited only
when the posting names it, or names something that clearly is that skill; a broad skill is
never credited because it is implied." And: "'build LLM features' earns LLMs, not AI/ML.
AI/ML means classic machine learning (regression, decision trees), distinct from LLM work."

**The five HIR-70 adjudication rules go into the labelling guide**, under it: where one
disagrees with the guide, the guide wins. They were applied to the HIR-70 held-out keys
and change no label there.

**Why.** The held-out keys, written by two labelling models, credited broad skills from
phrases that only implied them, while the extractor is told not to add a broad skill the
text does not ask for. Held-out recall then partly measured a labelling policy the
extractor was never given. The guide already said "label what the text names"; this fixes
what "names" means instead of loosening the extractor.

**What it changes in the answer keys** (each changed Golden carries a `relabeled` record
with the ticket, the reason and the removed criterion):

- AI/ML removed from 24 keys where only "AI"/"KI" is named: held-out golden_029, 030, 045,
  046, 110, 111, 112, 116, 117, 138, 147; dev golden_052, 059, 063, 064, 071, 076, 077, 078,
  079, 085, 121, 123, 127. golden_116 is left with no skills: its only ask is "knowledge
  in the field of Artificial Intelligence".
- Software engineering removed from 5 keys: dev golden_012 ("an engineering foundation"),
  054 ("programming fundamentals"), 066 ("software-related projects"), 086 (a job title in
  a years line); held-out golden_080 ("coding fluency").
- Added where the posting names the broad skill (recorded as missing on 2026-10-27):
  golden_003 LLM orchestration, nice-to-have ("related LLM orchestration tools", in the
  company's stack section); golden_013 AI coding tools, required ("AI development tools",
  a listed spelling).
- AI deployment: every label was checked and kept; each one names deploying or putting
  into production an AI or ML system.

Only AI/ML, AI deployment and software engineering were swept, the three broad skills the
question was about. Other broad entries were not re-read (HIR-516).

**Effect on the score** (the stored predictions of the last runs, rescored against the new
keys; no model call): held-out run `20261122T152055Z_heldout`, F1 0.928 → 0.930 (precision
0.957 → 0.952, recall 0.901 → 0.909). Dev run `20261125T091600Z_dev`, F1 0.928 → 0.931
(precision 0.940 → 0.935, recall 0.917 → 0.926). The extractor is unchanged and no stored
posting is re-read.

**How to undo.** For each Golden with a `relabeled` entry of ticket HIR-87, put the `was`
criterion back into `expected` (and remove the two added criteria), drop those entries,
and revert the guide's "A broad skill counts only when named" paragraph and the
adjudication-rules section.
