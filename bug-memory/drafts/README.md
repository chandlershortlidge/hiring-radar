# Drafts

Bug-memory notes started by the "Bug trace" workflow (`.github/workflows/bug-trace.yml`, HIR-1039) when a bug's fix merges into main. Each arrives in its own small pull request.

What the draft fills in, with plain git and no model:

- `introduced_in`: the pull request that wrote most of the lines the fix changed. Others that wrote some of them are listed under **Trace**. When the fix only added lines, the draft says the change was not found instead of guessing.
- `missed_by_runs`: the recorded review runs of that pull request that did not flag the bug. A run that did not pass and whose record names no file is listed under "Review runs" as "cannot tell" and left out of this list.
- `found_by`: read from the ticket's text and labels.

Everything else says "to complete". To finish one: fill those in (same format as `../cases/`), drop the **Trace** and **Review runs** sections, move the file to `../cases/` and add its line to `../INDEX.md`.

By hand, to see a trace without writing anything:

    LINEAR_API_KEY=... python3 scripts/bug_trace.py --ticket HIR-485 --fix-pr 303
