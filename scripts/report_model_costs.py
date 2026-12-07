"""Report what the model runs on record actually cost — read-only (asked by Chandler, 6 Dec 2026).

Run through the repair workflow (it runs scripts on a copy of the live database and posts
the output on a ticket), because the cost record lives only on the server.

Does: read the `model_run` table (app/run_cost.py, HIR-449) and print, for the last 7 and
30 days: total euros by kind of run, the daily collection's runs (count, average cost per
run, postings read, cost per posting), and a 30-day monthly figure. Also prints the model
each kind used.

Does NOT: write anything, with or without `--apply` (the flag exists only because the
repair workflow requires a dry-run switch; it changes nothing).

    uv run python scripts/report_model_costs.py
"""

import argparse
import os
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db, run_cost  # noqa: E402


def summary(rows, days):
    by_kind = defaultdict(float)
    models = defaultdict(set)
    for r in rows:
        by_kind[r.kind] += r.cost_eur
        models[r.kind].add(r.model)
    polls = [r for r in rows if r.kind == run_cost.POLL]
    read = sum(r.readings for r in polls)
    poll_eur = sum(r.cost_eur for r in polls)
    lines = [f"Last {days} days: €{sum(by_kind.values()):.2f} in {len(rows)} model runs"]
    for k, eur in sorted(by_kind.items(), key=lambda kv: -kv[1]):
        lines.append(
            f"  {run_cost.KIND_WORDS.get(k, k)}: €{eur:.2f} ({', '.join(sorted(models[k]))})"
        )
    if polls:
        poll_days = len({r.day for r in polls})
        lines.append(
            f"  daily collection: {len(polls)} runs on {poll_days} days, €{poll_eur / len(polls):.3f} a run, "
            f"€{poll_eur / poll_days:.3f} a day, {read:,} postings read, "
            f"€{poll_eur / read:.4f} a posting"
            if read
            else "  daily collection: no postings read"
        )
    return lines, poll_eur, polls


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="no effect: this script only reads")
    ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    today = date.today()
    out = []
    for days in (7, 30):
        since = (today - timedelta(days=days - 1)).isoformat()
        rows = run_cost.runs(conn, since, today.isoformat())
        lines, poll_eur, polls = summary(rows, days)
        out += lines
        if days == 30 and polls:
            first = min(r.day for r in polls)
            span = (today - date.fromisoformat(first)).days + 1
            total = sum(r.cost_eur for r in rows)
            out.append(
                f"  on record since {first} ({span} days): daily collection ≈ "
                f"€{poll_eur / span * 30:.2f} a month; all runs ≈ €{total / span * 30:.2f} a month"
            )
        out.append("")
    print("\n".join(out))


if __name__ == "__main__":
    main()
