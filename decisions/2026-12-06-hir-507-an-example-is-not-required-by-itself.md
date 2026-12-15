## 2026-12-06 — A tool named only as an example is never required by itself (HIR-507)

Chandler's ticket (HIR-507, 2026-11-30), with daily audit evidence through 2026-12-06:
tools a posting gives only as examples ("platforms such as MLflow", "AI coding agents
(e.g., Claude Code, OpenCode, or similar)", "Technologien wie MLflow, … vLLM oder Ollama")
were stored as separate hard requirements. A candidate who knows one tool of the list
scored low, and the demand chart counted examples as asks. His fix: an example list is one
"any one of" choice, or a nice-to-have when only one known tool is named; and an "A, B or
C" list stays one choice even when some options are not on the skill list.

**The rule**, in the extractor's instructions (rule 9) and in the labelling guide
(alternative_group, "An example is never required by itself"), worded the same in both:

1. Example markers: "e.g.", "such as", "like", "for example", "including but not limited
   to", "wie", "z. B.", "beispielsweise", "etwa", and a list ending "or similar" / "or
   comparable" / "o. Ä." / "oder vergleichbar". Parentheses alone are not a marker.
2. Every option the posting names counts toward the set, on the skill list or not.
3. Two or more options with skill ids: one group, with the ask's label (unchanged).
4. Only one option with a skill id (one example named, or the rest off the list): that
   skill is nice-to-have. The broad skill the ask names keeps the ask's label.
5. A skill also asked for on its own elsewhere keeps that ask's label.

**Backed in code** (`parse_skills`): when the model puts an off-list option (`new:…`) in a
group and that leaves one listed member, the member is stored nice-to-have rather than
required alone. That was the trigger the audit found (OpenCode, Workato, Hex, Ollama). A
partner dropped because its quote is not in the posting still leaves a plain mention, as
before: an invented option is not evidence of a choice.

**What it changes in measurement.** Five existing Goldens held a lone example as required
and were relabelled nice-to-have: golden_009 cursor, golden_020 scikit-learn (dev);
golden_028 kubernetes, golden_109 github-copilot, golden_112 langchain (held-out). Three
dev Goldens were added from the audit's jobs (golden_149 GitLab 2721, golden_150 NTT DATA
2633, golden_151 NTT Global Data Centers 2639), labelled for skills and groups only.

Undo: revert the pull request. The extractor version changes back, so every open job is
read again once under the old rule.
