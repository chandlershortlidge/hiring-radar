## 2026-12-17 — The pay period comes from the words next to the figures (HIR-922)

Refines the period rule of the rule-based pay reader (HIR-689, "the sentence's own word").

- **The figures' own clause decides.** A period word ("per month", "an hour", "annual",
  "Jahresgehalt") counts when it stands in the same clause as the figures: after them up to
  the next comma, semicolon, bracket or full stop, or before them back to the clause's start
  (a label such as "Jahresgehalt:" or "Monthly salary:"). The nearest one after the figures
  wins, then the nearest one before.
- **A time word elsewhere in the sentence counts only when the size allows it.** "Salary:
  €70,000 – €90,000, plus a monthly team event" and "... our office is an hour from Berlin"
  are yearly: an hour word elsewhere counts only under 1,000, a month word only under 20,000.
  A year word elsewhere counts at any size, so "USD 121, per year" is still refused as too
  small for a year (HIR-822) rather than read as a month.
- **A year's salary is never monthly or hourly pay.** A figure of 20,000 or more said to be
  per month or per hour is refused, by the reader and for the model's own reading: such a job
  would show pay 12 or about 2,000 times too high. 10,000–19,999 a month stays possible
  (Swiss monthly pay).
- "p.m." and "p.a." count only as their own word: "npm" is not a month, "Europa" is not a year.

Undo: revert the PR. The repair `scripts/repair_salary_period_hir922.py` lists, in its dry
run on the ticket, every job with the salary it had, and its docstring has the line that puts
each back.
