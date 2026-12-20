## 2026-12-17 — A minimum is not a salary, however it is worded (HIR-923)

Widens "a floor is not stored" (HIR-689) to the common ways postings write a minimum.

- **After the figure:** "or more", "or higher", "and up", "upwards", "minimum", "oder mehr",
  "of meer"; a period may stand between ("€60,000 a year or more").
- **Before it:** "over", "above", "upwards of", "in excess of", "no / not less than",
  "more than", "über", "mehr als", "meer dan", "minimaal", "≥", ">".
- **As a label:** "Minimum (base / annual / starting …) salary / pay / compensation /
  wage / rate (range):", "Salary floor:", "Mindestgehalt:" / "Mindestlohn:", a lone
  "Minimum Pay Range" line with no "Maximum" line after it.
- A single figure written that way is not stored, by the rule-based reader nor from the
  model's reading, and the nightly clean-up empties the ones already stored.
- **A full range followed by "or more"** ("€60,000 – €80,000 or more") keeps its range:
  both ends are stated.

Undo: revert the PR. The clean-up lists every job it empties, with the salary it had.
