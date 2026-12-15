## 2026-12-10 — Base pay with extras on top is read; four pay shapes stay empty (HIR-746)

- **Extras on top keep the base pay.** "€80k - €120k base + meaningful equity" (job 3791)
  states base pay; the equity comes on top. When the only words after the figures are
  "+" or "plus" and equity, stock, options, bonus or benefits, with no figure of their
  own, the rule-based pay reader reads the figures. Commission, OTE, variable or incentive
  pay, a total, or "including" there still give nothing, as before (HIR-689, HIR-722).
- **Pay only in the title stays empty** (as settled for job 2973 on HIR-722): job 3806's
  "$50 - $100 An Hour" is only in its title. It is also tagged Remote (EU), where dollar
  pay is not stored (HIR-689 follow-up).
- **A posting that states two ranges keeps the model's reading.** Job 3716 says
  "$5k–$8k/month" near the top and "$5k–$5.5k/month" in its pay section. The stored
  5,000–5,500 is the model's reading of the pay section and a salary the model stored is
  never replaced (2026-12-07). The reader reads "$5k–$8k/month" on its own correctly.
- **Pay by zone with unnamed zones stays empty.** Job 3726 lists "Zone A" and "Zone B"
  ranges and never says which places are in which zone: storing Zone A would be a guess.
- **A contractor bill rate is not pay.** Job 3731's "advertised bill rate of $88 per
  hour" is what the client pays the agency, not the worker's base pay.

Undo: revert the PR; the salaries the repair filled are listed in its dry run on the
ticket and the script's undo line clears them by job id.

**Follow-up (same day, after the repair dry run listed job 2863).** Pay called a
"package" ("Salary: package of up to $1,000,000", "compensation package", "total
package") is total pay, base plus bonus, not base pay: the rule-based reader stores
nothing for it. A sentence that calls the pay a package and also names the salary inside
it (job 213, "Compensation package …, including competitive salary … 6000 up to 10000 Euro
gross monthly") now also gives nothing from the rule; that job's salary was read by the
model and stays as stored.
