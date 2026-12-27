## 2026-12-27 — Summary skills from the first reading are also nice-to-have (HIR-993)

Supersedes the "leaves alone the summaries that already show skills: about 90 open ones ...
left alone" paragraph of `decisions/2026-12-16-hir-920-summary-skills-are-nice-to-have.md`.

**Rule.** When a posting is a short job-board summary that asks the candidate for nothing
(`is_summary(jd_text)`), every skill mention is stored as `nice_to_have` with no
alternative group (`alternative_group=None`), whether it came from the ordinary first
reading (`extraction_from_message`) or from HIR-920's second question
(`parse_summary_skills`).

**Why.** `evals/LABELING.md` already treats all skills in such a summary as nice-to-have.
The ~88 stored summaries whose first reading returned skills were only showing them as
`required` because the first reading happened not to come back blank, which lowered match
scores for candidates lacking tools mentioned only in the work blurb.

**No stamp bump.** `extractor_version` is intentionally unchanged: bumping it would
re-read every open job for money, whereas `scripts/summary_skills_nice_to_have_hir993.py`
updates existing stored rows for free (dry run first, then `--apply` via `repair.yml`,
open and closed jobs alike so "What's rising" stays consistent). `wants_summary_read`,
`SUMMARY_RULE`, the word lists, and `is_summary` are untouched.

**Undo.** Restore the backup taken before applying `summary_skills_nice_to_have_hir993.py`
(or revert the specific rows printed by its output) and revert this PR.
