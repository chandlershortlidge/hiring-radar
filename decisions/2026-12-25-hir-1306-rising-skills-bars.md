## 2026-12-25 — "What's rising" uses single-line proportional delta bars and states period totals once (HIR-1306)

Chandler reviewed the live "What's rising in Berlin" panel on 25 December 2026 ("this is very ugly") and approved Option B from the mockup ("option b looks great, go ahead and push"):

- **Single header summary + tooltip:** State the two 4-week open-job totals once in the panel header (`Last 4 weeks (N jobs) vs prior 4 weeks (M)`) and move `"Skills in too few jobs to trust are left out."` into an `ⓘ` tooltip beside it, rather than repeating `of N jobs, was M of P` on every row.
- **Proportional delta bars:** Render Rising and Falling in two columns divided by a subtle vertical hairline on desktop, with single-line rows containing the skill name, a proportional bar scaled across both columns (`--data` for Rising, `--data-2` for Falling on `--grid` tracks), the signed point delta (`+4 pts` / `−3 pts`), the `prev% → cur%` share range, and an aligned trailing `›` chevron.
- **Counts preserved without clutter:** Keep exact per-skill job counts (`41 of 251 jobs, was 26 of 221`) in each row's `title` tooltip and screen-reader `.sr` text.
