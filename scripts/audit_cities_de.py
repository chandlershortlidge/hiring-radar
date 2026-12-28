"""Read-only live DB audit for HIR-351, HIR-360, HIR-399, and job counts by extractor version.

Does NOT write to the database, remove rows, call a model, or re-read jobs.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.queries import open_clause  # noqa: E402

HIR351_CITIES: tuple[str, ...] = ("Austin", "Boston", "London", "Amsterdam")
HIR360_CITIES: tuple[str, ...] = ("Seattle", "Los Angeles", "Chicago", "San Jose")

CITY_PROPOSED_LIMIT = 35
GLOBAL_PROPOSED_LIMIT = 40
MIN_PROPOSED_JOBS = 3
MAX_VERSION_ROWS = 25
DE_SAMPLE_LIMIT = 15
RECENT_DAYS = 30

# HIR-399: Data Engineer candidate title patterns (word-bounded, case-insensitive).
_DE_INCLUDE_RE = re.compile(
    r"\bdata[\s-]+engineers?\b"
    r"|\banalytics[\s-]+engineers?\b"
    r"|\betl\b"
    r"|\bdata[\s-]+pipeline[\s-]+engineers?\b"
    r"|\bdata[\s-]+platform[\s-]+engineers?\b"
    r"|\bdateningenieur(?:in|e|innen)?\b",
    re.IGNORECASE,
)
_DE_EXCLUDE_RE = re.compile(
    r"\bdata[\s-]+analysts?\b"
    r"|\bdata[\s-]+scientists?\b"
    r"|\bbi[\s-]+analysts?\b"
    r"|\b(?:pre[\s-]?)?sales\b",
    re.IGNORECASE,
)


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split()).replace("`", "'")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cutoff_iso(now: str, days: int) -> str:
    dt = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (dt - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def is_de_candidate(title: str | None) -> bool:
    """Return True if a job title matches the HIR-399 Data Engineer candidate pattern."""
    if not title:
        return False
    return bool(_DE_INCLUDE_RE.search(title)) and not bool(_DE_EXCLUDE_RE.search(title))


def _section_job_counts(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    totals = conn.execute(
        f"""
        SELECT
            sum(CASE WHEN j.duplicate_of IS NULL THEN 1 ELSE 0 END) AS live_total,
            sum(CASE WHEN j.duplicate_of IS NULL AND ({open_sql}) THEN 1 ELSE 0 END) AS open_total,
            sum(CASE WHEN j.duplicate_of IS NOT NULL THEN 1 ELSE 0 END) AS retired_total
        FROM job j
        """,
        open_params,
    ).fetchone()

    read_summary = conn.execute(
        """
        SELECT
            sum(CASE WHEN j.read_version IS NULL THEN 1 ELSE 0 END) AS read_null,
            sum(CASE WHEN j.read_version = 'legacy' THEN 1 ELSE 0 END) AS read_legacy,
            sum(CASE WHEN j.read_version IS NOT NULL AND j.read_version != 'legacy' THEN 1 ELSE 0 END) AS read_other,
            sum(CASE WHEN coalesce(j.read_version, '') != coalesce(j.extracted_version, '') THEN 1 ELSE 0 END) AS differs
        FROM job j
        WHERE j.duplicate_of IS NULL
        """
    ).fetchone()

    version_rows = conn.execute(
        f"""
        SELECT
            coalesce(j.extracted_version, '(null)') AS version,
            count(*) AS total,
            sum(CASE WHEN ({open_sql}) THEN 1 ELSE 0 END) AS open_count
        FROM job j
        WHERE j.duplicate_of IS NULL
        GROUP BY version
        ORDER BY total DESC, version ASC
        """,
        open_params,
    ).fetchall()

    live_total = totals["live_total"] or 0
    open_total = totals["open_total"] or 0
    closed_total = live_total - open_total
    retired_total = totals["retired_total"] or 0

    lines = [
        "=== JOB COUNTS BY STATUS & EXTRACTOR_VERSION ===",
        (
            f"live_jobs={live_total} "
            f"(open={open_total}, closed={closed_total}) "
            f"| retired_duplicates={retired_total}"
        ),
        (
            f"read_version: null={read_summary['read_null'] or 0} "
            f"legacy={read_summary['read_legacy'] or 0} "
            f"other={read_summary['read_other'] or 0} "
            f"(differs_from_extracted={read_summary['differs'] or 0})"
        ),
    ]
    for r in version_rows[:MAX_VERSION_ROWS]:
        row_open = r["open_count"] or 0
        row_closed = r["total"] - row_open
        lines.append(
            f"- {_one_line(r['version'])}: total={r['total']} open={row_open} closed={row_closed}"
        )
    if len(version_rows) > MAX_VERSION_ROWS:
        lines.append(f"- ... ({len(version_rows) - MAX_VERSION_ROWS} more versions omitted)")
    return lines


def _section_city_proposed_skills(
    conn: sqlite3.Connection,
    now: str,
    *,
    header: str,
    cities: tuple[str, ...],
) -> list[str]:
    open_sql, open_params = open_clause(now)
    city_marks = ",".join("?" * len(cities))

    # Distinct live/open jobs across the 4-city cohort and per city.
    cohort_totals = conn.execute(
        f"""
        SELECT
            count(DISTINCT j.id) AS total_jobs,
            count(DISTINCT CASE WHEN ({open_sql}) THEN j.id END) AS open_jobs
        FROM job j
        JOIN job_place jp ON jp.job_id = j.id
        WHERE j.duplicate_of IS NULL
          AND jp.place IN ({city_marks})
        """,
        [*open_params, *cities],
    ).fetchone()

    per_city_rows = conn.execute(
        f"""
        SELECT
            jp.place,
            count(DISTINCT j.id) AS total_jobs,
            count(DISTINCT CASE WHEN ({open_sql}) THEN j.id END) AS open_jobs
        FROM job j
        JOIN job_place jp ON jp.job_id = j.id
        WHERE j.duplicate_of IS NULL
          AND jp.place IN ({city_marks})
        GROUP BY jp.place
        """,
        [*open_params, *cities],
    ).fetchall()
    per_city_map = {r["place"]: (r["total_jobs"], r["open_jobs"] or 0) for r in per_city_rows}
    city_counts_str = ", ".join(
        f"{city}={per_city_map.get(city, (0, 0))[0]}/{per_city_map.get(city, (0, 0))[1]}"
        for city in cities
    )

    all_ge3_count = conn.execute(
        f"""
        SELECT count(*) FROM (
            SELECT lower(trim(p.label)) AS norm_label
            FROM proposed_skill p
            JOIN job j ON j.id = p.job_id
            JOIN job_place jp ON jp.job_id = j.id
            WHERE j.duplicate_of IS NULL
              AND p.status = 'pending'
              AND trim(coalesce(p.label, '')) != ''
              AND jp.place IN ({city_marks})
            GROUP BY norm_label
            HAVING count(DISTINCT p.job_id) >= ?
        )
        """,
        [*cities, MIN_PROPOSED_JOBS],
    ).fetchone()[0]

    top_rows = conn.execute(
        f"""
        SELECT
            lower(trim(p.label)) AS norm_label,
            count(DISTINCT p.job_id) AS job_count,
            count(DISTINCT CASE WHEN ({open_sql}) THEN p.job_id END) AS open_count
        FROM proposed_skill p
        JOIN job j ON j.id = p.job_id
        JOIN job_place jp ON jp.job_id = j.id
        WHERE j.duplicate_of IS NULL
          AND p.status = 'pending'
          AND trim(coalesce(p.label, '')) != ''
          AND jp.place IN ({city_marks})
        GROUP BY norm_label
        HAVING job_count >= ?
        ORDER BY job_count DESC, open_count DESC, norm_label ASC
        LIMIT ?
        """,
        [*open_params, *cities, MIN_PROPOSED_JOBS, CITY_PROPOSED_LIMIT],
    ).fetchall()

    breakdown: dict[str, list[tuple[str, int]]] = defaultdict(list)
    if top_rows:
        labels = [r["norm_label"] for r in top_rows]
        label_marks = ",".join("?" * len(labels))
        city_skill_rows = conn.execute(
            f"""
            SELECT
                lower(trim(p.label)) AS norm_label,
                jp.place,
                count(DISTINCT p.job_id) AS city_jobs
            FROM proposed_skill p
            JOIN job j ON j.id = p.job_id
            JOIN job_place jp ON jp.job_id = j.id
            WHERE j.duplicate_of IS NULL
              AND p.status = 'pending'
              AND lower(trim(p.label)) IN ({label_marks})
              AND jp.place IN ({city_marks})
            GROUP BY norm_label, jp.place
            ORDER BY city_jobs DESC, jp.place ASC
            """,
            [*labels, *cities],
        ).fetchall()
        for r in city_skill_rows:
            breakdown[r["norm_label"]].append((r["place"], r["city_jobs"]))

    lines = [
        header,
        (
            f"jobs={cohort_totals['total_jobs'] or 0} (open={cohort_totals['open_jobs'] or 0}) "
            f"| {city_counts_str} | pending>={MIN_PROPOSED_JOBS}: {len(top_rows)}/{all_ge3_count}"
        ),
    ]
    for r in top_rows:
        lbl = r["norm_label"]
        parts = ", ".join(f"{place}={cnt}" for place, cnt in breakdown.get(lbl, []))
        lines.append(
            f"- {_one_line(lbl)}: jobs={r['job_count']} open={r['open_count'] or 0} ({parts})"
        )
    return lines


def _section_global_proposed_skills(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    counts = conn.execute(
        """
        SELECT
            count(*) AS total_labels,
            sum(CASE WHEN job_count >= ? THEN 1 ELSE 0 END) AS ge3_labels
        FROM (
            SELECT
                lower(trim(p.label)) AS norm_label,
                count(DISTINCT p.job_id) AS job_count
            FROM proposed_skill p
            JOIN job j ON j.id = p.job_id
            WHERE j.duplicate_of IS NULL
              AND p.status = 'pending'
              AND trim(coalesce(p.label, '')) != ''
            GROUP BY norm_label
        )
        """,
        (MIN_PROPOSED_JOBS,),
    ).fetchone()

    top_rows = conn.execute(
        f"""
        SELECT
            lower(trim(p.label)) AS norm_label,
            count(DISTINCT p.job_id) AS job_count,
            count(DISTINCT CASE WHEN ({open_sql}) THEN p.job_id END) AS open_count
        FROM proposed_skill p
        JOIN job j ON j.id = p.job_id
        WHERE j.duplicate_of IS NULL
          AND p.status = 'pending'
          AND trim(coalesce(p.label, '')) != ''
        GROUP BY norm_label
        HAVING job_count >= ?
        ORDER BY job_count DESC, open_count DESC, norm_label ASC
        LIMIT ?
        """,
        [*open_params, MIN_PROPOSED_JOBS, GLOBAL_PROPOSED_LIMIT],
    ).fetchall()

    fam_breakdown: dict[str, list[tuple[str, int]]] = defaultdict(list)
    if top_rows:
        labels = [r["norm_label"] for r in top_rows]
        label_marks = ",".join("?" * len(labels))
        fam_rows = conn.execute(
            f"""
            SELECT
                lower(trim(p.label)) AS norm_label,
                coalesce(j.family, '(none)') AS family,
                count(DISTINCT p.job_id) AS fam_jobs
            FROM proposed_skill p
            JOIN job j ON j.id = p.job_id
            WHERE j.duplicate_of IS NULL
              AND p.status = 'pending'
              AND lower(trim(p.label)) IN ({label_marks})
            GROUP BY norm_label, family
            ORDER BY fam_jobs DESC, family ASC
            """,
            labels,
        ).fetchall()
        for r in fam_rows:
            fam_breakdown[r["norm_label"]].append((r["family"], r["fam_jobs"]))

    lines = [
        f"=== GLOBAL TOP {GLOBAL_PROPOSED_LIMIT} PENDING PROPOSED SKILLS (>= {MIN_PROPOSED_JOBS} jobs) ===",
        (
            f"pending_labels_total={counts['total_labels'] or 0} "
            f"pending_labels_ge{MIN_PROPOSED_JOBS}={counts['ge3_labels'] or 0} "
            f"showing={len(top_rows)}"
        ),
    ]
    for r in top_rows:
        lbl = r["norm_label"]
        fams = fam_breakdown.get(lbl, [])
        shown_fams = ", ".join(f"{fam}={cnt}" for fam, cnt in fams[:4])
        if len(fams) > 4:
            shown_fams += f", +{len(fams) - 4} more"
        lines.append(
            f"- {_one_line(lbl)}: jobs={r['job_count']} open={r['open_count'] or 0} ({shown_fams})"
        )
    return lines


def _section_hir399_data_engineer(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    cutoff_30d = _cutoff_iso(now, RECENT_DAYS)

    rows = conn.execute(
        f"""
        SELECT
            j.id,
            j.title,
            j.family,
            j.city,
            j.last_seen,
            CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND j.title IS NOT NULL
          AND trim(j.title) != ''
        """,
        open_params,
    ).fetchall()

    matched = [r for r in rows if is_de_candidate(r["title"])]
    by_status = Counter(r["status"] for r in matched)
    by_family: dict[str, Counter[str]] = defaultdict(Counter)
    for r in matched:
        fam = r["family"] or "(none)"
        by_family[fam][r["status"]] += 1

    lines = [
        "=== HIR-399: DATA ENGINEER CANDIDATE JOBS ===",
        (
            f"matched_stored_jobs={len(matched)} "
            f"(open={by_status.get('open', 0)}, closed={by_status.get('closed', 0)})"
        ),
    ]

    for fam, counts in sorted(
        by_family.items(),
        key=lambda kv: (-(kv[1]["open"] + kv[1]["closed"]), kv[0]),
    ):
        o = counts.get("open", 0)
        c = counts.get("closed", 0)
        lines.append(f"- family={fam}: total={o + c} open={o} closed={c}")

    # Prioritize open jobs, then most recently seen, then highest id.
    samples = sorted(
        matched,
        key=lambda r: (r["status"] == "open", r["last_seen"] or "", r["id"]),
        reverse=True,
    )[:DE_SAMPLE_LIMIT]

    lines.append(f"top_samples ({len(samples)}/{len(matched)}):")
    for r in samples:
        lines.append(
            f"  - id={r['id']} status={r['status']} family={r['family'] or '(none)'} "
            f"city={_one_line(r['city']) or '(none)'} title={_one_line(r['title'])[:100]!r}"
        )

    if _table_exists(conn, "dropped_posting"):
        dp = conn.execute(
            """
            SELECT
                count(*) AS total,
                sum(CASE WHEN dropped_at >= ? THEN 1 ELSE 0 END) AS recent
            FROM dropped_posting
            """,
            (cutoff_30d,),
        ).fetchone()
        lines.append(
            f"dropped_posting: total={dp['total'] or 0} last_{RECENT_DAYS}d={dp['recent'] or 0} "
            "(schema has no title column; ingest title-filter drops are not persisted to SQLite)"
        )
    else:
        lines.append("dropped_posting: table not present")

    if _table_exists(conn, "url_check"):
        uc_rows = conn.execute(
            """
            SELECT checked_at, url, diagnosis, reason_detail
            FROM url_check
            WHERE reason = 'title_filter'
            """
        ).fetchall()
        uc_recent = sum(1 for r in uc_rows if (r["checked_at"] or "") >= cutoff_30d)
        uc_de_total = 0
        uc_de_recent = 0
        for r in uc_rows:
            url_path = urlparse(r["url"] or "").path
            blob = " ".join(part for part in (r["diagnosis"], r["reason_detail"], url_path) if part)
            if is_de_candidate(blob):
                uc_de_total += 1
                if (r["checked_at"] or "") >= cutoff_30d:
                    uc_de_recent += 1
        lines.append(
            f"url_check(title_filter): total={len(uc_rows)} last_{RECENT_DAYS}d={uc_recent} "
            f"de_matches={uc_de_total} (last_{RECENT_DAYS}d={uc_de_recent})"
        )
    else:
        lines.append("url_check: table not present")

    return lines


def run_audit_conn(conn: sqlite3.Connection, *, now: str | None = None) -> list[str]:
    ts = now or _utc_now()
    lines: list[str] = []
    lines += _section_job_counts(conn, ts) + [""]
    lines += _section_city_proposed_skills(
        conn,
        ts,
        header="=== HIR-351: PROPOSED SKILLS (Austin, Boston, London, Amsterdam) ===",
        cities=HIR351_CITIES,
    ) + [""]
    lines += _section_city_proposed_skills(
        conn,
        ts,
        header="=== HIR-360: PROPOSED SKILLS (Seattle, Los Angeles, Chicago, San Jose) ===",
        cities=HIR360_CITIES,
    ) + [""]
    lines += _section_global_proposed_skills(conn, ts) + [""]
    lines += _section_hir399_data_engineer(conn, ts)
    return lines


def run_audit(path: str, *, now: str | None = None) -> list[str]:
    conn = db.connect_readonly(path)
    try:
        return run_audit_conn(conn, now=now)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--db",
        default=None,
        help="path to SQLite database (defaults to HIRING_RADAR_DB or data/hiring-radar.db)",
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (read-only audit)",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only audit; nothing modified")
        return 0
    path = args.db or os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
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
