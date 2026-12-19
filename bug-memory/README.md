# Bug memory

Short case files for bugs that got past review, so a reviewer agent can read the ones that match the change in front of it. This folder holds notes only. The bug hunter reads it before each hunt (HIR-1041): `scripts/bug_memory.py match --pr <n>` names the index and at most three cases and two playbook sections whose files or area match the change (same file first, then same area by the path list in the script); a change that matches nothing is hunted as before. The hunter's comment ends with a `Bug memory:` line naming what it loaded and what it used, and the review records (`scripts/review_runs.py`) keep that line as `bug_memory`.

## Layout

- `INDEX.md`: one line per case (id, area, category, whether the diff shows it, the signal to look for). Read this first.
- `cases/<merge-date>-<bug-id>-<slug>.md`: one case per bug.
- `drafts/`: notes started by the "Bug trace" workflow when a bug's fix merges (HIR-1039): the change that introduced the bug and the review runs that passed it are filled in, the rest says "to complete". A completed draft moves to `cases/` and gets its line in `INDEX.md`.
- `false-positives/`: findings that turned out wrong, so a reviewer does not raise them again. Empty for now. Format below.
- `playbook/by-category/` and `playbook/by-area/`: merged lessons, written by a later ticket (HIR-1043). Empty for now.

## A case file

Front matter, then these sections in this order. Keep it to one screen (50 lines at most).

| Front matter | Meaning |
| -- | -- |
| `id` | The bug's Linear ticket. |
| `introduced_in` | The pull request that shipped it. |
| `found_in` | Where it was found: the bug's ticket. |
| `found_by` | Who or what found it: audit, sentry, robot visitor, later review, Chandler, another fix (found while fixing a different bug), or `not recorded`. The draft reads it from the ticket. |
| `missed_by_runs` | Recorded review runs of the introducing change that did not flag the bug. Records start 17 Dec 2026, so older cases have none. |
| `area` | Part of the product: ranking, web-ui, mcp-tools, extraction, search, performance, automation, observability, data-rules. |
| `category` | The kind of mistake, in kebab-case. Reuse an existing one before adding a new one. |
| `severity` | high, medium or low, by what a visitor or the data suffers. |
| `files` | The files the bug lived in. |
| `detectable_from_diff` | `yes`, `no` (hard to see from the diff alone) or `unsure`. |

Sections: What happened, Root cause, Signal, Minimal diff, Generalizes to, Does not apply to, How it was found.

- **Signal** is what a reviewer should notice in a change. **Does not apply to** keeps the lesson from firing on changes that only look similar.
- **Minimal diff** is a sketch of the pattern in 2 to 15 lines, inside a ```` ```diff ```` fence; a short sketch is fine when two lines show the mistake. It is not copied from the merged pull request; the pull request number is given so the real change can be opened.
- **How it was found** starts with one of: `Visible in the diff`, `Needs the running app`, `Needs the data`.

## Rules

- One file per bug. Merging near-duplicates into one lesson is the playbook's job, not this folder's.
- Keep the lesson and a small diff, never a transcript or the whole pull request.
- A new bug gets a new file and a line in `INDEX.md`. `tests/test_bug_memory.py` fails if either is missing.
- The 18 cases were taken from the answer keys of the reviewer eval (`scripts/review_eval/cases.json`, HIR-834) and not traced again. The four marked `no` are the ones HIR-834 called hard to see from the diff alone. A new case may be marked `no` too; the test only checks that those four stay marked.

## A false-positive file

`false-positives/<date>-<pull-request>-<slug>.md`, front matter `pr`, `raised_by`, `why_wrong`, then two short sections: **What was raised** and **Why it is not a defect**. Add one only when a person or a second reader has rejected a finding.
