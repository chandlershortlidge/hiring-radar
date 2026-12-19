"""Find the panel run to compare against ("before/after") and copy its summary.json
(HIR-1016, HIR-1195). Called by .github/workflows/synthetic-panel.yml in both jobs.

    uv run python -m evals.synthetic_panel.previous --store store/synthetic-panel \
        --out previous.json [--before <run id>]

Picks the newest run (by its numeric folder name, older than --before when given) that
finished and has scores. A run whose scoring failed also says "complete", but it has no
scores, so it is skipped: comparing against it would give "the earlier run did not rate
this page" for every page (HIR-1195).

Does NOT: write anything but --out, and nothing at all when no run qualifies.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def has_scores(summary: dict) -> bool:
    return (
        summary.get("status") == "complete"
        and bool(summary.get("pages_result"))
        and not summary.get("scoring_error")
    )


def find(store: Path, before: int | None = None) -> Path | None:
    runs = [
        p
        for p in store.glob("*/summary.json")
        if p.parent.name.isdigit() and (before is None or int(p.parent.name) < before)
    ]
    for p in sorted(runs, key=lambda p: int(p.parent.name), reverse=True):
        try:
            summary = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if has_scores(summary):
            return p
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--before", type=int, default=None)
    args = ap.parse_args(argv)
    p = find(args.store, args.before)
    if p is None:
        print("no earlier finished run with scores")
        return 0
    shutil.copy(p, args.out)
    print(f"previous run: {p.parent.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
