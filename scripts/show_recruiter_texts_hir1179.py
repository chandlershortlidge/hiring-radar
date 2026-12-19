"""Report: the real texts behind two Clera jobs shown in the wrong cities (HIR-1179).

Job 432 (a San Francisco posting) shows under Berlin, San Francisco and San Jose; job 2020
(a New York posting) under Berlin, Munich, New York and San Francisco. The merged repair
(scripts/split_recruiter_titles_hir817.py) cannot fix either, and its test was written on an
invented text. Fixing them, and testing the fix on the real postings, needs texts only the
live database and the recruiter's board hold; an agent's session reaches neither. The repair
workflow (.github/workflows/repair.yml) runs this on the server and posts the output on the
ticket, where the next step reads it.

Prints, for each job asked for (default 432 and 2020):
  1. what is stored: title, city, location line, its places and the places recorded
     as taken off, every sighting (board, posting id, link, first and last seen), and the
     stored posting text on one line;
  2. from the job's board, fetched once now: every posting whose title (tidied as ingest
     stores it) is the job's, and under any other title the postings in a pair that reads
     between JUDGE_FROM and the ordinary bar alike (not a copy, not plainly another job);
     each with its location line, the places it names, the job it is stored on, and its
     text on one line;
  3. how alike those texts read: the stored text against each posting with the job's
     title, every pair of postings with the job's title, and the in-between pairs, as
     similarity and containment, with whether today's rule on a recruiter's board counts
     the pair as one job.
Part 3's pairs are the ones a person reads to say whether the limit for "same job,
reworded" (`dedup.RECRUITER_SAME_TITLE`) sits in the right place.

Does NOT write anything: the database is opened read-only, so the engine refuses a write.
`--apply` exists only because the repair workflow sends no script without it; with or
without it the script prints the same report. No model call.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/show_recruiter_texts_hir1179.py
    uv run python scripts/show_recruiter_texts_hir1179.py --job 432
"""

import argparse
import itertools
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, employer, geo, poll, titles  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.sources import registry  # noqa: E402

JOBS = (432, 2020)
# Pairs under one title reading this alike or more, and under the ordinary bar, are the ones
# a person has to read to judge the recruiter limit: on 19 Dec 2026 Clera's board had 20 of
# its 267 same-title pairs there; the rest were copies (1.0) or plainly other jobs (< 0.03).
JUDGE_FROM = 0.1
BOARDS = tuple(s.name for s in registry.SOURCES if s.kind == "board")


def one_line(text: str | None) -> str:
    return " ".join(clean_posting_text(text or "").split())


def _feed_for(feeds: list[dict], company: str | None, urls: list[str]) -> dict | None:
    """The board feed a job came from: a board system, and the company's name or the
    board's token in one of its links."""
    key = employer.name_key(company)
    for f in feeds:
        if f.get("type") not in BOARDS or not f.get("token"):
            continue
        if key and key in {employer.name_key(f.get("company")), employer.name_key(f["token"])}:
            return f
        if any(f"/{f['token'].lower()}/" in (u or "").lower() for u in urls):
            return f
    return None


def _one_job(a: str, text_a: str, b: str, text_b: str) -> bool:
    return dedup.is_same_posting(
        a, text_a, b, text_b, title_alone=False, same_title_threshold=dedup.RECRUITER_SAME_TITLE
    )


def _measure(label_a, title_a, text_a, label_b, title_b, text_b) -> str:
    verdict = "one job" if _one_job(title_a, text_a, title_b, text_b) else "two jobs"
    return (
        f"  {dedup.similarity(text_a, text_b):.3f} similar,"
        f" {dedup.containment(text_a, text_b):.3f} contained · {verdict} · {label_a} / {label_b}"
    )


def _short(t) -> tuple[str, str, str]:
    title, p, text = t
    return f"{p.source_job_id[:8]} ({p.location_raw or 'no location'})", title, text


def _to_judge(a: str, b: str) -> bool:
    """A pair whose verdict is not obvious: neither a copy nor plainly another job."""
    return JUDGE_FROM <= dedup.similarity(a, b) < dedup.THRESHOLD


def report(conn: sqlite3.Connection, feeds: list[dict], jobs=JOBS, fetch=None) -> list[str]:
    fetch = fetch or registry.fetch
    out: list[str] = [f"limit on a recruiter's own board, same title: {dedup.RECRUITER_SAME_TITLE}"]
    boards: dict[str, tuple[dict, list]] = {}
    for jid in jobs:
        j = conn.execute(
            "SELECT id, company, title, city, location_raw, description_text FROM job WHERE id = ?",
            (jid,),
        ).fetchone()
        out.append("")
        if j is None:
            out.append(f"job {jid}: not stored")
            continue
        places = [
            r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (jid,))
        ]
        gone = [
            f"{r[0]} ({r[1]})"
            for r in conn.execute(
                "SELECT place, removed_at FROM job_place_removed WHERE job_id = ?", (jid,)
            )
        ]
        sightings = conn.execute(
            "SELECT source, source_job_id, url, first_seen, last_seen FROM job_source"
            " WHERE job_id = ? ORDER BY first_seen",
            (jid,),
        ).fetchall()
        out += [
            f"job {jid} {j['company']} · {j['title']!r} · city {j['city']!r}"
            f" · location {j['location_raw']!r}",
            f"  places: {', '.join(sorted(places)) or 'none'}"
            f" · taken off: {', '.join(gone) or 'none'}",
        ]
        out += [
            f"  sighting {s['source']} {s['source_job_id']} · {s['url']}"
            f" · seen {s['first_seen']} to {s['last_seen']}"
            for s in sightings
        ]
        out.append(f"  stored text: {one_line(j['description_text'])}")
        feed = _feed_for(feeds, j["company"], [s["url"] for s in sightings])
        if feed is None:
            out.append("  no board feed found for this job")
            continue
        boards.setdefault(f"{feed['type']}:{feed['token']}", (feed, []))[1].append(j)

    for label, (feed, stored_jobs) in boards.items():
        out += ["", f"board {label} ({feed.get('company')})"]
        try:
            postings = fetch(feed)
        except Exception as e:  # report it; the stored part above still stands
            out.append(f"  fetch failed ({type(e).__name__})")
            continue
        company = feed.get("company") or stored_jobs[0]["company"]
        groups: dict[str, list] = {}
        for p in postings:
            title = titles.stored_title(
                p.location_raw, p.title, p.description_text, company, [p.url]
            )
            groups.setdefault(dedup.title_key(title or ""), []).append((title or "", p))
        wanted = {dedup.title_key(j["title"] or "") for j in stored_jobs}
        shown: dict[str, tuple[list, list]] = {}  # title key → (postings, pairs) to print
        for key, group in groups.items():
            texts = [(title, p, one_line(p.description_text)) for title, p in group]
            pairs = list(itertools.combinations(texts, 2))
            if key not in wanted:  # another title: only the pairs a person has to judge
                pairs = [(a, b) for a, b in pairs if _to_judge(a[2], b[2])]
                texts = [t for t in texts if any(t in pair for pair in pairs)]
            if texts and (key in wanted or pairs):
                shown[key] = (texts, pairs)
        out.append(
            f"  {len(postings)} postings listed; {sum(len(t) for t, _ in shown.values())}"
            f" printed in {len(shown)} titles (the jobs' own titles, and pairs reading"
            f" {JUDGE_FROM} to {dedup.THRESHOLD} alike under one title)"
        )
        for key, (texts, pairs) in shown.items():
            out += ["", f"  title {texts[0][0]!r}: {len(texts)} postings"]
            for _, p, text in texts:
                on = conn.execute(
                    "SELECT job_id FROM job_source WHERE source = ? AND source_job_id = ?",
                    (p.source, p.source_job_id),
                ).fetchone()
                named = sorted(geo.places_of(p.location_raw, p.title, p.description_text, p.url))
                out += [
                    f"  posting {p.source_job_id} · location {p.location_raw!r}"
                    f" · names {', '.join(named) or 'no place'}"
                    f" · stored on {f'job {on[0]}' if on else 'no job'} · {p.url}",
                    f"    text: {text}",
                ]
            for j in stored_jobs:
                if dedup.title_key(j["title"] or "") != key:
                    continue
                mine = (f"job {j['id']} stored", j["title"] or "", one_line(j["description_text"]))
                out += [_measure(*mine, *_short(t)) for t in texts]
            out += [_measure(*_short(a), *_short(b)) for a, b in pairs]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (this script only reads)",
    )
    ap.add_argument("--job", type=int, action="append", help="a job id (default: 432 and 2020)")
    args = ap.parse_args(argv)
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing read")
        return 2
    conn = db.connect_readonly(path)
    try:
        lines = report(conn, poll.load_feeds(), tuple(args.job or JOBS))
    finally:
        conn.close()
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
