"""Read-only live DB audit for HIR-1326, HIR-1327, HIR-1328, HIR-1330, HIR-1214, and HIR-475.

Does NOT write to the database, remove rows, call a model, or re-read jobs.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.queries import LEGACY_VERSION, MIN_TEXT_CHARS, open_clause  # noqa: E402

HIR1326_TARGET_IDS = (95, 705, 706)
HIR1328_TARGET_IDS = (1073, 1122)
HIR1214_TARGET_IDS = (1063, 393, 2856, 2814)
HIR1214_MAX_DESC_CHARS = 10000


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


def _safe_json_str(text: str) -> str:
    """Encode as a single-line JSON string with no raw linebreaks or unescaped backticks."""
    return (
        json.dumps(text, ensure_ascii=False)
        .replace("`", "\\u0060")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sightings_for(
    conn: sqlite3.Connection, job_ids: list[int]
) -> dict[int, list[tuple[str, str]]]:
    if not job_ids:
        return {}
    marks = ",".join("?" * len(job_ids))
    rows = conn.execute(
        f"SELECT job_id, source, coalesce(url, '') AS url FROM job_source "
        f"WHERE job_id IN ({marks}) ORDER BY id",
        job_ids,
    ).fetchall()
    out: dict[int, list[tuple[str, str]]] = {jid: [] for jid in job_ids}
    for r in rows:
        out[r["job_id"]].append((r["source"], r["url"]))
    return out


def _places_for(conn: sqlite3.Connection, job_ids: list[int]) -> dict[int, list[str]]:
    if not job_ids:
        return {}
    marks = ",".join("?" * len(job_ids))
    rows = conn.execute(
        f"SELECT job_id, place FROM job_place WHERE job_id IN ({marks}) ORDER BY place",
        job_ids,
    ).fetchall()
    out: dict[int, list[str]] = {jid: [] for jid in job_ids}
    for r in rows:
        out[r["job_id"]].append(r["place"])
    return out


def _hir1326_blank_company(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    marks = ",".join("?" * len(HIR1326_TARGET_IDS))
    rows = conn.execute(
        f"""
        SELECT j.id, j.title, j.company, j.city, j.first_seen, j.last_seen,
               j.duplicate_of, j.description_text,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.id IN ({marks})
           OR ((j.company IS NULL OR trim(j.company) = '') AND j.duplicate_of IS NULL)
        ORDER BY j.id
        """,
        [*open_params, *HIR1326_TARGET_IDS],
    ).fetchall()
    lines = [f"### HIR-1326: blank company & target jobs = {len(rows)}"]
    found_ids = {r["id"] for r in rows}
    missing = [jid for jid in HIR1326_TARGET_IDS if jid not in found_ids]
    if missing:
        lines.append(f"- missing target ids: {missing}")
    sample = rows[:30]
    sightings = _sightings_for(conn, [r["id"] for r in sample])
    for r in sample:
        urls = [f"{src}:{url}" if url else src for src, url in sightings.get(r["id"], [])]
        dup_note = f" duplicate_of={r['duplicate_of']}" if r["duplicate_of"] is not None else ""
        snippet = _one_line(r["description_text"])[:300]
        lines.append(
            f"- id={r['id']} status={r['status']}{dup_note} company={r['company']!r} "
            f"city={r['city']!r} title={_one_line(r['title'])!r} "
            f"first_seen={r['first_seen']} last_seen={r['last_seen']}"
        )
        lines.append(f"  urls={urls}")
        lines.append(f"  desc[:300]={snippet!r}")
    if len(rows) > len(sample):
        lines.append(f"- ... ({len(rows) - len(sample)} more rows omitted)")
    return lines


def _hir1327_remote_and_city(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.location_raw,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND EXISTS (SELECT 1 FROM job_place r WHERE r.job_id = j.id AND r.place = ?)
          AND EXISTS (SELECT 1 FROM job_place c WHERE c.job_id = j.id AND c.place != ?)
        ORDER BY j.id
        """,
        [*open_params, geo.REMOTE_EU, geo.REMOTE_EU],
    ).fetchall()
    by_status = Counter(r["status"] for r in rows)
    lines = [
        f"### HIR-1327: remote-or-office jobs = {len(rows)} "
        f"(open={by_status.get('open', 0)}, closed={by_status.get('closed', 0)})"
    ]
    sample = rows[:15]
    places = _places_for(conn, [r["id"] for r in sample])
    for r in sample:
        lines.append(
            f"- id={r['id']} status={r['status']} company={_one_line(r['company'])!r} "
            f"title={_one_line(r['title'])!r} places={places.get(r['id'], [])} "
            f"location_raw={_one_line(r['location_raw'])!r}"
        )
    if len(rows) > len(sample):
        lines.append(f"- ... ({len(rows) - len(sample)} more rows omitted)")
    return lines


def _hir1328_remote_is_eu(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    marks = ",".join("?" * len(HIR1328_TARGET_IDS))
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.city, j.location_raw, j.description_text,
               j.duplicate_of,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.id IN ({marks})
        ORDER BY j.id
        """,
        [*open_params, *HIR1328_TARGET_IDS],
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    sightings = _sightings_for(conn, list(by_id))
    places = _places_for(conn, list(by_id))
    lines = [f"### HIR-1328: remote-is-eu target jobs = {len(rows)}/{len(HIR1328_TARGET_IDS)}"]
    for jid in HIR1328_TARGET_IDS:
        r = by_id.get(jid)
        if r is None:
            lines.append(f"- id={jid}: not found")
            continue
        urls = [url for _, url in sightings.get(jid, []) if url]
        url_candidates = urls or [None]
        computed = [
            (u, geo.places_of(r["location_raw"], r["title"], r["description_text"] or "", u))
            for u in url_candidates
        ]
        ww = geo.worldwide_remote(r["title"], r["description_text"])
        dup_note = f" duplicate_of={r['duplicate_of']}" if r["duplicate_of"] is not None else ""
        lines.append(
            f"- id={jid} status={r['status']}{dup_note} company={_one_line(r['company'])!r} "
            f"title={_one_line(r['title'])!r}"
        )
        lines.append(
            f"  city={r['city']!r} location_raw={_one_line(r['location_raw'])!r} "
            f"places={places.get(jid, [])} worldwide_remote={ww}"
        )
        lines.append(f"  urls={urls}")
        lines.append(f"  geo.places_of={computed}")
        lines.append(f"  desc[:500]={_one_line(r['description_text'])[:500]!r}")
    return lines


def _hir1330_read_no_skills(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"""
        SELECT j.id, j.family, j.title, length(j.description_text) AS desc_len,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND j.read_version IS NOT NULL
          AND j.read_version != ?
          AND length(j.description_text) >= ?
          AND NOT EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id)
        ORDER BY j.id
        """,
        [*open_params, LEGACY_VERSION, MIN_TEXT_CHARS],
    ).fetchall()
    by_status = Counter(r["status"] for r in rows)
    by_group = Counter((r["status"], r["family"] or "(none)") for r in rows)
    lines = [
        f"### HIR-1330: read-has-skills violations = {len(rows)} "
        f"(open={by_status.get('open', 0)}, closed={by_status.get('closed', 0)})"
    ]
    for (status, family), count in sorted(by_group.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"- group status={status} family={family}: {count}")
    for r in rows[:10]:
        lines.append(
            f"  sample id={r['id']} family={r['family']!r} status={r['status']} "
            f"len={r['desc_len']} title={_one_line(r['title'])[:90]!r}"
        )
    if len(rows) > 10:
        lines.append(f"  ... ({len(rows) - 10} more rows omitted)")
    return lines


def _hir1214_misread_goldens(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    marks = ",".join("?" * len(HIR1214_TARGET_IDS))
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.description_text,
               length(coalesce(j.description_text, '')) AS desc_len,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.id IN ({marks})
        """,
        [*open_params, *HIR1214_TARGET_IDS],
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    lines = [f"### HIR-1214: misread golden candidates = {len(rows)}/{len(HIR1214_TARGET_IDS)}"]
    for jid in HIR1214_TARGET_IDS:
        r = by_id.get(jid)
        if r is None:
            lines.append(f"- id={jid}: not found")
            continue
        raw = (r["description_text"] or "").strip()
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        truncated = len(raw) > HIR1214_MAX_DESC_CHARS
        body = raw[:HIR1214_MAX_DESC_CHARS]
        lines.append(
            f"#### job={jid} status={r['status']} len={r['desc_len']} "
            f"truncated={'true' if truncated else 'false'} sha256={digest} "
            f"company={_one_line(r['company'])!r} title={_one_line(r['title'])!r}"
        )
        lines.append(f"  text={_safe_json_str(body)}")
    return lines


def _hir475_fde_proposed_skills(conn: sqlite3.Connection) -> list[str]:
    total_fde = conn.execute(
        "SELECT count(*) FROM job WHERE duplicate_of IS NULL AND family = 'forward-deployed-engineer'"
    ).fetchone()[0]
    rows = conn.execute(
        """
        SELECT lower(trim(p.label)) AS norm_label,
               count(DISTINCT p.job_id) AS job_count,
               count(*) AS mention_count
        FROM proposed_skill p
        JOIN job j ON j.id = p.job_id
        WHERE j.duplicate_of IS NULL
          AND j.family = 'forward-deployed-engineer'
          AND p.status = 'pending'
          AND trim(coalesce(p.label, '')) != ''
        GROUP BY norm_label
        ORDER BY job_count DESC, norm_label ASC
        LIMIT 30
        """
    ).fetchall()
    lines = [
        f"### HIR-475: forward-deployed-engineer total_jobs={total_fde} "
        f"top_pending_proposed_skills={len(rows)}"
    ]
    for r in rows:
        lines.append(
            f"- {_one_line(r['norm_label'])}: jobs={r['job_count']} mentions={r['mention_count']}"
        )
    return lines


def run_audit_conn(conn: sqlite3.Connection, *, now: str | None = None) -> list[str]:
    ts = now or _utc_now()
    lines: list[str] = []
    lines += _hir1326_blank_company(conn, ts) + [""]
    lines += _hir1327_remote_and_city(conn, ts) + [""]
    lines += _hir1328_remote_is_eu(conn, ts) + [""]
    lines += _hir1330_read_no_skills(conn, ts) + [""]
    lines += _hir1214_misread_goldens(conn, ts) + [""]
    lines += _hir475_fde_proposed_skills(conn)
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
