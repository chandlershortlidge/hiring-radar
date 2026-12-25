"""Read-only employer-concentration audit for the incubating software-engineer track (HIR-1300).

Checks each collected city against the launch-readiness gate: top-3 employer share <= 20%
(`app.admin.MAX_TOP3_EMPLOYER_SHARE`). Any city above 20% (or with 0 postings) is marked HOLD
so it stays off the public SWE launch until mainstream non-AI company boards dilute the skew.

Does NOT: modify the database, call any model, or change app/scope.py. Compatible with
.github/workflows/repair.yml (dry run prints the audit; `--apply` is a read-only no-op).

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/swe_readiness_audit.py
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import admin, scope  # noqa: E402

TRACK = "software-engineer"


def format_report(
    rows: list[admin.EmployerSkew],
    max_top3_share: float = admin.MAX_TOP3_EMPLOYER_SHARE,
    track: str = TRACK,
) -> str:
    """Plain-text table of per-city employer concentration and PASS/HOLD launch gate verdict."""
    limit_pct = max_top3_share * 100
    lines = [
        f"Employer concentration audit for `{track}` (launch gate: top-3 share <= {limit_pct:.0f}%):",
        "",
        f"{'Place':16s} | {'Postings':>8s} | {'Employers':>9s} | {'Top-3 %':>7s} | {'Gate':6s} | Top 3 employers",
        "-" * 96,
    ]
    passed = 0
    held = 0
    for r in rows:
        if r.passes:
            passed += 1
        else:
            held += 1
        verdict = "PASS" if r.passes else "HOLD"
        share_str = f"{r.top3_share * 100:6.1f}%" if r.postings else "    n/a"
        top3_str = ", ".join(f"{name} ({cnt})" for name, cnt in r.top3) or "none"
        lines.append(
            f"{r.place:16s} | {r.postings:8d} | {r.employers:9d} | {share_str} | {verdict:6s} | {top3_str}"
        )
    lines.append("")
    lines.append(
        f"Summary: {passed} place(s) PASS, {held} place(s) HOLD (top-3 > {limit_pct:.0f}% or empty)."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="read-only report (no writes performed; flag accepted for repair.yml compatibility)",
    )
    ap.add_argument(
        "--track",
        default=TRACK,
        help=f"career track to audit (default: {TRACK})",
    )
    ap.add_argument(
        "--max-top3-share",
        type=float,
        default=admin.MAX_TOP3_EMPLOYER_SHARE,
        help=f"maximum allowed top-3 employer share as a fraction (default: {admin.MAX_TOP3_EMPLOYER_SHARE})",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only audit: nothing to apply (use dry run output).")
        return 0
    db_path = Path(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = admin.track_employer_skew(
            conn, args.track, places=scope.places(), max_top3_share=args.max_top3_share
        )
    finally:
        conn.close()
    print(format_report(rows, max_top3_share=args.max_top3_share, track=args.track))
    return 0


if __name__ == "__main__":
    sys.exit(main())
