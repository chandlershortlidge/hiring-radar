"""The decisions and the wording behind the "Eval run" workflow (HIR-696).

AGENTS.md "The eval gate": a pull request that changes how postings are read runs the dev
eval and commits the result. The eval calls the model, and an agent's cloud session has no
model key, so the run happens on GitHub instead (`.github/workflows/eval-run.yml`), with the
repository secret ANTHROPIC_API_KEY. That workflow is plumbing; this file holds the two
things worth testing:

    uv run python scripts/eval_pr.py decide --changes-file changes.txt [--forced]
        prints `run=true` or `run=false` (for $GITHUB_OUTPUT) and why, on stderr.
        Runs when the eval gate would fail (the PR changes the extractor or the skill
        list, adds no dev result, and the committed baseline measured a different
        extractor), or when forced by the `run-eval` label or a manual start.

    uv run python scripts/eval_pr.py report --run-id ID --table-file T --body-file B \\
        --out-body B2 --out-comment C [--stopped] [--sha SHA] [--second-run-id ID2]
        writes the PR body with its `## Eval (dev)` section replaced by the run's table
        (added at the end when there was none), and the PR comment with the table and
        the run's cost. With `--second-run-id`, the first run went past a stop line and
        a second run confirmed or cleared it (HIR-1034): the comment says so in words,
        names both runs, and gives what both cost; `--stopped` is then the confirmed
        verdict.

    uv run python scripts/eval_pr.py redteam --run-id ID --summary-file S --body-file B \\
        --out-body B2 [--sha SHA]
        writes the PR body with its `## Red-team (reader)` section replaced by the red-team
        run's table (HIR-1049), placed right after `## Eval (dev)` when it is new. A report,
        not a stop line: nothing here judges the number.

Does NOT: call a model, run the eval, judge the scores (eval_table.py's stop lines do),
or talk to GitHub — the workflow does that with the files this writes.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_gate  # noqa: E402

HEADING = "## Eval (dev)"
REDTEAM_HEADING = "## Red-team (reader)"
COMMENT_MARK = "<!-- eval-run -->"
_TARGET_METRIC_RE = re.compile(
    r"^\s*(?:[-*]\s*)?\*{0,2}Target metric:\*{0,2}\s*`?([a-zA-Z0-9_]+)`?",
    re.IGNORECASE | re.MULTILINE,
)


def parse_target_metric(body):
    """Extract declared `Target metric: <name>` from a PR body, or None."""
    m = _TARGET_METRIC_RE.search(body or "")
    return m.group(1) if m else None


def should_run(changes, version_match, forced=False):
    """(run, reason). `version_match` is read only when the eval gate would need it."""
    if forced:
        return True, "started by hand (the run-eval label or a manual start)"
    ok, message = eval_gate.decide(changes, version_match)
    if ok:
        return False, "the eval gate is already satisfied:\n" + message
    return True, "the eval gate needs a dev run:\n" + message


def _section_pattern(heading):
    """From `heading` to the next level-two heading or the end."""
    return re.compile(rf"^{re.escape(heading)}[ \t]*$.*?(?=^## (?!#)|\Z)", re.M | re.S)


def splice_section(body, section, heading=HEADING, after=None):
    """`body` with its `heading` section replaced by `section`.

    The section runs from its heading to the next level-two heading or the end. With no
    such section, `section` goes right after the `after` section when there is one, else
    at the end. `section` starts with the heading.
    """
    body = (body or "").rstrip("\n")
    section = section.strip("\n")
    pattern = _section_pattern(heading)
    if pattern.search(body):
        return pattern.sub(lambda _: section + "\n\n", body, count=1).rstrip("\n") + "\n"
    if after and (m := _section_pattern(after).search(body)):
        before, rest = body[: m.end()].rstrip("\n"), body[m.end() :]
        return (before + "\n\n" + section + "\n\n" + rest).rstrip("\n") + "\n"
    return (body + "\n\n" if body else "") + section + "\n"


def section_text(table, run_id, cost_eur, sha=None, second_run_id=None):
    """The table as it goes in the PR body, with where it came from and what it cost.

    `cost_eur` is what every run cost together; with a second run both are named."""
    table = table.strip("\n")
    if not table.startswith(HEADING):
        table = f"{HEADING}\n\n{table}"
    at = f" on `{sha[:7]}`" if sha else ""
    cost = "cost unknown" if cost_eur is None else f"cost €{cost_eur:.2f}"
    if second_run_id:
        return (
            f"{table}\n\n_Run twice by the Eval run workflow{at}: `{run_id}` and "
            f"`{second_run_id}`, {cost} for both. Both results are committed under "
            f"`evals/results/{run_id}/` and `evals/results/{second_run_id}/`._\n"
        )
    return (
        f"{table}\n\n_Run by the Eval run workflow{at}: `{run_id}`, {cost}. "
        f"The result is committed under `evals/results/{run_id}/`._\n"
    )


def comment_text(table, run_id, cost_eur, stopped, sha=None, second_run_id=None):
    """The PR comment: one plain verdict line, then the same section as the body."""
    section = section_text(table, run_id, cost_eur, sha, second_run_id)
    if second_run_id and stopped:
        verdict = (
            "**The score check found a drop past the stop line twice: this pull request "
            "does not merge as it is.** The first run went past a stop line, so the eval "
            "ran a second time on the same code, and the second run showed the same drop. "
            "The table says which stops were confirmed and which were not. "
            "Marked `needs-chandler` — waiting for Chandler's trade-off decision."
        )
        return f"{COMMENT_MARK}\n{verdict}\n\n{section}"
    if second_run_id:
        verdict = (
            "**The score check ran twice: nothing is stopped.** The first run went past a "
            "stop line, so the eval ran a second time on the same code, and the second run "
            "did not show the same drop. The table says which stops were not confirmed."
        )
        return f"{COMMENT_MARK}\n{verdict}\n\n{section}"
    if stopped:
        verdict = (
            "**The score check found a drop past the stop line: this pull request "
            "does not merge as it is.** The table says which score fell. "
            "Marked `needs-chandler` — waiting for Chandler's trade-off decision."
        )
    else:
        verdict = "**The score check ran: nothing fell past the stop line.**"
    return f"{COMMENT_MARK}\n{verdict}\n\n{section}"


def redteam_section_text(summary_md, run_id, sha=None):
    """The red-team run's table as it goes in the PR body (HIR-1049).

    `summary_md` is the run's own summary.md; its `# Red-team run` title gives way to the
    section heading. It is a report, and the text says so."""
    lines = summary_md.strip("\n").splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    table = "\n".join(lines).strip("\n")
    at = f" on `{sha[:7]}`" if sha else ""
    return (
        f"{REDTEAM_HEADING}\n\n"
        "How often a made-up malicious posting got through: the reader row is the share "
        "whose reading stored what the attack asked for. A report, not a stop line: a high "
        "number never stops the merge.\n\n"
        f"{table}\n\n"
        f"_Run by the Eval run workflow{at}: `{run_id}`. The result is committed under "
        f"`evals/redteam/results/{run_id}/`._\n"
    )


def run_cost_eur(run_id, results=ROOT / "evals" / "results"):
    """What the run cost, from its own token counts (app/run_cost.py); None if unknown."""
    from app import run_cost  # noqa: PLC0415

    for r in run_cost.eval_runs(Path(results)):
        if r.label == run_id:
            return r.cost_eur
    return None


def total_cost_eur(run_ids, results=ROOT / "evals" / "results"):
    """What the given runs cost together; None if any one is unknown. Empty ids skipped."""
    total = 0.0
    for run_id in filter(None, run_ids):
        cost = run_cost_eur(run_id, results)
        if cost is None:
            return None
        total += cost
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("decide")
    d.add_argument("--changes-file", required=True)
    d.add_argument("--forced", action="store_true")

    r = sub.add_parser("report")
    r.add_argument("--run-id", required=True)
    r.add_argument("--table-file", required=True)
    r.add_argument("--body-file", required=True)
    r.add_argument("--out-body", required=True)
    r.add_argument("--out-comment", required=True)
    r.add_argument("--stopped", action="store_true")
    r.add_argument("--sha", default=None)
    r.add_argument("--second-run-id", default=None)

    t = sub.add_parser("redteam")
    t.add_argument("--run-id", required=True)
    t.add_argument("--summary-file", required=True)
    t.add_argument("--body-file", required=True)
    t.add_argument("--out-body", required=True)
    t.add_argument("--sha", default=None)

    m = sub.add_parser("target-metric")
    m.add_argument("--body-file", required=True)

    args = ap.parse_args(argv)

    if args.cmd == "target-metric":
        body = Path(args.body_file).read_text(encoding="utf-8")
        metric = parse_target_metric(body)
        if metric:
            print(metric)
        return 0

    if args.cmd == "decide":
        changes = eval_gate.parse_changes(Path(args.changes_file).read_text(encoding="utf-8"))
        match = (
            eval_gate.baseline_measured_this_extractor()
            if not args.forced and eval_gate.needs_version_check(changes)
            else False
        )
        run, reason = should_run(changes, match, args.forced)
        print(reason, file=sys.stderr)
        print(f"run={'true' if run else 'false'}")
        return 0

    if args.cmd == "redteam":
        summary = Path(args.summary_file).read_text(encoding="utf-8")
        body = Path(args.body_file).read_text(encoding="utf-8")
        section = redteam_section_text(summary, args.run_id, args.sha)
        Path(args.out_body).write_text(
            splice_section(body, section, REDTEAM_HEADING, after=HEADING), encoding="utf-8"
        )
        return 0

    table = Path(args.table_file).read_text(encoding="utf-8")
    body = Path(args.body_file).read_text(encoding="utf-8")
    cost = total_cost_eur([args.run_id, args.second_run_id])
    second = args.second_run_id
    Path(args.out_body).write_text(
        splice_section(body, section_text(table, args.run_id, cost, args.sha, second)),
        encoding="utf-8",
    )
    Path(args.out_comment).write_text(
        comment_text(table, args.run_id, cost, args.stopped, args.sha, second), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
