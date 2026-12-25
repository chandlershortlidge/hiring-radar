"""Read-only whole-DB diagnostic: thin jobs (HIR-667) and JobLeads zero-skill share (HIR-502).

Does: scans all open, read, non-legacy jobs (`app.queries.open_clause` and
`app.queries._READ_NOT_LEGACY`) in read-only mode (`app.db.connect_readonly`) and prints:
  1. Overall counts and HIR-667 headline percentages:
     - share of open read jobs with 0–2 required skills (`<= THIN_SKILLS`)
     - share of open read jobs with 0–2 total skills (`app.full_text.thin_jobs` definition)
     - share of thin jobs (0–2 required skills) whose description text is under `THIN_CHARS` (1500),
       whose `extraction_input` is `<= SUMMARY_MAX_CHARS` (700), and flagged by `is_summary()`
     - breakdown of thin jobs by source host and length band (top 20 sites, up to 5 sample ids)
  2. HIR-502 headline percentages:
     - JobLeads (`jobleads.com`) zero-skill share vs all other sources (all open read,
       last 14 days, and last 7 days by `first_seen`)
     - per-city (`job_place`) zero-skill share (all open read and last 14 days), flagging >=10%

Does NOT: modify the database, call any API or model, fetch URLs, or delete any row.
The `--apply` switch exists only because `scripts/repair_guard.py` requires one; passing
`--apply` prints a single line and exits 0 without touching the database.

    uv run python scripts/count_thin_jobs_hir667.py
"""

import argparse
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.extract import SUMMARY_MAX_CHARS, extraction_input, is_summary  # noqa: E402
from app.full_text import THIN_CHARS, THIN_SKILLS  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import MIN_TEXT_CHARS, _READ_NOT_LEGACY, open_clause  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "hiring-radar.db"
TOP_SITES = 20
SAMPLE_IDS = 5

BANDS = (
    f"<{MIN_TEXT_CHARS}",
    f"{MIN_TEXT_CHARS}-{SUMMARY_MAX_CHARS}",
    f"{SUMMARY_MAX_CHARS + 1}-{THIN_CHARS - 1}",
    f">={THIN_CHARS}",
)


def _site(url: str | None, source: str | None) -> str:
    host = ""
    if url:
        try:
            host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        except ValueError:
            host = ""
    return host or (source or "(no source)")


def _is_jobleads(site: str) -> bool:
    return site == "jobleads.com" or site.endswith(".jobleads.com")


def _band(chars: int) -> str:
    if chars < MIN_TEXT_CHARS:
        return BANDS[0]
    if chars <= SUMMARY_MAX_CHARS:
        return BANDS[1]
    if chars < THIN_CHARS:
        return BANDS[2]
    return BANDS[3]


def _pct(num: int, den: int) -> str:
    if den == 0:
        return "0.0%"
    return f"{(num * 100.0) / den:.1f}%"


def _at_least_10pct(num: int, den: int) -> bool:
    return den > 0 and num * 10 >= den


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _load_open_read_jobs(conn: sqlite3.Connection, now: str) -> list[sqlite3.Row]:
    rule, params = open_clause(now)
    return conn.execute(
        f"""
        SELECT j.id,
               j.title,
               j.description_text,
               j.first_seen,
               (SELECT s.url FROM job_source s
                 WHERE s.job_id = j.id AND s.url IS NOT NULL AND s.url != ''
                 ORDER BY s.first_seen, s.id LIMIT 1) AS url,
               (SELECT s.source FROM job_source s
                 WHERE s.job_id = j.id
                 ORDER BY s.first_seen, s.id LIMIT 1) AS source,
               (SELECT COUNT(*) FROM skill_mention m
                 WHERE m.job_id = j.id AND m.requirement = 'required') AS req_skills,
               (SELECT COUNT(*) FROM skill_mention m
                 WHERE m.job_id = j.id) AS total_skills
        FROM job j
        WHERE {rule}
          AND {_READ_NOT_LEGACY}
        ORDER BY j.id
        """,
        params,
    ).fetchall()


def _load_places(conn: sqlite3.Connection, job_ids: list[int]) -> dict[int, list[str]]:
    if not job_ids:
        return {}
    places: dict[int, list[str]] = defaultdict(list)
    chunk_size = 500
    for start in range(0, len(job_ids), chunk_size):
        chunk = job_ids[start : start + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT job_id, place FROM job_place WHERE job_id IN ({placeholders})",
            chunk,
        ):
            places[row["job_id"]].append(row["place"])
    return places


def analyze(conn: sqlite3.Connection, now: str) -> dict:
    now_dt = _parse_ts(now) or datetime.now(timezone.utc)
    cut_14 = now_dt - timedelta(days=14)
    cut_7 = now_dt - timedelta(days=7)

    rows = _load_open_read_jobs(conn, now)
    places_by_id = _load_places(conn, [r["id"] for r in rows])

    total_open_read = len(rows)
    thin_total = 0
    thin_total_skills = 0
    thin_under_thin_chars = 0
    thin_under_summary_max = 0
    thin_is_summary = 0
    zero_total = 0

    thin_by_site: dict[str, Counter] = defaultdict(Counter)
    thin_samples: dict[str, list[int]] = defaultdict(list)

    windows = {
        "all": {"jl_n": 0, "jl_zero": 0, "other_n": 0, "other_zero": 0},
        "14d": {"jl_n": 0, "jl_zero": 0, "other_n": 0, "other_zero": 0},
        "7d": {"jl_n": 0, "jl_zero": 0, "other_n": 0, "other_zero": 0},
    }
    city_all: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [zero, total]
    city_14d: dict[str, list[int]] = defaultdict(lambda: [0, 0])

    for r in rows:
        text = r["description_text"] or ""
        chars = len(text)
        site = _site(r["url"], r["source"])
        is_jl = _is_jobleads(site)
        is_thin = r["req_skills"] <= THIN_SKILLS
        is_zero = r["total_skills"] == 0
        seen_dt = _parse_ts(r["first_seen"])

        if r["total_skills"] <= THIN_SKILLS:
            thin_total_skills += 1
        if is_zero:
            zero_total += 1

        if is_thin:
            thin_total += 1
            if chars < THIN_CHARS:
                thin_under_thin_chars += 1
            inp = extraction_input(r["title"] or "", text)
            if len(inp.strip()) <= SUMMARY_MAX_CHARS:
                thin_under_summary_max += 1
            if is_summary(inp):
                thin_is_summary += 1
            thin_by_site[site][_band(chars)] += 1
            if len(thin_samples[site]) < SAMPLE_IDS:
                thin_samples[site].append(r["id"])

        for key, active in (
            ("all", True),
            ("14d", seen_dt is not None and seen_dt >= cut_14),
            ("7d", seen_dt is not None and seen_dt >= cut_7),
        ):
            if not active:
                continue
            bucket = windows[key]
            if is_jl:
                bucket["jl_n"] += 1
                if is_zero:
                    bucket["jl_zero"] += 1
            else:
                bucket["other_n"] += 1
                if is_zero:
                    bucket["other_zero"] += 1

        for place in places_by_id.get(r["id"], ()):
            city_all[place][1] += 1
            if is_zero:
                city_all[place][0] += 1
            if seen_dt is not None and seen_dt >= cut_14:
                city_14d[place][1] += 1
                if is_zero:
                    city_14d[place][0] += 1

    return {
        "as_of": now,
        "total_open_read": total_open_read,
        "thin_total": thin_total,
        "thin_total_skills": thin_total_skills,
        "thin_under_thin_chars": thin_under_thin_chars,
        "thin_under_summary_max": thin_under_summary_max,
        "thin_is_summary": thin_is_summary,
        "zero_total": zero_total,
        "thin_by_site": thin_by_site,
        "thin_samples": thin_samples,
        "windows": windows,
        "city_all": city_all,
        "city_14d": city_14d,
    }


def format_report(stats: dict) -> str:
    n = stats["total_open_read"]
    thin = stats["thin_total"]
    lines = [
        f"HIR-667 / HIR-502 thin-job count (read-only, as of {stats['as_of']})",
        "Note: includes all open read non-legacy jobs (not restricted to public_clause()).",
        "",
        "== Overall & HIR-667 headline ==",
        f"open_read_jobs: {n}",
        f"thin_jobs (0-{THIN_SKILLS} required skills): {thin} ({_pct(thin, n)} of open read)",
        f"thin_total_skills (0-{THIN_SKILLS} total skills): {stats['thin_total_skills']} ({_pct(stats['thin_total_skills'], n)} of open read)",
        f"zero_skill_jobs (0 total skills): {stats['zero_total']} ({_pct(stats['zero_total'], n)} of open read)",
        f"thin_under_THIN_CHARS (<{THIN_CHARS}): {stats['thin_under_thin_chars']} ({_pct(stats['thin_under_thin_chars'], thin)} of thin)",
        f"thin_under_SUMMARY_MAX_CHARS (extraction_input <= {SUMMARY_MAX_CHARS}): {stats['thin_under_summary_max']} ({_pct(stats['thin_under_summary_max'], thin)} of thin)",
        f"thin_is_summary (extraction_input): {stats['thin_is_summary']} ({_pct(stats['thin_is_summary'], thin)} of thin)",
        "",
        f"== Thin jobs (0-{THIN_SKILLS} required skills) by source host & length band (top {TOP_SITES}) ==",
        f"{'site':32} {'total':>5}  {BANDS[0]:>5}  {BANDS[1]:>7}  {BANDS[2]:>8}  {BANDS[3]:>6}  samples",
    ]
    ranked = sorted(
        stats["thin_by_site"].items(),
        key=lambda kv: (-sum(kv[1].values()), kv[0]),
    )
    for site, counts in ranked[:TOP_SITES]:
        tot = sum(counts.values())
        samples = ",".join(str(i) for i in stats["thin_samples"][site])
        lines.append(
            f"{site[:32]:32} {tot:5d}  {counts[BANDS[0]]:5d}  {counts[BANDS[1]]:7d}"
            f"  {counts[BANDS[2]]:8d}  {counts[BANDS[3]]:6d}  {samples}"
        )
    omitted = len(ranked) - TOP_SITES
    if omitted > 0:
        omitted_jobs = sum(sum(counts.values()) for _, counts in ranked[TOP_SITES:])
        lines.append(f"({omitted} more site(s) omitted, {omitted_jobs} thin job(s))")

    lines += [
        "",
        "== HIR-502 JobLeads vs other sources (zero total skills) ==",
    ]
    for label, key in (("all open read", "all"), ("last 14d", "14d"), ("last 7d", "7d")):
        w = stats["windows"][key]
        lines.append(
            f"{label:14} jobleads={w['jl_zero']}/{w['jl_n']} ({_pct(w['jl_zero'], w['jl_n'])})"
            f"  other={w['other_zero']}/{w['other_n']} ({_pct(w['other_zero'], w['other_n'])})"
        )

    lines += [
        "",
        "== HIR-502 zero-skill share by city (flagged if >= 10%) ==",
    ]
    cities = sorted(set(stats["city_all"]) | set(stats["city_14d"]))
    for city in cities:
        z_all, n_all = stats["city_all"].get(city, [0, 0])
        z_14, n_14 = stats["city_14d"].get(city, [0, 0])
        flag = (
            " [FLAG >=10%]" if _at_least_10pct(z_all, n_all) or _at_least_10pct(z_14, n_14) else ""
        )
        lines.append(
            f"{city:22} all={z_all:3d}/{n_all:4d} ({_pct(z_all, n_all):>6})"
            f"  14d={z_14:3d}/{n_14:4d} ({_pct(z_14, n_14):>6}){flag}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--apply",
        action="store_true",
        help="read-only diagnostic; prints one line and exits without modifying the database",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("count_thin_jobs_hir667.py is read-only; nothing to apply.")
        return 0
    path = Path(os.environ.get("HIRING_RADAR_DB") or DEFAULT_DB_PATH)
    conn = db.connect_readonly(path)
    try:
        stats = analyze(conn, now_iso())
    finally:
        conn.close()
    print(format_report(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
