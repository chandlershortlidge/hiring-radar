Adversarial PDF CV fixtures for testing coordinate-aware PDF reading in `cvText.js` (HIR-1359),
exercised by `web/src/cvLayout.test.js` without launching a browser at test time.

All people, emails, phone numbers, and employers are made up. Templates use system fonts with no
external URLs or web fonts so PDFs stay small, offline-safe, and reproducible.

## Fixtures

- `single-col-right-dates.pdf` (**Trap 1 — Single-column regression**): Classic LaTeX / German
  Lebenslauf single-column layout with right-aligned dates and locations (`justify-content: space-between`),
  short bullets staying left of `x = 400`, an unfinished M.Sc. (`2025 – expected 2027`), and a
  completed B.Sc. (`2021 – 2024`). A naive column splitter detaches `expected 2027` and corrupts
  degree detection.
- `hybrid-banner-two-col.pdf` (**Trap 2 — Hybrid banner + two-column body**): Canva-style
  full-width header banner above an interleaved two-column body (`SKILLS` / `EDUCATION` / `LANGUAGES`
  on the left, `SUMMARY` / `EXPERIENCE` / `PROJECTS` on the right). Baseline row-order extraction
  breaks `LANGUAGES` (dot meters with no text level words) and leaks `AI Engineer` into the degree field.
- `two-col-sidebar-interleaved.pdf` (**Trap 3a — Two-column sidebar, interleaved rows**): German
  Lebenslauf with a left sidebar (`ML Engineer`, `SPRACHKENNTNISSE`, `KENNTNISSE`) and right column
  (`BERUFSERFAHRUNG`, `AUSBILDUNG`) emitted row-by-row across matching Y coordinates. Baseline
  extraction drops both `role` and `languages`.
- `two-col-sidebar-right-first.pdf` (**Trap 3b — Two-column sidebar, right column first**): CSS Grid
  with `<main>` before `<aside>` in DOM order so the PDF content stream emits `SUMMARY`, `EXPERIENCE`,
  past `Data Scientist`, and `EDUCATION` before the left sidebar header (`AI Engineer`). Baseline
  extraction misreads the past `Data Scientist` job as the target role.
- `multipage-two-to-one.pdf` (**Trap 4 — Multi-page 2-col → 1-col transition**): Two-page CV where
  page 1 is a right-first two-column layout (`Data Scientist` sidebar + `SUMMARY`/`EXPERIENCE` main)
  and page 2 returns to single-column with right-aligned dates (`EXPERIENCE`, `PROJECTS`, `EDUCATION`
  with `Ph.D. in Statistics`).

## Regenerating

```bash
BENCH_CHROME=/usr/bin/google-chrome node web/src/fixtures/layout-cvs/generate.mjs
```
