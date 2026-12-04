## 2026-12-04 — The related-skills panel leaves out skills in more than 75% of all jobs (HIR-80)

The panel beside the chart lists what the jobs requiring the selected skills also require.
Its ten rows are picked by lift (2026-10-28, HIR-66), but when fewer than ten skills are
specific to the selection, the list is topped up with skills every job asks for. Python
then reads "100% · vs 80% of all jobs" whatever is selected, and, because the rows are
read by share, it sits at the top.

- **A skill in more than 75% of the whole filter set is dropped from the panel**
  (`queries.BASELINE_CEILING`). Judged from the counts, like lift, never from the rounded
  percentage. Such a row can be at most a third more common among the selected jobs than
  overall, so it carries no signal. Exactly 75% stays: the rule is "more than".
- **The reading order is unchanged.** The ticket offered "sort by lift" as the other way
  out; the 2026-10-28 entry rules that out (a list whose shown numbers jump around looks
  broken, and lift is not shown). The ceiling removes the noise rows without touching it.
- **The MCP tool follows**, because it reads the same function; its description says so.
- **To undo:** set `BASELINE_CEILING = 1.0` in `app/queries.py`.

The panel's explanation is cut to one line, with how the rows are chosen behind an info
icon, and the jobs card's filter chips get a line of their own under the heading. Both are
layout and wording, so they are not entries here.
