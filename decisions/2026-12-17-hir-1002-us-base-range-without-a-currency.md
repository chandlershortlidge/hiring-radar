## 2026-12-17 — A base range with no currency is US dollars on a US-only job (HIR-1002)

Job 4374 (San Francisco) says "200K–300K base at Senior level" and showed no salary, because
the rule-based pay reader (`app/pay_text.py`) only read figures with a currency.

- **What is read.** One yearly range in thousands that calls itself base pay or salary, with
  that word right beside the figures, on a job whose every place is in the US. It is stored
  as US dollars a year.
- **What stays empty.** A range with no pay word beside it ("200K–300K users"), a job with
  any place outside the US or no known place, a posting that names another currency, two
  different ranges, a floor, or a range that holds more than base pay.
- **It never competes.** The reader looks for such a range only when the posting states no
  pay with a currency, so no salary read before changes.

Undo: revert the PR; the repair's dry run on the ticket lists the salaries it filled, and the
script's own undo line clears them by job id.
