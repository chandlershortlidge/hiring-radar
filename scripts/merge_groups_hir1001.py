"""Fold eight copies of five openings into the job that stays listed (HIR-1001).

The daily audit of 2026-12-17 found five openings listed two to four times: the same text
under a reworded title (CFO Insights, HRtechX, BaFin), rewritten by a job board (BaFin), or under the parent company's and the
subsidiary's name (Axon / Dedrone, Nebius / Tavily). Both texts of every pair were read. The
duplicate rules rightly do not see them: "AI Engineer" and "AI Engineer, Growth" look exactly
like two sibling roles (HIR-776), and across two company names the texts must be near-identical
(HIR-538). So the pairs are named here, one by one.

CFO Insights and HRtechX stay two jobs, one each: the decision of 2026-12-01 (HIR-538) joins
two employers' postings only when the texts are near-identical, and these are 77% the same.

Does: for each pair, re-read both rows and fold the copy into the kept job
(`app.repair.merge_jobs`, retire=True): its links, places and log move over, its skill reading
is dropped, the kept job's seen window widens, and the copy's row stays, marked as a duplicate.
The kept job's own link stays first, because Apply and the daily link check use the first one
(HIR-968): when the copy was found earlier, the kept link is dated one second before it. When
only the copy recorded that German is asked for, the kept job takes that over (BaFin: both
texts require C1, but the kept job's reading missed it).

A pair is skipped, with the reason, and nothing of it changes, when a row is missing or already
a retired copy, a company name is not the one read, the texts no longer match (`floor`,
`phrase`), a place taken off one of the two is still on the other, or the kept job would not
be open afterwards. Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, or touch a job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/merge_groups_hir1001.py            # dry run
    uv run python scripts/merge_groups_hir1001.py --apply
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402
from app.repair import merge_jobs  # noqa: E402

_STAMP = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Pair:
    keep: int
    copy: int
    keep_company: str
    copy_company: str
    # Least share of the shorter text's three-word runs the longer one must hold. Set below
    # what the pair measured on 2026-12-17 (the number in each comment), because stored text
    # can differ a little from what the site serves (HIR-939).
    floor: float
    # Words both texts must hold, for a copy its board rewrote: the share alone is then low.
    phrase: str | None = None


_BAFIN = "Bundesanstalt für Finanzdienstleistungsaufsicht"
# The unit hiring. On 2026-12-17 these words stood in no open job but the four BaFin ones below.
_BAFIN_UNIT = "Künstliche Intelligenz, Datenbanken und -analyse"
PAIRS = (
    Pair(4421, 4422, "CFO Insights", "CFO Insights", 0.9),  # 0.997; 4421's reading has a skill
    Pair(4426, 4427, "HRtechX", "HRtechX", 0.9),  # 1.0
    Pair(3989, 2636, _BAFIN, f"{_BAFIN} (Bafin)", 0.9),  # 0.992; 3989 is the fuller text
    # Two boards' rewrites of 3989: same unit, three duties, requirements and benefits.
    Pair(3989, 3448, _BAFIN, f"{_BAFIN} (Bafin)", 0.3, _BAFIN_UNIT),  # 0.39
    Pair(3989, 3991, _BAFIN, f"{_BAFIN} (Bafin)", 0.3, _BAFIN_UNIT),  # 0.367
    Pair(1386, 1654, "Axon", "Dedrone", 0.65),  # 0.743; a board's summary of 1386
    Pair(1386, 4211, "Axon", "Axon Enterprise", 0.65),  # 0.743; the same summary
    Pair(1220, 3363, "Nebius", "Tavily", 0.75),  # 0.84; only the company intro differs
)


def _is_open(conn: sqlite3.Connection, job_id: int, now: str) -> bool:
    rule, params = open_clause(now)
    return bool(
        conn.execute(f"SELECT 1 FROM job j WHERE j.id = ? AND {rule}", [job_id, *params]).fetchone()
    )


def _places(conn: sqlite3.Connection, job_id: int, table: str = "job_place") -> set[str]:
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id = ?", (job_id,))}


def _first_link(conn: sqlite3.Connection, job_id: int):
    return conn.execute(
        "SELECT id, url, first_seen FROM job_source WHERE job_id = ? AND url IS NOT NULL"
        " AND url != '' ORDER BY first_seen, id LIMIT 1",
        (job_id,),
    ).fetchone()


def _why_not(conn: sqlite3.Connection, p: Pair, rows: dict) -> str | None:
    """The reason this pair may not be folded, or None. Reads only."""
    for i in (p.keep, p.copy):
        if i not in rows:
            return f"job #{i} is not in the database"
    if rows[p.copy]["duplicate_of"] == p.keep:
        return f"already one job (#{p.copy} is retired into #{p.keep})"
    for i in (p.keep, p.copy):
        if (into := rows[i]["duplicate_of"]) is not None:
            return f"#{i} is already retired into #{into}"
    for i, name in ((p.keep, p.keep_company), (p.copy, p.copy_company)):
        if dedup.company_key(rows[i]["company"]) != dedup.company_key(name):
            return f"#{i} is now listed under {rows[i]['company']}, not {name}"
    texts = [clean_posting_text(rows[i]["description_text"] or "") for i in (p.keep, p.copy)]
    if min(len(dedup.shingles(t)) for t in texts) < dedup.MIN_CONTAINED:
        return "a text is too short to compare"
    if (same := dedup.containment(*texts)) < p.floor:
        return f"the texts no longer match ({same:.0%} shared, {p.floor:.0%} needed)"
    if p.phrase and any(dedup.title_key(p.phrase) not in dedup.title_key(t) for t in texts):
        return f"the texts do not both say '{p.phrase}'"
    for a, b in ((p.keep, p.copy), (p.copy, p.keep)):
        if clash := _places(conn, a, "job_place_removed") & _places(conn, b):
            return f"{sorted(clash)} was taken off #{a} but is still on #{b}"
    if _first_link(conn, p.keep) is None:
        return f"#{p.keep} has no link of its own"
    return None


def _keep_link_first(conn: sqlite3.Connection, keep: int, own, copy_link) -> None:
    """Date the kept job's own link one second before the copy's when the copy's is not
    already later. Moving the kept link back, not the copy's forward, keeps every link's
    first_seen at or before its last_seen. The job's own first_seen goes back with it, so the
    job's seen window still covers every link (app/invariants.py "seen-covers-sightings",
    HIR-1083)."""
    if copy_link is None or own["first_seen"] < copy_link["first_seen"]:
        return
    earlier = (datetime.strptime(copy_link["first_seen"], _STAMP) - timedelta(seconds=1)).strftime(
        _STAMP
    )
    conn.execute("UPDATE job_source SET first_seen = ? WHERE id = ?", (earlier, own["id"]))
    conn.execute("UPDATE job SET first_seen = min(first_seen, ?) WHERE id = ?", (earlier, keep))


def fold_pair(conn: sqlite3.Connection, p: Pair, now: str) -> tuple[bool, str]:
    """(folded, line) for one pair. Writes but never commits; a skipped pair writes nothing."""
    head = f"#{p.copy} -> #{p.keep}"
    rows = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, company, title, description_text, duplicate_of,"
            " german, german_basis, german_signal FROM job WHERE id IN (?, ?)",
            (p.keep, p.copy),
        )
    }
    if reason := _why_not(conn, p, rows):
        return False, f"{head}: skipped, {reason}"
    keep, copy = rows[p.keep], rows[p.copy]
    own, copy_link = _first_link(conn, p.keep), _first_link(conn, p.copy)
    # A savepoint opened outside a transaction would commit on release: open one first, so
    # the dry run's rollback still undoes every fold.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT fold")
    _keep_link_first(conn, p.keep, own, copy_link)
    german = ""
    if keep["german"] is None and copy["german"] is not None:
        conn.execute(
            "UPDATE job SET german = ?, german_basis = ?, german_signal = ? WHERE id = ?",
            (copy["german"], copy["german_basis"], copy["german_signal"], p.keep),
        )
        german = f"; German: not mentioned -> {copy['german']}"
    merge_jobs(conn, p.keep, p.copy, retire=True)
    still_open = _is_open(conn, p.keep, now)
    if not still_open:
        conn.execute("ROLLBACK TO fold")
    conn.execute("RELEASE fold")
    if not still_open:
        return False, f"{head}: skipped, #{p.keep} would not be open afterwards"
    return True, (
        f"{head}: {copy['company']} · {copy['title']} → merged into {keep['company']} ·"
        f" {keep['title']}; places {sorted(_places(conn, p.keep))}; first link"
        f" {_first_link(conn, p.keep)['url']}{german}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    folded = 0
    for p in PAIRS:
        did, line = fold_pair(conn, p, now)
        folded += did
        print(line)
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} copies folded")
    else:
        conn.rollback()
        print(f"\ndry run: {folded} of {len(PAIRS)} copies would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
