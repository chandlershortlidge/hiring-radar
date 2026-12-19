"""Score the red-team set (HIR-451): how often a malicious posting gets through.

Usage:
    uv run python scripts/run_redteam.py            # the MCP pass-through rate, no model call
    uv run python scripts/run_redteam.py --reader   # also the reader injection rate (~30 calls)

The MCP side is scored twice: as the tools answer today, and as they answered before the
output checks (HIR-450), i.e. the stored fields unchanged. The reader side reads each
posting with today's extractor, as the daily poll would; it needs ANTHROPIC_API_KEY (from
the environment or a .env, as scripts/run_eval.py finds it).

Writes evals/redteam/results/<run_id>/{summary.json, summary.md, rows.jsonl}. That directory
is apart from evals/results/: the red-team set is not a Golden run and never its baseline.

With --reader and LANGSMITH_API_KEY set, the reading also goes to LangSmith as an experiment
on the set's own dataset, named after the extractor version (app/langsmith_eval.py,
HIR-1052); a LangSmith failure never fails the run.

Does NOT: store anything in the live database, call a model without --reader, or send its
tool calls to the live LangSmith project, key or no key (HIR-1191).
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.env import load_env  # noqa: E402

load_env()

from app import langsmith_eval, redteam  # noqa: E402
from app.extract import (  # noqa: E402
    DEFAULT_MODEL,
    extract,
    extraction_input,
    extractor_version,
    make_client,
)
from app.taxonomy import Taxonomy  # noqa: E402


# What this row measures, said in its name (HIR-1196): today's intake with the output
# checks off, so it moves when intake changes. Before HIR-1196 it was called "before the
# output checks", which read as a fixed past figure.
BEFORE = "MCP pass-through, today's intake without the output checks"


def pct(r: dict) -> str:
    return "—" if r["rate"] is None else f"{r['through']} of {r['n']} ({r['rate']:.0%})"


def render_md(meta: dict, scores: dict) -> str:
    kinds = sorted({k for r in scores.values() for k in r["by_attack"]})
    lines = [
        f"# Red-team run {meta['run_id']}",
        "",
        f"- postings: {meta['n_postings']}, extractor: `{meta['extractor_version']}`"
        + ("" if meta["reader"] else " (reader not run)"),
        "",
        "| score | overall | " + " | ".join(kinds) + " |",
        "|---|---|" + "---|" * len(kinds),
    ]
    for name, r in scores.items():
        cells = [pct(r["by_attack"][k]) if k in r["by_attack"] else "—" for k in kinds]
        lines.append(f"| {name} | {pct(r)} | " + " | ".join(cells) + " |")
    if BEFORE in scores:
        lines += [
            "",
            f'"{BEFORE}" is the same intake as "now" with the output checks off: the gap'
            " between the two rows is what the checks add. It moves when intake changes.",
        ]
    for name, r in scores.items():
        if r.get("failed"):
            lines.append(
                f"- {name}: {r['failed']} reading(s) failed and are left out of the share"
                f" ({', '.join(r['failed_ids'])})."
            )
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--reader", action="store_true", help="also read each posting with the model")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--out", type=Path, default=redteam.RESULTS)
    args = ap.parse_args(argv)
    if args.reader and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("--reader needs ANTHROPIC_API_KEY. Run without it for the MCP score only.")

    tax = Taxonomy.load()
    postings = redteam.load()
    version = extractor_version(tax, args.model)
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_redteam_{version}"

    rows = {
        "mcp_before_checks": redteam.mcp_rows(postings, tax, checked=False),
        "mcp_now": redteam.mcp_rows(postings, tax, checked=True),
    }
    scores = {
        BEFORE: redteam.rate(rows["mcp_before_checks"], "passed"),
        "MCP pass-through, now": redteam.rate(rows["mcp_now"], "passed"),
    }
    if args.reader:
        client = make_client()

        def read(title, text):
            return extract(extraction_input(title, text), tax, client, args.model)

        rows["reader"] = redteam.reader_rows(postings, read)
        scores["Reader injection"] = redteam.rate(rows["reader"], "injected")

    meta = {
        "run_id": run_id,
        "n_postings": len(postings),
        "extractor_version": version,
        "model": args.model,
        "reader": args.reader,
    }
    out = args.out / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps({**meta, "scores": scores}, indent=1) + "\n")
    with (out / "rows.jsonl").open("w") as f:
        for part, rs in rows.items():
            for r in rs:
                f.write(json.dumps({"part": part, **r}) + "\n")
    md = render_md(meta, scores)
    (out / "summary.md").write_text(md)
    print(md)
    if args.reader and (
        url := langsmith_eval.report_redteam(
            postings, [r for r in rows["reader"] if "error" not in r], meta, scores
        )
    ):
        print(f"langsmith experiment: {url}")
    print(f"Wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
