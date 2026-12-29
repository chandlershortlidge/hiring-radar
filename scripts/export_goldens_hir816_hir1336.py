"""Read-only live DB export for HIR-816 and HIR-1336 golden & launch-check candidates.

Does NOT write to the database, modify rows, call a model, or re-read jobs.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402
from app.queries import MIN_TEXT_CHARS, open_clause  # noqa: E402

GOLDENS_DIR = ROOT / "evals" / "goldens"

HIR816_TARGET_IDS: tuple[int, ...] = (2240, 135, 3990, 4153, 4155, 2852)
HIR1336_TOTAL_TARGET = 20
HIR1336_PRIMARY_TARGET = 15
HIR1336_DIVERSE_TARGET = 5
PRIMARY_CITIES: tuple[str, ...] = ("Berlin", "New York")
DIVERSE_CITY_PRIORITY: tuple[str, ...] = (
    "Frankfurt",
    "Munich",
    "London",
    "San Francisco",
    "Remote (EU)",
)

_DE_RE = re.compile(
    r"\b(und|der|die|das|wir|mit|für|oder|sie|ihre|eine|bei|von|zu|auf|deine?|ist)\b",
    re.IGNORECASE,
)
_EN_RE = re.compile(
    r"\b(and|the|we|with|for|or|you|your|our|a|at|of|to|on|is)\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(text: str) -> str:
    """Compute SHA-256 hex digest matching `evals/goldens/*.json` `source_sha256`."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_json_str(value: object) -> str:
    """Encode as a single-line JSON value with no raw linebreaks or unescaped backticks."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("`", "\\u0060")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _is_german(text: str) -> bool:
    """True when German function words clearly outnumber English ones (same rule as new_goldens)."""
    de = len(_DE_RE.findall(text))
    en = len(_EN_RE.findall(text))
    need = min(20, max(3, len(text.split()) // 20))
    return de >= need and de > 2 * en


def load_excluded_hashes(goldens_dir: Path = GOLDENS_DIR) -> set[str]:
    """Load `source_sha256` hashes from `golden_*.json` and `excluded.json`."""
    hashes: set[str] = set()
    if not goldens_dir.is_dir():
        return hashes
    for path in sorted(goldens_dir.glob("golden_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        sha = data.get("source_sha256")
        if sha:
            hashes.add(sha)
        elif data.get("job_description"):
            hashes.add(_sha256(data["job_description"]))
    excluded_file = goldens_dir / "excluded.json"
    if excluded_file.is_file():
        excluded_data = json.loads(excluded_file.read_text(encoding="utf-8"))
        for entry in excluded_data.get("excluded", []):
            sha = entry.get("source_sha256")
            if sha:
                hashes.add(sha)
    return hashes


def _places_for(conn: sqlite3.Connection, job_ids: list[int]) -> dict[int, list[str]]:
    if not job_ids:
        return {}
    marks = ",".join("?" * len(job_ids))
    rows = conn.execute(
        f"SELECT job_id, place FROM job_place WHERE job_id IN ({marks}) ORDER BY place ASC",
        job_ids,
    ).fetchall()
    out: dict[int, list[str]] = {jid: [] for jid in job_ids}
    for r in rows:
        out[r["job_id"]].append(r["place"])
    return out


def _skill_mentions_for(conn: sqlite3.Connection, job_ids: list[int]) -> dict[int, list[dict]]:
    if not job_ids:
        return {}
    marks = ",".join("?" * len(job_ids))
    rows = conn.execute(
        f"""
        SELECT job_id, skill_id, requirement, raw_text, alternative_group
        FROM skill_mention
        WHERE job_id IN ({marks})
        ORDER BY job_id ASC, skill_id ASC, id ASC
        """,
        job_ids,
    ).fetchall()
    out: dict[int, list[dict]] = {jid: [] for jid in job_ids}
    for r in rows:
        out[r["job_id"]].append(
            {
                "skill_id": r["skill_id"],
                "requirement": r["requirement"],
                "raw_text": r["raw_text"],
                "alternative_group": r["alternative_group"],
            }
        )
    return out


def _format_job_record(
    section: str,
    row: sqlite3.Row,
    places: list[str],
    mentions: list[dict],
) -> dict:
    desc = row["description_text"] or ""
    return {
        "section": section,
        "id": row["id"],
        "company": row["company"],
        "title": row["title"],
        "city": row["city"],
        "places": places,
        "family": row["family"],
        "status": row["status"],
        "seniority": row["seniority"],
        "seniority_basis": row["seniority_basis"],
        "german": row["german"],
        "german_basis": row["german_basis"],
        "degree": row["degree"],
        "degree_requirement": row["degree_requirement"],
        "description_text": desc,
        "source_sha256": _sha256(desc),
        "skill_mentions": mentions,
    }


def _company_key(company: str | None) -> str:
    return (company or "").strip().lower()


def _candidate_rank(row: sqlite3.Row) -> tuple:
    """Higher tuple = preferred candidate (open, has stored skills, non-legacy, newest)."""
    rv = row["read_version"]
    return (
        1 if row["status"] == "open" else 0,
        1 if row["has_skills"] else 0,
        1 if (rv is not None and rv != "legacy") else 0,
        row["last_seen"] or "",
        row["id"],
    )


def _select_hir1336_candidates(
    rows: list[sqlite3.Row],
    places_by_id: dict[int, list[str]],
    excluded_hashes: set[str],
) -> tuple[list[sqlite3.Row], dict[str, int]]:
    """Select 20 stratified `data-engineer` jobs: 15 Berlin+NY + 5 diverse cities."""
    seen_hashes: set[str] = set(excluded_hashes)
    eligible: list[dict] = []
    # Sort eligible candidates deterministically by preference before deduplicating by sha256.
    for row in sorted(rows, key=_candidate_rank, reverse=True):
        desc = row["description_text"] or ""
        sha = _sha256(desc)
        if sha in seen_hashes:
            continue
        seen_hashes.add(sha)
        places = places_by_id.get(row["id"]) or ([row["city"]] if row["city"] else [])
        place_set = set(places)
        if row["city"]:
            place_set.add(row["city"])
        in_berlin = "Berlin" in place_set
        in_ny = "New York" in place_set
        is_primary = in_berlin or in_ny
        lang = "de" if _is_german(desc) else "en"
        if in_berlin and not in_ny:
            primary_city = "Berlin"
        elif in_ny and not in_berlin:
            primary_city = "New York"
        elif in_berlin and in_ny:
            primary_city = "Berlin"
        else:
            primary_city = None
            for pref in DIVERSE_CITY_PRIORITY:
                if pref in place_set:
                    primary_city = pref
                    break
            if primary_city is None:
                primary_city = places[0] if places else (row["city"] or "Other")
        eligible.append(
            {
                "row": row,
                "id": row["id"],
                "company_key": _company_key(row["company"]),
                "is_primary": is_primary,
                "city_bucket": primary_city,
                "lang": lang,
            }
        )

    selected: list[dict] = []
    selected_ids: set[int] = set()
    used_companies: set[str] = set()

    def _try_pick(item: dict, *, unique_company: bool) -> bool:
        if item["id"] in selected_ids:
            return False
        ck = item["company_key"]
        if unique_company and ck and ck in used_companies:
            return False
        selected.append(item)
        selected_ids.add(item["id"])
        if ck:
            used_companies.add(ck)
        return True

    # Phase 1: 15 Berlin + New York jobs, interleaved across city & language for balance.
    primary_items = [it for it in eligible if it["is_primary"]]
    primary_streams = [
        [it for it in primary_items if it["city_bucket"] == "Berlin" and it["lang"] == "de"],
        [it for it in primary_items if it["city_bucket"] == "New York" and it["lang"] == "en"],
        [it for it in primary_items if it["city_bucket"] == "Berlin" and it["lang"] == "en"],
        [it for it in primary_items if it["city_bucket"] == "New York" and it["lang"] == "de"],
    ]
    for unique_company in (True, False):
        cursors = [0] * len(primary_streams)
        while len(selected) < HIR1336_PRIMARY_TARGET:
            progressed = False
            for idx, stream in enumerate(primary_streams):
                if len(selected) >= HIR1336_PRIMARY_TARGET:
                    break
                while cursors[idx] < len(stream):
                    cand = stream[cursors[idx]]
                    cursors[idx] += 1
                    if _try_pick(cand, unique_company=unique_company):
                        progressed = True
                        break
            if not progressed:
                break

    primary_picked = len(selected)

    # Phase 2: 5 diverse jobs from other cities, spreading across cities & languages.
    diverse_items = [it for it in eligible if not it["is_primary"]]
    by_city: dict[str, list[dict]] = defaultdict(list)
    for it in diverse_items:
        by_city[it["city_bucket"]].append(it)
    city_order = [c for c in DIVERSE_CITY_PRIORITY if c in by_city] + sorted(
        c for c in by_city if c not in DIVERSE_CITY_PRIORITY
    )

    diverse_goal = min(HIR1336_TOTAL_TARGET, primary_picked + HIR1336_DIVERSE_TARGET)
    lang_counts = Counter(it["lang"] for it in selected)
    # Pass 2a: at most 1 per city, unique company, favoring underrepresented language.
    for city in city_order:
        if len(selected) >= diverse_goal:
            break
        want_lang = "de" if lang_counts["de"] < lang_counts["en"] else "en"
        ordered = sorted(by_city[city], key=lambda it: 0 if it["lang"] == want_lang else 1)
        for cand in ordered:
            if _try_pick(cand, unique_company=True):
                lang_counts[cand["lang"]] += 1
                break

    # Pass 2b: fill remaining diverse slots (unique company first, then any remaining diverse).
    for unique_company in (True, False):
        if len(selected) >= diverse_goal:
            break
        for city in city_order:
            if len(selected) >= diverse_goal:
                break
            for cand in by_city[city]:
                if len(selected) >= diverse_goal:
                    break
                if _try_pick(cand, unique_company=unique_company):
                    lang_counts[cand["lang"]] += 1

    # Phase 3: if total < 20 (e.g., fewer than 15 Berlin+NY or fewer than 5 diverse), backfill.
    for unique_company in (True, False):
        if len(selected) >= HIR1336_TOTAL_TARGET:
            break
        for cand in eligible:
            if len(selected) >= HIR1336_TOTAL_TARGET:
                break
            _try_pick(cand, unique_company=unique_company)

    stats = {
        "eligible": len(eligible),
        "selected": len(selected),
        "berlin_ny": sum(1 for it in selected if it["is_primary"]),
        "other_cities": sum(1 for it in selected if not it["is_primary"]),
        "german": sum(1 for it in selected if it["lang"] == "de"),
        "english": sum(1 for it in selected if it["lang"] == "en"),
        "unique_companies": len({it["company_key"] for it in selected if it["company_key"]}),
    }
    return [it["row"] for it in selected], stats


def _section_hir816(conn: sqlite3.Connection, now: str) -> list[str]:
    open_sql, open_params = open_clause(now)
    marks = ",".join("?" * len(HIR816_TARGET_IDS))
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.city, j.family,
               j.seniority, j.seniority_basis,
               j.german, j.german_basis,
               j.degree, j.degree_requirement,
               j.description_text,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status
        FROM job j
        WHERE j.id IN ({marks})
        """,
        [*open_params, *HIR816_TARGET_IDS],
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    found_ids = [jid for jid in HIR816_TARGET_IDS if jid in by_id]
    missing_ids = [jid for jid in HIR816_TARGET_IDS if jid not in by_id]
    places_by_id = _places_for(conn, found_ids)
    mentions_by_id = _skill_mentions_for(conn, found_ids)

    lines = [
        f"=== HIR-816: target jobs ({len(found_ids)}/{len(HIR816_TARGET_IDS)}) ===",
    ]
    if missing_ids:
        lines.append(f"missing_ids={missing_ids}")
    for jid in found_ids:
        rec = _format_job_record(
            "hir-816",
            by_id[jid],
            places_by_id.get(jid, []),
            mentions_by_id.get(jid, []),
        )
        lines.append(_safe_json_str(rec))
    return lines


def _section_hir1336(
    conn: sqlite3.Connection,
    now: str,
    *,
    excluded_hashes: set[str],
) -> list[str]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"""
        SELECT j.id, j.company, j.title, j.city, j.family,
               j.seniority, j.seniority_basis,
               j.german, j.german_basis,
               j.degree, j.degree_requirement,
               j.description_text, j.read_version, j.last_seen,
               CASE WHEN ({open_sql}) THEN 'open' ELSE 'closed' END AS status,
               EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id) AS has_skills
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND j.family = 'data-engineer'
          AND length(coalesce(j.description_text, '')) >= ?
        ORDER BY j.id ASC
        """,
        [*open_params, MIN_TEXT_CHARS],
    ).fetchall()

    all_ids = [r["id"] for r in rows]
    places_by_id = _places_for(conn, all_ids)
    selected_rows, stats = _select_hir1336_candidates(rows, places_by_id, excluded_hashes)
    selected_ids = [r["id"] for r in selected_rows]
    mentions_by_id = _skill_mentions_for(conn, selected_ids)

    lines = [
        (
            f"=== HIR-1336: stratified data-engineer jobs "
            f"(selected={stats['selected']}/{HIR1336_TOTAL_TARGET}, "
            f"eligible={stats['eligible']}, berlin_ny={stats['berlin_ny']}, "
            f"other_cities={stats['other_cities']}, de={stats['german']}, "
            f"en={stats['english']}, unique_companies={stats['unique_companies']}) ==="
        )
    ]
    for row in selected_rows:
        jid = row["id"]
        rec = _format_job_record(
            "hir-1336",
            row,
            places_by_id.get(jid, []),
            mentions_by_id.get(jid, []),
        )
        lines.append(_safe_json_str(rec))
    return lines


def run_export_conn(
    conn: sqlite3.Connection,
    *,
    now: str | None = None,
    goldens_dir: Path = GOLDENS_DIR,
) -> list[str]:
    ts = now or _utc_now()
    excluded_hashes = load_excluded_hashes(goldens_dir)
    lines: list[str] = []
    lines += _section_hir816(conn, ts) + [""]
    lines += _section_hir1336(conn, ts, excluded_hashes=excluded_hashes)
    return lines


def run_export(
    path: str,
    *,
    now: str | None = None,
    goldens_dir: Path = GOLDENS_DIR,
) -> list[str]:
    conn = db.connect_readonly(path)
    try:
        return run_export_conn(conn, now=now, goldens_dir=goldens_dir)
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
        help="accepted for the repair workflow; changes nothing (read-only export)",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only export; nothing modified")
        return 0
    path = args.db or os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing exported")
        return 2
    try:
        lines = run_export(path)
    except sqlite3.OperationalError as e:
        print(f"could not read database at {path}: {e}")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
