"""Zero-API-cost repair (HIR-1144, HIR-888): re-parse dropped degree/German fields from logs.

Why: Before HIR-1144, `_quoted()` rejected valid quotes when the posting used typographic
apostrophes/quotes (`’`, `‘`, `ʼ`, `´`, `“`, `”`) or markdown bold (`**`), and `parse_german` /
`parse_degree` silently dropped enum values wrapped in stray quotes (e.g. `'"required"'`).
The model already returned those fields in `extraction_log.raw_output`; re-parsing the logged
answers recovers them for €0 without calling any model API.

Does: scans open jobs (`app.queries.open_clause`) where `degree IS NULL` or `german IS NULL`,
finds the latest `extraction_log` row whose `extractor_version == job.read_version` (when set
and not `'legacy'`), verifies `input_sha256` matches today's `extraction_input(title, text)`,
and re-runs `parse_degree` / `parse_german`. With `--apply`, updates ONLY the NULL
`degree, degree_requirement, degree_or_equivalent, degree_signal` and/or
`german, german_basis, german_signal` columns inside one transaction.

Does NOT: call a model or external API, touch skills/seniority/production/versions/any other
column, re-read closed/retired/dead-link jobs, trust stale `input_sha256` logs, overwrite
already-populated degree/German columns, or delete any row. Dry-run opens the DB read-only.

Undo: set the updated columns back to NULL for the listed job ids (the dry run prints every
change before anything is written).

    uv run python scripts/reparse_dropped_quotes_hir1144.py            # dry run
    uv run python scripts/reparse_dropped_quotes_hir1144.py --apply
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.extract import Degree, German, extraction_input, parse_degree, parse_german  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import LEGACY_VERSION, open_clause  # noqa: E402

MAX_DETAIL_LINES = 300
SIGNAL_PREVIEW_CHARS = 100


def _input_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_raw_output(raw_output: str | None) -> dict | None:
    if not isinstance(raw_output, str) or not raw_output.strip():
        return None
    try:
        parsed = json.loads(raw_output)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _preview(text: str | None) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= SIGNAL_PREVIEW_CHARS:
        return flat
    return flat[: SIGNAL_PREVIEW_CHARS - 1] + "…"


def _candidates(conn: sqlite3.Connection, now: str) -> list[sqlite3.Row]:
    rule, params = open_clause(now)
    return conn.execute(
        "SELECT j.id, j.company, j.title, j.description_text, j.read_version,"
        " j.degree, j.german"
        f" FROM job j WHERE {rule} AND (j.degree IS NULL OR j.german IS NULL)"
        " ORDER BY j.id",
        params,
    ).fetchall()


def _matching_log(
    conn: sqlite3.Connection, job_id: int, read_version: str | None
) -> sqlite3.Row | None:
    if not read_version or read_version == LEGACY_VERSION:
        return None
    return conn.execute(
        "SELECT id, raw_output, input_sha256"
        " FROM extraction_log"
        " WHERE job_id = ? AND extractor_version = ?"
        " ORDER BY id DESC LIMIT 1",
        (job_id, read_version),
    ).fetchone()


def repair(
    conn: sqlite3.Connection, now: str, apply: bool = False
) -> tuple[list[str], dict[str, int]]:
    """Find (and when `apply=True`, write) recovered degree/German values from matching logs."""
    rows = _candidates(conn, now)
    stats = {
        "candidates": len(rows),
        "degree_repaired": 0,
        "german_repaired": 0,
        "skipped_no_log": 0,
        "skipped_stale_hash": 0,
        "skipped_bad_log": 0,
        "rows_deleted": 0,
    }
    degree_updates: list[tuple[int, Degree]] = []
    german_updates: list[tuple[int, German]] = []
    detail_lines: list[str] = []

    for row in rows:
        log = _matching_log(conn, row["id"], row["read_version"])
        if log is None:
            stats["skipped_no_log"] += 1
            continue

        ext_in = extraction_input(row["title"], row["description_text"] or "")
        if not log["input_sha256"] or log["input_sha256"] != _input_sha256(ext_in):
            stats["skipped_stale_hash"] += 1
            continue

        data = _parse_raw_output(log["raw_output"])
        if data is None:
            stats["skipped_bad_log"] += 1
            continue

        company = (row["company"] or "").strip()[:32]
        title = (row["title"] or "").strip()[:48]

        if row["degree"] is None:
            deg = parse_degree(data, ext_in)
            if deg.level is not None:
                degree_updates.append((row["id"], deg))
                stats["degree_repaired"] += 1
                detail_lines.append(
                    f"#{row['id']} [{company} · {title}] degree: None -> "
                    f"{deg.level}/{deg.requirement} or_equiv={deg.or_equivalent} "
                    f"signal={_preview(deg.signal)!r}"
                )

        if row["german"] is None:
            ger = parse_german(data, ext_in)
            if ger.requirement is not None:
                german_updates.append((row["id"], ger))
                stats["german_repaired"] += 1
                detail_lines.append(
                    f"#{row['id']} [{company} · {title}] german: None -> "
                    f"{ger.requirement}/{ger.basis} signal={_preview(ger.signal)!r}"
                )

    if apply and (degree_updates or german_updates):
        with conn:
            for job_id, deg in degree_updates:
                conn.execute(
                    "UPDATE job"
                    " SET degree = ?, degree_requirement = ?,"
                    "     degree_or_equivalent = ?, degree_signal = ?"
                    " WHERE id = ?",
                    (
                        deg.level,
                        deg.requirement,
                        int(deg.or_equivalent),
                        deg.signal,
                        job_id,
                    ),
                )
            for job_id, ger in german_updates:
                conn.execute(
                    "UPDATE job SET german = ?, german_basis = ?, german_signal = ? WHERE id = ?",
                    (ger.requirement, ger.basis, ger.signal, job_id),
                )

    mode = "apply" if apply else "dry run"
    lines = [f"HIR-1144 reparse dropped degree/German quotes ({mode}, as of {now})"]
    if len(detail_lines) > MAX_DETAIL_LINES:
        lines.extend(detail_lines[:MAX_DETAIL_LINES])
        lines.append(f"... ({len(detail_lines) - MAX_DETAIL_LINES} more changes omitted)")
    else:
        lines.extend(detail_lines)
    lines.extend(
        [
            "",
            f"candidates: {stats['candidates']}",
            f"degree_repaired: {stats['degree_repaired']}",
            f"german_repaired: {stats['german_repaired']}",
            f"skipped_no_log: {stats['skipped_no_log']}",
            f"skipped_stale_hash: {stats['skipped_stale_hash']}",
            f"skipped_bad_log: {stats['skipped_bad_log']}",
            f"rows_deleted: {stats['rows_deleted']}",
        ]
    )
    return lines, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--db",
        default=os.environ.get("HIRING_RADAR_DB") or "data/hiring-radar.db",
        help="path to SQLite database (default: $HIRING_RADAR_DB or data/hiring-radar.db)",
    )
    ap.add_argument("--apply", action="store_true", help="write updates (default: dry run)")
    args = ap.parse_args(argv)
    if not Path(args.db).exists():
        print(f"no database at {args.db}; nothing changed")
        return 2
    conn = db.connect(args.db) if args.apply else db.connect_readonly(args.db)
    try:
        lines, _ = repair(conn, now_iso(), apply=args.apply)
        prefix = "" if args.apply else "[dry run] "
        for line in lines:
            print(prefix + line if line else "")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
