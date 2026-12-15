## 2026-12-14 — A posting written in German no longer counts as asking for German (HIR-535)

Chandler, 14 Dec, in chat, on the ticket that names this change: "Fix them please".

**Rule.** German is `required` or `nice_to_have` only when the posting's text asks for
German, quoted in `german_signal` with basis `stated`. The language the posting is written
in is never evidence: a German-language posting that asks for no language, or only for
English ("Fließende Englischkenntnisse", "Gute Englischkenntnisse für die tägliche
Kommunikation"), is German not mentioned.

**Why.** The old `inferred` basis (2026-10, kept on review of golden_024) marked every
German-language posting with no language line as German required. Daily audits from
1 to 14 Dec found about 30 open jobs where that hid an English-working-language role from
anyone filtering out German: 2240, 2725 and 135 ask only for English; 1999, 2139, 2247 are
German summaries of international roles; 3990, 3975, 3902, 3795, 4153, 4155, 4158 and the
16 Berlin / Remote (EU) jobs of the 10 Dec audit name no language at all. Writing in German
is a weak signal of working language (agencies and boards translate), and a false
"required" removes a job from the headline set, which is worse than a missed one.

**What changed together.** The extractor's prompt and tool schema (`german_basis` is
`stated` or null), the parser (an `inferred` answer collapses to not mentioned), the
labelling guide and the labellers' prompt, the labellers' auto-check (an `inferred`
German basis is now an error), and the 15 Goldens labelled `required`/`inferred` (9 dev,
6 held-out), each checked to ask for no German, relabelled to not mentioned.

**Supersedes** the German half of the 2026-10 rule in DECISIONS.md ("a German-language
posting counts as German required (inferred) only when it says nothing about language").

**Undo.** Revert the pull request; the next extractor change re-reads the open jobs.
