"""Read-only posting audits for HIR-156, HIR-35, and HIR-682.

Does NOT write to the database, delete rows, call a model, or touch the network.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.queries import _READ_NOT_LEGACY, MIN_TEXT_CHARS, open_clause  # noqa: E402
from app.sources import registry  # noqa: E402

BOARD_SOURCES = frozenset(registry.BOARD_SOURCES)
REMOTE_EU_RE = re.compile(
    r"\bremote\b.{0,80}\b(?:eu|europe|european|germany|deutschland|emea)\b"
    r"|\b(?:eu|europe|european|germany|deutschland|emea)\b.{0,80}\bremote\b",
    re.I | re.S,
)


def _skills_for_job(conn: sqlite3.Connection, job_id: int) -> tuple[list[str], list[str]]:
    rows = conn.execute(
        "SELECT skill_id, requirement FROM skill_mention WHERE job_id = ? ORDER BY requirement, skill_id",
        (job_id,),
    ).fetchall()
    req = [r["skill_id"] for r in rows if r["requirement"] == "required"]
    nice = [r["skill_id"] for r in rows if r["requirement"] == "nice_to_have"]
    return req, nice


def _places_for_job(conn: sqlite3.Connection, job_id: int) -> list[str]:
    return [
        r["place"]
        for r in conn.execute(
            "SELECT place FROM job_place WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def _sources_for_job(conn: sqlite3.Connection, job_id: int) -> list[str]:
    return sorted(
        {
            r["source"]
            for r in conn.execute("SELECT source FROM job_source WHERE job_id = ?", (job_id,))
        }
    )


def _compact(text: str, limit: int) -> str:
    s = " ".join((text or "").split())
    return s if len(s) <= limit else s[:limit] + " …[truncated]"


def _hir156_thin_sf(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    lines = ["### HIR-156: Thin San Francisco postings (< 7 required skills)"]
    for company in ("OpenAI", "Anthropic"):
        rows = conn.execute(
            f"""
            SELECT j.id, j.company, j.title, j.description_text,
                   (SELECT count(*) FROM skill_mention sm WHERE sm.job_id = j.id AND sm.requirement = 'required') AS req_cnt
            FROM job j
            JOIN job_place jp ON jp.job_id = j.id
            WHERE ({open_sql})
              AND j.duplicate_of IS NULL
              AND {_READ_NOT_LEGACY}
              AND length(j.description_text) >= ?
              AND jp.place = 'San Francisco'
              AND lower(j.company) = lower(?)
              AND j.description_text IS NOT NULL
              AND (SELECT count(*) FROM skill_mention sm WHERE sm.job_id = j.id AND sm.requirement = 'required') < 7
            ORDER BY length(j.description_text) DESC, j.id
            LIMIT 5
            """,
            [*open_params, MIN_TEXT_CHARS, company],
        ).fetchall()
        lines.append(f"\n#### {company} ({len(rows)} sampled)")
        for r in rows:
            req, nice = _skills_for_job(conn, r["id"])
            lines.append(
                f"\n[job={r['id']}] {r['company']} — {r['title']} | len={len(r['description_text'])} | "
                f"req({len(req)})={req} | nice({len(nice)})={nice}"
            )
            lines.append(_compact(r["description_text"], 1400))
    return lines


def _hir35_practices_sample(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.description_text
        FROM job j
        WHERE ({open_sql})
          AND j.duplicate_of IS NULL
          AND j.description_text IS NOT NULL
          AND length(j.description_text) >= 500
        ORDER BY j.id
        """,
        open_params,
    ).fetchall()
    lines = [f"\n### HIR-35: 30-posting work-practice sample (from {len(rows)} open jobs)"]
    if not rows:
        return lines
    step = max(1, len(rows) // 30)
    sample = rows[::step][:30]
    req_hdr = re.compile(
        r"(requirements?|qualifications?|what you.{0,20}bring|what we.{0,20}look|your profile|anforderungen|was du mitbringst)",
        re.I,
    )
    for r in sample:
        text = r["description_text"] or ""
        m = req_hdr.search(text)
        excerpt = text[max(0, m.start() - 40) : m.start() + 550] if m else text[:550]
        lines.append(f"[job={r['id']}] {r['company']} — {r['title']} | {_compact(excerpt, 550)}")
    return lines


def _hir682_remote_eu_company_pages(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT j.id, j.company, j.title, j.first_seen, j.location_raw, j.description_text
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND j.first_seen >= '2026-12-01'
          AND j.description_text IS NOT NULL
        ORDER BY j.first_seen DESC, j.id
        """
    ).fetchall()
    hits = []
    for r in rows:
        srcs = _sources_for_job(conn, r["id"])
        if not any(s in BOARD_SOURCES for s in srcs):
            continue
        m = REMOTE_EU_RE.search(r["description_text"] or "")
        if not m:
            continue
        places = _places_for_job(conn, r["id"])
        snippet = _compact(
            r["description_text"][
                max(0, m.start() - 60) : min(len(r["description_text"]), m.end() + 80)
            ],
            180,
        )
        hits.append(
            (
                r["first_seen"][:10],
                r["id"],
                r["company"],
                r["title"],
                srcs,
                places,
                r["location_raw"],
                snippet,
            )
        )
    lines = [
        f"\n### HIR-682: Company-page remote EU/Europe/Germany postings since 2026-12-01 ({len(hits)} hits)"
    ]
    for day, jid, company, title, srcs, places, loc, snippet in hits[:40]:
        lines.append(
            f"- {day} job={jid} {company} — {title} | src={srcs} | places={places} | loc={loc!r} | match={snippet!r}"
        )
    return lines


def run_audit(path: str) -> list[str]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = db.connect_readonly(path)
    try:
        lines = []
        lines += _hir156_thin_sf(conn, now)
        lines += _hir35_practices_sample(conn, now)
        lines += _hir682_remote_eu_company_pages(conn)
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
