"""Read-only live checks for HIR-418, HIR-131, HIR-327, and HIR-1023 steps 1-2.

Does NOT write to the database, delete rows, call a model, or re-read jobs.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, flags, reread_cost, sources  # noqa: E402
from app.queries import open_clause  # noqa: E402
from app.sources import arbeitsagentur  # noqa: E402


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def _hir418_boards(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT id, source, company, url, recorded_at FROM board_to_add WHERE ticket IS NULL ORDER BY id"
    ).fetchall()
    lines = [f"### HIR-418: board_to_add WHERE ticket IS NULL = {len(rows)}"]
    for r in rows[:20]:
        lines.append(
            f"- id={r['id']} source={r['source']} company={_one_line(r['company'])} "
            f"url={_one_line(r['url'])} recorded={r['recorded_at']}"
        )
    return lines


def _hir131_datadog(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT DISTINCT job_id, label, raw_text, status
        FROM proposed_skill
        WHERE lower(trim(label)) = 'datadog' OR lower(raw_text) LIKE '%datadog%'
        ORDER BY job_id
        """
    ).fetchall()
    job_ids = sorted({r["job_id"] for r in rows})
    lines = [
        f"### HIR-131: proposed_skill datadog distinct jobs = {len(job_ids)} (rows={len(rows)})"
    ]
    for r in rows[:15]:
        quote = _one_line(r["raw_text"])[:140]
        lines.append(f"- job={r['job_id']} status={r['status']} label={r['label']!r}: {quote}")
    return lines


def _hir327_flags(conn: sqlite3.Connection) -> list[str]:
    parsed = flags.open_flags(conn)
    lines = [f"### HIR-327: open job_flag rows = {len(parsed)}"]
    if not parsed:
        return lines
    report = [_one_line(line) for line in flags.report_lines(parsed)]
    lines += report[:60]
    if len(report) > 60:
        lines.append(f"- ... ({len(report) - 60} more lines omitted)")
    return lines


def _hir1023_arbeitsagentur(
    conn: sqlite3.Connection,
    *,
    fetch_details=None,
    max_seconds: float = 240.0,
    max_jobs: int = 200,
) -> list[str]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"""
        SELECT j.id, j.title, j.company, j.description_text, min(s.source_job_id) AS source_job_id
        FROM job j
        JOIN job_source s ON s.job_id = j.id
        WHERE ({open_sql})
          AND j.duplicate_of IS NULL
          AND s.source = 'arbeitsagentur'
          AND s.source_job_id IS NOT NULL
          AND trim(s.source_job_id) != ''
        GROUP BY j.id
        ORDER BY j.id
        """,
        open_params,
    ).fetchall()
    lines = [f"### HIR-1023: open arbeitsagentur jobs = {len(rows)}"]
    if len(rows) > max_jobs:
        lines.append(f"- capped at max_jobs={max_jobs} of {len(rows)} open jobs")
    started = time.monotonic()
    if fetch_details is None:

        def fetch_details(refnr: str):
            remaining = max(1, min(30, int(max_seconds - (time.monotonic() - started))))
            return sources.fetch_json(
                arbeitsagentur.details_url(refnr),
                headers=arbeitsagentur.HEADERS,
                timeout=remaining,
            )

    checked = 0
    skipped = 0
    truncated: list[tuple[int, int, int, str]] = []
    errors = 0
    for r in rows[:max_jobs]:
        if time.monotonic() - started >= max_seconds:
            lines.append(f"- stopped at time cap ({max_seconds:.0f}s) after {checked} jobs")
            break
        checked += 1
        try:
            details = fetch_details(r["source_job_id"])
            listing = {"refnr": r["source_job_id"], "stellenangebotsTitel": r["title"]}
            posting = arbeitsagentur.parse(listing, details)
        except Exception as exc:  # noqa: BLE001
            errors += 1
            if errors <= 5:
                lines.append(
                    f"- fetch error job={r['id']} refnr={r['source_job_id']}: {_one_line(str(exc))}"
                )
            continue
        if posting is None:
            skipped += 1
            continue
        stored = r["description_text"] or ""
        fresh = posting.description_text or ""
        # Truncation happened when a stray '<' cut off the tail of the stored text.
        if "<" in fresh and len(fresh) > len(stored) + 20:
            truncated.append((r["id"], len(stored), len(fresh), _one_line(r["title"])))
    cost = reread_cost.cost_of_reading(conn, len(truncated))
    lines.append(
        f"- checked={checked}/{len(rows)} skipped={skipped} errors={errors} likely_truncated={len(truncated)}"
    )
    lines.append(
        f"- reread_cost for {len(truncated)} jobs: eur={cost.eur_total:.2f} "
        f"(measured={'yes' if cost.measured else 'no'}, model={cost.model})"
    )
    for jid, s_len, f_len, title in truncated[:25]:
        lines.append(f"  - job={jid}: stored={s_len} fresh={f_len} title={title[:70]!r}")
    return lines


def run_audit(path: str, *, fetch_details=None, max_seconds: float = 240.0) -> list[str]:
    conn = db.connect_readonly(path)
    try:
        lines = []
        lines += _hir418_boards(conn) + [""]
        lines += _hir131_datadog(conn) + [""]
        lines += _hir327_flags(conn) + [""]
        lines += _hir1023_arbeitsagentur(conn, fetch_details=fetch_details, max_seconds=max_seconds)
    finally:
        conn.close()
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (read-only audit)",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only audit; nothing modified")
        return 0
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing measured")
        return 2
    try:
        lines = run_audit(path)
    except sqlite3.OperationalError as e:
        print(f"could not read database at {path}: {e}")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
