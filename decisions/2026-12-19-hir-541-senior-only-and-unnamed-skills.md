## 2026-12-19 — A skill asked only of a senior level is nice-to-have; "readiness to learn" is appetite; a skill counts only when the text names it (HIR-541)

Chandler, 15 Dec 2026, in chat: a blanket "yes" to the agent's recommendation on the 85
tickets he was shown, holding back only real spending, deleting stored jobs and tickets
that are his by design. HIR-541's approval quotes it and approves its Fix as written:
"ideally", "nice to have", "a plus", "bonus", "or readiness to learn" and senior-only
sections are nice-to-have, and a skill is stored only if the text names it.

- **Senior-only parts.** A heading, line or clause that asks something only of a level
  above the lowest level the posting invites ("Senior level:", "for senior candidates")
  makes its skills `nice_to_have`. A skill also asked for without that scope keeps that
  ask's label. This mirrors the rule the production question already had (a demand scoped
  to one level in a posting open to several is not job-wide, 2026-10-29).
- **"Ready to learn" and "readiness to learn"** join the appetite words, so "knowledge of
  X or the readiness to learn it" leaves X `nice_to_have`, like "or a strong interest in X".
- **Named, in the posting's sense.** The model's instructions now say what the labelling
  guide already said (HIR-87, HIR-384): a skill counts only when the text names it. Added
  to both: a word spelled like a skill that means something else in the posting, or an
  abbreviation that stands for something else in its field, does not name it.
- "ideally", "nice to have", "plus" and "bonus" were already optional markers in both the
  instructions and the guide; nothing changed for them.

**Answer keys.** One Golden is affected, golden_006 (UNITY AG, "AI Engineer (all levels)",
live job 24): `rag` and `evaluation` go from `required` to `nice_to_have`, and
`fine-tuning`, named in the same "Senior Level:" bullet but missing from the key, is added
as `nice_to_have`. No other Golden uses "readiness to learn" or a level-scoped section.

**Why.** Each skill stored as required counts against a junior in the profile match, so a
skill only a senior must bring made junior-friendly jobs look out of reach.

Undo: revert HIR-541's pull request. The instructions, the guide and golden_006 go back
together, and merging the revert re-reads the open jobs once more.
