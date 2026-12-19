"""List every stored pair of jobs whose duplicate verdict changes between two versions of
the duplicate rules (HIR-1177).

Why: a change to the title rules can merge two roles or split one job on postings nobody
wrote a test for. This reads every pair of stored jobs at one employer (open and closed)
and prints each pair where the old rules and the new ones disagree, so the change is read
pair by pair before it merges.

Does: load the old rules from a file (`--before`, default: `app/dedup.py` as it is on
`--ref`, read with git) and the new ones from this checkout's `app/dedup.py`; for each pair
at one company, ask both whether it is one posting, the way the duplicate check does (no
title-only pass under a name that posts for many employers; the lower bar for a
recruiter's own board). One line per changed pair, then the counts.

Does NOT: write anything, call a model, or compare pairs across two company names (the
rules for those did not change in HIR-1177).

    HIRING_RADAR_DB=copy.db uv run python scripts/compare_dedup_pairs_hir1177.py
    HIRING_RADAR_DB=copy.db uv run python scripts/compare_dedup_pairs_hir1177.py --before old_dedup.py
"""

import argparse
import importlib.util
import itertools
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, dedup  # noqa: E402
from app.employer import is_recruiter_board, posts_for_many  # noqa: E402
from app.repair import clean_posting_text  # noqa: E402


def load_rules(path: Path):
    spec = importlib.util.spec_from_file_location("dedup_before", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verdict(rules, company: str, a, b) -> bool:
    """`rules.is_same_posting` called as `find_match` calls it at one company."""
    many = posts_for_many(company) or posts_for_many(b["company"])
    board = rules.RECRUITER_SAME_TITLE if is_recruiter_board(company) else None
    return rules.is_same_posting(
        a["title"] or "",
        a["text"],
        b["title"] or "",
        b["text"],
        rules.THRESHOLD,
        not many,
        same_title_threshold=board,
    )


def changed_pairs(conn, before, after):
    """(job a, job b, old verdict, new verdict) for every pair at one company that differs,
    and the number of pairs compared."""
    by_company: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT id, company, title, description_text FROM job ORDER BY id"):
        key = dedup.company_key(r["company"])
        if key:
            by_company.setdefault(key, []).append(
                {
                    "id": r["id"],
                    "company": r["company"],
                    "title": r["title"],
                    "text": clean_posting_text(r["description_text"] or ""),
                }
            )
    out, n = [], 0
    for jobs in by_company.values():
        for a, b in itertools.combinations(jobs, 2):
            n += 1
            old = verdict(before, a["company"], a, b)
            new = verdict(after, a["company"], a, b)
            if old != new:
                out.append((a, b, old, new))
    return out, n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--before", type=Path, help="the old app/dedup.py (default: from --ref)")
    ap.add_argument("--ref", default="origin/main", help="git ref holding the old rules")
    args = ap.parse_args(argv)
    before_path = args.before
    if before_path is None:
        src = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{args.ref}:app/dedup.py"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        tmp = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False)
        tmp.write(src)
        tmp.close()
        before_path = Path(tmp.name)
    conn = db.connect_readonly(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    pairs, n = changed_pairs(conn, load_rules(before_path), dedup)
    for a, b, old, new in pairs:
        word = "now ONE job" if new else "now TWO jobs"
        print(f"#{a['id']} {a['company']} · {a['title']}  /  #{b['id']} {b['title']}: {word}")
    print(f"\n{len(pairs)} of {n} stored pairs at one employer change")
    return 0


if __name__ == "__main__":
    sys.exit(main())
