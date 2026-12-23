## 2026-12-23 — A single unnamed pay zone stays empty (HIR-827)

Extends "pay by zone with unnamed zones stays empty" (HIR-746) to postings that list only one
labelled pay zone (for example, Databricks job 2043: `"Zone 1 Pay Range\n$219,765—$302,220 USD"`
on a job in San Francisco, New York, Boston, and Chicago).

- **An unnamed zone stays empty.** A pay sentence labelled with a zone (`Zone 1`, `Zone 2`,
  `Zone A`, `Zone B`, `Zone II`, `US Zone 1`, ...) is not stored unless the sentence itself
  names sub-country places (cities or US states) that cover every one of the job's places.
  Naming only a country (`US Zone 1`) does not say which cities are in that zone.
- **Explicitly named zones still read when they cover the job.** `"Zone 1 (San Francisco, New
  York) Pay Range: $219,765 - $302,220 USD"` reads on a San Francisco / New York job and stays
  empty when the job also includes Boston or Chicago. Ordinary time-zone mentions (`time zone`,
  `PST zone`) and transit zones paired with the job's city (`Zone 1 London`) are unaffected.
- **Model readings and stored rows follow the same rule.** Both `app/job_facts.py` extraction
  and `scripts/clear_loose_salary.py` drop or empty salaries quoted from an unnamed pay zone.

Undo: revert the PR. The clean-up dry run lists every job it empties, with the salary and quote
it had.
