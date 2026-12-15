## 2026-12-07 — Pay is read by rule only when the posting's money says one thing (HIR-689)

When the facts reading leaves a job's salary empty, a fixed rule reads it from the posting
(`app/pay_text.py`), and the repair `scripts/fill_stated_salary.py` did the same for the
stored jobs.

- **One thing or nothing.** Every amount of money in the posting must sit in a sentence
  that names pay (salary, Gehalt, salaris, compensation, ...) and nothing else money-like
  (bonus, equity, budget, ...), and all of them must read the same salary. Pay per level,
  per region, a range plus a higher "up to" figure, or a salary next to a bonus: nothing,
  left to the model, which is told the job's location. Picking one would be a guess.
- **A floor is not stored.** "$90K+ for Mid-level and $100K for Senior" (job 3435) states
  where pay starts, not a band; the stored salary holds a top figure or both ends, never a
  bottom figure alone (the facts reading's own rule, HIR-570). The job keeps no salary.
- **The period, when the posting names none, by size.** A top figure of 20,000 or more is
  a year; 1,000 to 9,999 is a month (no full-time job pays that a year, nobody quotes that
  an hour); anything else with no period word is not stored. 10,000–19,999 is the gap on
  purpose: a Swiss monthly salary can sit there.
- **The model's salary wins.** The rule fills only an empty salary; a salary the model
  gave that passed its checks is never replaced.

Undo: revert the PR; the stored salaries it filled stay until the job is read again, or
the repair's own undo line (in the script) clears them by job id.

**Round 1 (same day, after the first repair dry run listed wrong rows).** Three more cases
give nothing: pay that says it includes variable pay, an incentive or is "total
cash/compensation" (the stored salary is base pay); a pay sentence that names a place
(city, state, country) none of the job's places is in or contains (a London job is not
paid "across Switzerland"; a Remote (EU) job fits "In Germany"); and a single figure whose
range goes on past what could be read ("$193,461.00 to $1…"), which is never stored as
both ends. The quote is the words the figures were read from.
