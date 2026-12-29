"""Read-only live DB audit of full-length read jobs with zero stored skills (HIR-1330).

Inspects every non-legacy, live (`duplicate_of IS NULL`), full-length
(`length(description_text) >= 400`) read job with zero rows in `skill_mention`
(matching `app.invariants.read_with_no_skills` / Rule 18) and prints:

  1. Exact counts by `status` (open vs closed) x `family` x `extracted_version`
     (plus `read_version`, `unreadable_version`, and `blank_extractions` rollups).
  2. `extraction_log` diagnostics (when the table exists) classifying why each job
     ended with zero skills (`empty_skills_list`, `has_raw_skills_all_dropped`,
     `has_proposed_skills`, `null_or_unparseable`, or `no_log_row`).
  3. Compact diagnostic profiles (up to 15 open `ai-engineer`, `ml-engineer`,
     `data-engineer`, or `forward-deployed-engineer` zero-skill jobs, prioritizing
     IDs 424, 866, 352, 730, 938, 957 if still zero-skill) with the first 1,500
     chars of `description_text`.

Does NOT write to the database, modify rows, call a model, or re-read jobs.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.

Usage:
    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/audit_hir1330_zero_skills.py
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402
from app.extract import DEFAULT_MODEL, NEW_PREFIX, extractor_version  # noqa: E402
from app.queries import LEGACY_VERSION, MIN_TEXT_CHARS, open_clause  # noqa: E402
from app.taxonomy import Taxonomy  # noqa: E402

PRIORITY_IDS: tuple[int, ...] = (424, 866, 352, 730, 938, 957)
TARGET_FAMILIES: tuple[str, ...] = (
    "ai-engineer",
    "ml-engineer",
    "data-engineer",
    "forward-deployed-engineer",
)
PROFILE_LIMIT = 15
PREVIEW_CHARS = 1500


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_json_str(value: object) -> str:
    """Single-line JSON with no raw linebreaks or unescaped backticks (safe for Linear comments)."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("`", "\\u0060")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _current_extractor_version() -> str:
    return extractor_version(Taxonomy.load(), DEFAULT_MODEL)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table_name})")}


def _classify_raw_output(raw_output: str | None) -> tuple[str, dict]:
    """Classify an `extraction_log.raw_output` JSON payload for zero-skill diagnosis.

    Matches `app/extract.py`: reads both top-level `skills` and `summary_read.skills`
    (short-summary second read), splitting `new:`-prefixed entries (proposed skills)
    from catalog skills.
    """
    if not raw_output:
        return "null_or_unparseable", {}
    try:
        parsed = json.loads(raw_output)
    except (ValueError, TypeError):
        return "null_or_unparseable", {}
    if not isinstance(parsed, dict):
        return "null_or_unparseable", {}

    combined: list = []
    top_skills = parsed.get("skills")
    if isinstance(top_skills, list):
        combined.extend(top_skills)
    summary_read = parsed.get("summary_read")
    has_summary_read = isinstance(summary_read, dict)
    if has_summary_read:
        summary_skills = summary_read.get("skills")
        if isinstance(summary_skills, list):
            combined.extend(summary_skills)

    catalog_skills: list[str] = []
    proposed: list[str] = []
    for item in combined:
        if isinstance(item, dict):
            sid = str(item.get("skill_id") or item.get("skill") or item.get("id") or "").strip()
        else:
            sid = str(item).strip()
        if sid.lower().startswith(NEW_PREFIX):
            proposed.append(sid[len(NEW_PREFIX) :].strip() or sid)
        else:
            catalog_skills.append(sid or "?")

    info: dict = {
        "raw_skills_count": len(catalog_skills),
        "raw_proposed_count": len(proposed),
    }
    if has_summary_read:
        info["has_summary_read"] = True
    if catalog_skills:
        info["raw_skills_sample"] = catalog_skills[:5]
        return "has_raw_skills_all_dropped", info
    if proposed:
        info["raw_proposed_sample"] = proposed[:5]
        return "has_proposed_skills", info
    return "empty_skills_list", info


def fetch_zero_skill_jobs(
    conn: sqlite3.Connection,
    *,
    now: str,
) -> list[dict]:
    """Return every live, non-legacy, full-length read job with zero skill mentions (Rule 18)."""
    open_sql, open_params = open_clause(now)
    cols = _table_columns(conn, "job")
    unreadable_expr = "j.unreadable_version" if "unreadable_version" in cols else "NULL"
    blank_expr = "j.blank_extractions" if "blank_extractions" in cols else "0"
    prod_expr = "j.production" if "production" in cols else "NULL"
    prod_basis_expr = "j.production_basis" if "production_basis" in cols else "NULL"

    rows = conn.execute(
        f"""
        SELECT j.id,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status,
               j.family,
               j.company,
               j.title,
               j.description_text,
               length(coalesce(j.description_text, '')) AS description_len,
               j.extracted_version,
               j.read_version,
               {unreadable_expr} AS unreadable_version,
               {blank_expr} AS blank_extractions,
               j.seniority,
               j.seniority_basis,
               j.german,
               j.german_basis,
               j.degree,
               j.degree_requirement,
               {prod_expr} AS production,
               {prod_basis_expr} AS production_basis,
               j.last_seen
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND j.read_version IS NOT NULL
          AND j.read_version != ?
          AND coalesce(j.extracted_version, '') != ?
          AND length(coalesce(j.description_text, '')) >= ?
          AND NOT EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id)
        ORDER BY j.id ASC
        """,
        [*open_params, LEGACY_VERSION, LEGACY_VERSION, MIN_TEXT_CHARS],
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_latest_extraction_logs(
    conn: sqlite3.Connection,
    job_ids: list[int],
) -> tuple[bool, dict[int, dict], dict[int, int]]:
    """Return `(table_exists, latest_log_by_job_id, log_count_by_job_id)` for `job_ids`."""
    if not _table_exists(conn, "extraction_log"):
        return False, {}, {}
    if not job_ids:
        return True, {}, {}

    latest: dict[int, dict] = {}
    counts: dict[int, int] = {}
    # Chunk IN clauses for SQLite parameter limits.
    chunk_size = 500
    for start in range(0, len(job_ids), chunk_size):
        chunk = job_ids[start : start + chunk_size]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
            f"""
            SELECT job_id, count(*) AS n
            FROM extraction_log
            WHERE job_id IN ({marks})
            GROUP BY job_id
            """,
            chunk,
        ):
            counts[r["job_id"]] = r["n"]
        for r in conn.execute(
            f"""
            SELECT l.id, l.job_id, l.extractor_version, l.taxonomy_version,
                   l.model, l.created_at, l.raw_output
            FROM extraction_log l
            WHERE l.id IN (
                SELECT max(id) FROM extraction_log
                WHERE job_id IN ({marks})
                GROUP BY job_id
            )
            """,
            chunk,
        ):
            cls, info = _classify_raw_output(r["raw_output"])
            latest[r["job_id"]] = {
                "log_id": r["id"],
                "extractor_version": r["extractor_version"],
                "taxonomy_version": r["taxonomy_version"],
                "model": r["model"],
                "created_at": r["created_at"],
                "classification": cls,
                **info,
            }
    return True, latest, counts


def fetch_priority_status(
    conn: sqlite3.Connection,
    *,
    now: str,
    zero_ids: set[int],
) -> list[dict]:
    """Summarize the current state of `PRIORITY_IDS` (still zero-skill, resolved, or missing)."""
    open_sql, open_params = open_clause(now)
    marks = ",".join("?" * len(PRIORITY_IDS))
    rows = conn.execute(
        f"""
        SELECT j.id,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status,
               j.family,
               j.extracted_version,
               j.read_version,
               j.duplicate_of,
               length(coalesce(j.description_text, '')) AS description_len,
               (SELECT count(*) FROM skill_mention m WHERE m.job_id = j.id) AS skill_count
        FROM job j
        WHERE j.id IN ({marks})
        """,
        [*open_params, *PRIORITY_IDS],
    ).fetchall()
    by_id = {r["id"]: dict(r) for r in rows}
    out = []
    for jid in PRIORITY_IDS:
        r = by_id.get(jid)
        if r is None:
            out.append({"id": jid, "state": "missing"})
            continue
        if jid in zero_ids:
            state = "still_zero_skill"
        elif r["skill_count"] > 0:
            state = "resolved_has_skills"
        elif r["duplicate_of"] is not None:
            state = "duplicate_retired"
        elif (r["description_len"] or 0) < MIN_TEXT_CHARS:
            state = "short_text"
        else:
            state = "not_in_rule18"
        out.append(
            {
                "id": jid,
                "state": state,
                "status": r["status"],
                "family": r["family"],
                "skills": r["skill_count"],
                "extracted_version": r["extracted_version"],
                "read_version": r["read_version"],
                "len": r["description_len"],
            }
        )
    return out


def select_diagnostic_profiles(
    jobs: list[dict],
    latest_logs: dict[int, dict],
    *,
    limit: int = PROFILE_LIMIT,
    preview_chars: int = PREVIEW_CHARS,
) -> list[dict]:
    """Pick up to `limit` open target-family zero-skill jobs, prioritizing `PRIORITY_IDS`."""
    target_set = set(TARGET_FAMILIES)
    open_target = [j for j in jobs if j["status"] == "open" and j["family"] in target_set]
    by_id = {j["id"]: j for j in open_target}

    chosen: list[dict] = []
    seen: set[int] = set()
    for pid in PRIORITY_IDS:
        if pid in by_id and len(chosen) < limit:
            chosen.append(by_id[pid])
            seen.add(pid)

    remaining = [j for j in open_target if j["id"] not in seen]
    remaining.sort(key=lambda j: (j.get("last_seen") or "", -j["id"]), reverse=True)
    for j in remaining:
        if len(chosen) >= limit:
            break
        chosen.append(j)

    profiles: list[dict] = []
    for j in chosen:
        desc = j.get("description_text") or ""
        profile = {
            "id": j["id"],
            "status": j["status"],
            "family": j["family"],
            "company": j["company"],
            "title": j["title"],
            "description_len": j["description_len"],
            "extracted_version": j["extracted_version"],
            "read_version": j["read_version"],
            "unreadable_version": j["unreadable_version"],
            "blank_extractions": j["blank_extractions"],
            "seniority": j["seniority"],
            "german": j["german"],
            "degree": j["degree"],
            "production": j["production"],
            "latest_log": latest_logs.get(j["id"]),
            "description_preview": desc[:preview_chars],
        }
        profiles.append(profile)
    return profiles


def run_audit_conn(
    conn: sqlite3.Connection,
    *,
    now: str | None = None,
    current_version: str | None = None,
) -> list[str]:
    """Run the full read-only zero-skill audit over `conn` and return formatted lines."""
    ts = now or _utc_now()
    live_ver = current_version or _current_extractor_version()
    jobs = fetch_zero_skill_jobs(conn, now=ts)
    zero_ids = {j["id"] for j in jobs}
    open_count = sum(1 for j in jobs if j["status"] == "open")
    closed_count = len(jobs) - open_count

    lines = [
        f"=== HIR-1330 Zero-Skill Read Jobs Audit (Rule 18, >= {MIN_TEXT_CHARS} chars, non-legacy, live) ===",
        f"timestamp={ts} current_extractor_version={live_ver} total={len(jobs)} open={open_count} closed={closed_count}",
        "",
        "=== 1. Counts by status x family x extracted_version ===",
    ]

    grouped: Counter[tuple[str, str, str, str, str]] = Counter()
    version_rollup: Counter[str] = Counter()
    unreadable_counts: Counter[str] = Counter()
    blank_nonzero = 0
    for j in jobs:
        ev = j["extracted_version"] or "<NULL>"
        rv = j["read_version"] or "<NULL>"
        uv = j["unreadable_version"] or "-"
        grouped[(j["status"], j["family"] or "<NULL>", ev, rv, uv)] += 1
        if j["extracted_version"] == live_ver:
            version_rollup["on_current_version"] += 1
        elif j["extracted_version"] is None:
            version_rollup["queued_extracted_null"] += 1
        else:
            version_rollup["stuck_on_older_version"] += 1
        if j["unreadable_version"]:
            unreadable_counts[j["unreadable_version"]] += 1
        if (j["blank_extractions"] or 0) > 0:
            blank_nonzero += 1

    if grouped:
        lines.append(
            f"{'status':<7} {'family':<26} {'extracted_version':<18} {'read_version':<18} {'unreadable':<18} {'count':>5}"
        )
        lines.append("-" * 97)
        for (status, family, ev, rv, uv), cnt in sorted(
            grouped.items(),
            key=lambda kv: (0 if kv[0][0] == "open" else 1, -kv[1], kv[0][1], kv[0][2]),
        ):
            lines.append(f"{status:<7} {family:<26} {ev:<18} {rv:<18} {uv:<18} {cnt:>5}")
    else:
        lines.append("(none)")

    lines += [
        "",
        (
            f"version_rollup: on_current({live_ver})={version_rollup['on_current_version']} "
            f"stuck_older={version_rollup['stuck_on_older_version']} "
            f"queued_null={version_rollup['queued_extracted_null']} "
            f"unreadable_set={sum(unreadable_counts.values())} "
            f"blank_extractions_gt0={blank_nonzero}"
        ),
    ]
    if unreadable_counts:
        lines.append(f"unreadable_versions: {dict(unreadable_counts.most_common())}")

    # Section 2: extraction_log diagnostics
    has_log_table, latest_logs, log_counts = fetch_latest_extraction_logs(
        conn, [j["id"] for j in jobs]
    )
    lines += ["", "=== 2. extraction_log diagnostics ==="]
    if not has_log_table:
        lines.append("extraction_log table not present in database.")
    else:
        with_logs = sum(1 for j in jobs if j["id"] in latest_logs)
        without_logs = len(jobs) - with_logs
        cls_counts: Counter[str] = Counter()
        log_ver_counts: Counter[str] = Counter()
        for j in jobs:
            info = latest_logs.get(j["id"])
            if info is None:
                cls_counts["no_log_row"] += 1
            else:
                cls_counts[info["classification"]] += 1
                log_ver_counts[info["extractor_version"] or "<NULL>"] += 1
        lines.append(
            f"jobs_with_log={with_logs}/{len(jobs)} jobs_without_log={without_logs} "
            f"total_log_rows_for_zero_jobs={sum(log_counts.values())}"
        )
        lines.append(f"latest_log_classifications={dict(cls_counts.most_common())}")
        lines.append(f"latest_log_versions={dict(log_ver_counts.most_common(10))}")

    # Priority IDs status rollup
    priority_rows = fetch_priority_status(conn, now=ts, zero_ids=zero_ids)
    lines += [
        "",
        f"=== Priority IDs check ({', '.join(map(str, PRIORITY_IDS))}) ===",
    ]
    for pr in priority_rows:
        lines.append(_safe_json_str(pr))

    # Section 3: Compact diagnostic profiles (up to 15 open target-family zero-skill jobs)
    profiles = select_diagnostic_profiles(jobs, latest_logs)
    open_target_total = sum(
        1 for j in jobs if j["status"] == "open" and j["family"] in set(TARGET_FAMILIES)
    )
    lines += [
        "",
        (
            f"=== 3. Diagnostic profiles (showing {len(profiles)}/{open_target_total} open "
            f"target-family zero-skill jobs, preview={PREVIEW_CHARS} chars) ==="
        ),
    ]
    if profiles:
        for prof in profiles:
            lines.append(_safe_json_str(prof))
    else:
        lines.append("(none)")

    return lines


def run_audit(path: str | Path, *, now: str | None = None) -> list[str]:
    conn = db.connect_readonly(path)
    try:
        return run_audit_conn(conn, now=now)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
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
        print(f"no database at {path}; nothing audited")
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
