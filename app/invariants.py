"""The rules the stored data is meant to obey, and a count of the rows that break each one (HIR-495).

Does: hold one entry per rule — the sentence, where it came from, how it should be guarded
from now on, and a check that returns the ids of the rows breaking it — and run every check
over a *copy* of the database, printing the count and up to five example ids per rule.
docs/invariants.md is the readable list; this module is the part that can be run again.

    uv run python -m app.invariants /path/to/a/copy.db          # table for docs/invariants.md
    uv run python -m app.invariants /path/to/a/copy.db --json   # the same, as JSON

Get the copy from last night's backup (deploy/README.md, "Restore a backup": `gcloud storage
cp` the newest `db/hiring-radar-*.db.gz` and gunzip it). Never point it at the live file.

Does NOT: change anything. The database is opened with SQLite's own read-only mode
(app.db.connect_readonly), and a path under the server's data folder is refused outright,
so even a copy-paste slip cannot query the live file. It does not fix a broken rule either:
each one gets its own ticket.

Invariants: every check is a pure read and returns ids sorted ascending; a check returns
the ids of the rows that break the rule, so an empty list means the rule holds; a rule's
`unit` says what those ids are (jobs, sightings, proposals...); a copy retired into another
job (`duplicate_of` set, HIR-591) is no job the rules speak of, and is left out of every
rule over jobs. Account rows (HIR-560) are checked too; a rule over them names its unit
(accounts, sessions, sign-in links, saved jobs), never "jobs".
"""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app import dedup, employer, geo, scope, titles
from app.db import connect_readonly
from app.extract import _norm, extraction_input
from app.ingest import BLOCKED_SITES, in_scope_title, stored_family
from app.queries import LEGACY_VERSION, MIN_TEXT_CHARS
from app.sources import registry
from app.taxonomy import Taxonomy

# Where the server keeps the live database (deploy/README.md). Refused, whatever the path.
LIVE_DIR = Path("/var/lib/hiring-radar")
EXAMPLES = 5

# Account limits (HIR-559): a session lasts 30 days, an emailed sign-in link 15 minutes.
SESSION_DAYS = 30
LOGIN_LINK_MINUTES = 15

# Guard groups (HIR-495 step 3): how each rule should be kept from now on.
CONSTRAINT = "database constraint"
PROPERTY = "property test (HIR-494)"
EVERY_STATE = "every-state check"
MONITOR = "monitor"

# One timestamp shape for every stored time (app/ingest.py check_timestamp): SQLite GLOB.
_TS_GLOB = "[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z"


@dataclass(frozen=True)
class Rule:
    key: str
    sentence: str  # the rule, in one plain sentence
    consequence: str  # what a visitor sees when it breaks
    source: str  # where it came from
    guard: str  # one of the four groups above
    unit: str  # what the returned ids are
    check: Callable[[sqlite3.Connection], list[int]]


def _ids(conn: sqlite3.Connection, sql: str, params=()) -> list[int]:
    return sorted({r[0] for r in conn.execute(sql, params)})


def _marks(values) -> str:
    return ",".join("?" * len(values))


# --- the checks ------------------------------------------------------------------------


def blank_company(conn):
    return _ids(conn, "SELECT id FROM job WHERE company IS NULL OR trim(company) = ''")


def blank_title(conn):
    return _ids(conn, "SELECT id FROM job WHERE title IS NULL OR trim(title) = ''")


def no_family(conn):
    return _ids(conn, "SELECT id FROM job WHERE family IS NULL")


def family_drift(conn):
    return sorted(
        r["id"]
        for r in conn.execute(
            "SELECT id, title, company, family FROM job WHERE family IS NOT NULL"
        ).fetchall()
        if stored_family(conn, r["id"], r["title"] or "", r["company"]) != r["family"]
    )


def employer_drift(conn):
    """Live jobs whose stored company differs from what today's employer rule gives (HIR-795)."""
    return sorted(c["id"] for c in employer.renames(conn))


def title_drift(conn):
    """Live jobs whose stored title differs from what today's title rule gives (HIR-795)."""
    retired = retired_ids(conn)
    links: dict[int, list[str]] = defaultdict(list)
    for s in conn.execute(
        "SELECT job_id, url FROM job_source WHERE url IS NOT NULL ORDER BY id"
    ).fetchall():
        links[s["job_id"]].append(s["url"])
    return sorted(
        r["id"]
        for r in conn.execute(
            "SELECT id, title, location_raw, description_text, company FROM job"
            " WHERE title IS NOT NULL ORDER BY id"
        ).fetchall()
        if r["id"] not in retired
        and titles.stored_title(
            r["location_raw"], r["title"], r["description_text"], r["company"], links.get(r["id"])
        )
        != r["title"]
    )


def out_of_scope_title(conn):
    return sorted(
        r["id"]
        for r in conn.execute("SELECT id, title FROM job")
        if not in_scope_title(r["title"] or "")
    )


def retired_ids(conn) -> set[int]:
    """Jobs retired as a copy of another (HIR-591). Empty on a copy older than migration 038,
    which has no such column: the database is opened read-only, so it is never migrated."""
    if not any(r[1] == "duplicate_of" for r in conn.execute("PRAGMA table_info(job)")):
        return set()
    return {r[0] for r in conn.execute("SELECT id FROM job WHERE duplicate_of IS NOT NULL")}


def duplicate_postings(conn):
    """Every job but the oldest in each group sharing dedup's company and title keys:
    dedup's exact-title path (HIR-108) would have merged them. Not under a name that posts
    for many employers (`employer.posts_for_many`, HIR-817): there the same title is not the
    same job, and dedup keeps them apart on purpose (HIR-977). A freelance job and a
    permanent job with the same cleaned title are also kept apart on purpose (HIR-1079)."""
    groups: dict[tuple[str, str, bool], list[int]] = defaultdict(list)
    retired = retired_ids(conn)
    has_freelance = any(r[1] == "freelance" for r in conn.execute("PRAGMA table_info(job)"))
    cols = (
        "id, company, title, freelance" if has_freelance else "id, company, title, 0 AS freelance"
    )
    for r in conn.execute(f"SELECT {cols} FROM job ORDER BY id"):
        if r["id"] in retired:  # left out before grouping, so the job it went into is not listed
            continue
        ck, tk = dedup.company_key(r["company"]), dedup.title_key(r["title"] or "")
        if ck and tk and not employer.posts_for_many(r["company"]):
            groups[(ck, tk, bool(r["freelance"]))].append(r["id"])
    return sorted(i for ids in groups.values() for i in ids[1:])


def no_sighting(conn):
    return _ids(
        conn,
        "SELECT j.id FROM job j WHERE NOT EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id)",
    )


def city_not_a_place(conn):
    return _ids(
        conn,
        "SELECT j.id FROM job j WHERE j.city IS NOT NULL AND NOT EXISTS"
        " (SELECT 1 FROM job_place p WHERE p.job_id = j.id AND p.place = j.city)",
    )


def unknown_place(conn):
    known = list(scope.PLACE_STATE)
    return _ids(conn, f"SELECT job_id FROM job_place WHERE place NOT IN ({_marks(known)})", known)


def remote_and_city(conn):
    return _ids(
        conn,
        "SELECT r.job_id FROM job_place r JOIN job_place c ON c.job_id = r.job_id"
        " WHERE r.place = ? AND c.place != ?",
        (geo.REMOTE_EU, geo.REMOTE_EU),
    )


def remote_not_eu(conn):
    """Jobs counted under Remote (EU) whose own location, title and text today's place
    rules do not file under Remote (EU) (HIR-98, HIR-110, HIR-455). Only jobs with no city:
    a job that also names a city is the rule above's business.

    The job is read the way collection reads it (`geo.places_of`, HIR-906), once per stored
    link, with its stored location and without it, as the place repairs read it
    (scripts/fix_places_hir825.py): a worldwide-remote job found by a city search keeps the
    search's town in its stored location ("New York, NY", "New York; Remote (US)"), which
    the place rules set aside but the location alone would not. The reading without the
    location is tried only for a job whose title or text says it is remote from anywhere in
    the world (`geo.worldwide_remote`, HIR-977): read without its location, a "Remote (US)"
    job saying only "This is a fully remote position" also gives Remote (EU), and the US-only
    jobs this rule is for went unreported. It breaks the rule only when no reading gives
    Remote (EU)."""
    rows = conn.execute(
        "SELECT j.id, j.location_raw, j.title, j.description_text FROM job j"
        " JOIN job_place p ON p.job_id = j.id AND p.place = ?"
        " WHERE NOT EXISTS (SELECT 1 FROM job_place c WHERE c.job_id = j.id AND c.place != ?)",
        (geo.REMOTE_EU, geo.REMOTE_EU),
    ).fetchall()
    urls = defaultdict(list)
    for s in conn.execute("SELECT job_id, url FROM job_source WHERE url IS NOT NULL"):
        urls[s["job_id"]].append(s["url"])
    return sorted(
        r["id"]
        for r in rows
        if not any(
            geo.REMOTE_EU in geo.places_of(loc, r["title"], r["description_text"] or "", u)
            for loc in _readings(r)
            for u in urls[r["id"]] or [None]
        )
    )


def _readings(r) -> set:
    """The locations a Remote (EU) job is read with: its stored one, and none at all only
    when the job says it is remote from anywhere in the world (HIR-906, HIR-977)."""
    if geo.worldwide_remote(r["title"], r["description_text"]):
        return {r["location_raw"], None}
    return {r["location_raw"]}


def bad_timestamp(conn):
    cols = ("first_seen", "last_seen", "created_at")
    where = " OR ".join(f"{c} IS NULL OR {c} NOT GLOB '{_TS_GLOB}'" for c in cols)
    src = " OR ".join(f"s.{c} IS NULL OR s.{c} NOT GLOB '{_TS_GLOB}'" for c in cols[:2])
    return _ids(
        conn,
        f"SELECT id FROM job WHERE {where} UNION SELECT s.job_id FROM job_source s WHERE {src}",
    )


def seen_backwards(conn):
    return _ids(
        conn,
        "SELECT id FROM job WHERE first_seen > last_seen"
        " UNION SELECT job_id FROM job_source WHERE first_seen > last_seen",
    )


def window_misses_sightings(conn):
    return _ids(
        conn,
        "SELECT j.id FROM job j JOIN job_source s ON s.job_id = j.id GROUP BY j.id"
        " HAVING min(s.first_seen) < j.first_seen OR max(s.last_seen) > j.last_seen",
    )


def feed_sighting_without_id(conn):
    manual = list(registry.MANUAL_SOURCES)
    return _ids(
        conn,
        f"SELECT id FROM job_source WHERE source NOT IN ({_marks(manual)})"
        f" AND (source_job_id IS NULL OR trim(source_job_id) = '')",
        manual,
    )


def repost_count_impossible(conn):
    return _ids(
        conn,
        "SELECT j.id FROM job j WHERE j.repost_count < 0 OR j.repost_count >"
        " (SELECT count(*) FROM job_source s WHERE s.job_id = j.id) - 1",
    )


def blocked_site(conn):
    where = " OR ".join("instr(lower(coalesce(url, '')), ?) > 0" for _ in BLOCKED_SITES)
    return _ids(conn, f"SELECT job_id FROM job_source WHERE {where}", BLOCKED_SITES)


def read_with_no_skills(conn):
    """Read, not legacy, long enough to chart, and not one skill stored (HIR-172, HIR-193)."""
    return _ids(
        conn,
        "SELECT j.id FROM job j WHERE j.read_version IS NOT NULL AND j.read_version != ?"
        " AND length(j.description_text) >= ?"
        " AND NOT EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id)",
        (LEGACY_VERSION, MIN_TEXT_CHARS),
    )


def skills_from_another_reading(conn):
    """Skills on a read job that its current reading did not write. 'review' marks a skill
    a person added by accepting a proposal (historically, before HIR-418), which is allowed."""
    return _ids(
        conn,
        "SELECT m.job_id FROM skill_mention m JOIN job j ON j.id = m.job_id"
        " WHERE j.read_version IS NOT NULL AND m.extractor_version != j.read_version"
        " AND m.extractor_version != 'review'",
    )


def skills_on_unread_job(conn):
    return _ids(
        conn,
        "SELECT m.job_id FROM skill_mention m JOIN job j ON j.id = m.job_id"
        " WHERE j.read_version IS NULL",
    )


def unknown_skill(conn, tax: Taxonomy | None = None):
    tax = tax or Taxonomy.load()
    return sorted(
        {
            r["job_id"]
            for r in conn.execute("SELECT job_id, skill_id FROM skill_mention")
            if r["skill_id"] not in tax.skills
        }
    )


def ungrounded_quote(conn):
    """A skill whose quote is not in the text the model was shown (title on top, then the
    posting). Only jobs whose text the model read: a later text change is not a bad quote.
    A job whose text was replaced is queued for a re-read ('up to date for' cleared) and keeps
    its old quotes until then, so it is skipped too (HIR-1212)."""
    bad = set()
    texts: dict[int, str] = {}
    for r in conn.execute(
        "SELECT m.job_id, m.raw_text, j.title, j.description_text FROM skill_mention m"
        " JOIN job j ON j.id = m.job_id WHERE m.extractor_version != 'review'"
        " AND j.extracted_version IS NOT NULL"
        " AND (j.read_version IS NULL OR j.read_version != ?)",
        (LEGACY_VERSION,),
    ):
        if r["job_id"] not in texts:
            texts[r["job_id"]] = _norm(extraction_input(r["title"], r["description_text"] or ""))
        if _norm(r["raw_text"] or "") not in texts[r["job_id"]]:
            bad.add(r["job_id"])
    return sorted(bad)


def lonely_group(conn):
    return _ids(
        conn,
        "SELECT job_id FROM skill_mention WHERE alternative_group IS NOT NULL"
        " GROUP BY job_id, alternative_group HAVING count(*) < 2",
    )


def half_answer(conn):
    """A level without its basis, a requirement without its quote, and the like (app/extract.py
    parse_seniority / parse_german / parse_degree / parse_production)."""
    return _ids(
        conn,
        """SELECT id FROM job WHERE
        (seniority IS NULL) != (seniority_basis IS NULL)
        OR (seniority_basis = 'stated' AND seniority_signal IS NULL)
        OR (seniority = 'intern' AND seniority_basis != 'stated')
        OR (german IS NULL) != (german_basis IS NULL)
        OR (german_basis = 'stated' AND german_signal IS NULL)
        OR (degree IS NULL) != (degree_requirement IS NULL)
        OR (degree IS NOT NULL AND degree_signal IS NULL)
        OR (degree IS NULL AND degree_or_equivalent = 1)
        OR (production IS NULL) != (production_basis IS NULL)
        OR (production IS NOT NULL AND production_signal IS NULL)""",
    )


def version_stamps_disagree(conn):
    """Up to date with no reading named (HIR-500). The reverse, 'read under' set and 'up to
    date for' empty, is a job queued for a re-read that keeps its skills on show meanwhile:
    the company repair, the Workable refresh and the blank re-read all write it on purpose."""
    return _ids(
        conn, "SELECT id FROM job WHERE extracted_version IS NOT NULL AND read_version IS NULL"
    )


def blank_twice_still_stored(conn):
    return _ids(conn, "SELECT id FROM job WHERE blank_extractions < 0 OR blank_extractions >= 2")


def reading_not_logged(conn):
    """Same question as pipeline.unlogged_extractions, with the ids. Readings made before
    the log existed (HIR-170, 2026-11-07) are expected here; anything later is a gap."""
    return _ids(
        conn,
        "SELECT j.id FROM job j WHERE j.read_version IS NOT NULL AND j.read_version != ?"
        " AND NOT EXISTS (SELECT 1 FROM extraction_log l WHERE l.job_id = j.id"
        "                 AND l.extractor_version = j.read_version)",
        (LEGACY_VERSION,),
    )


def dropped_but_stored(conn):
    return _ids(
        conn,
        "SELECT s.job_id FROM job_source s JOIN dropped_posting d"
        " ON d.source = s.source AND d.source_job_id = s.source_job_id",
    )


def proposal_half_resolved(conn):
    return _ids(
        conn,
        "SELECT id FROM proposed_skill WHERE (status = 'accepted') != (resolved_skill_id IS NOT NULL)",
    )


def check_contradicts_itself(conn):
    return _ids(
        conn,
        "SELECT id FROM url_check WHERE verdict = 'not_found' AND (feed_had_it = 1 OR job_id IS NOT NULL)",
    )


def dangling_link(conn):
    """Rows pointing at a job that is gone: what SQLite's own foreign-key check finds
    (only enforced on connections that turn it on)."""
    out = set()
    for table, rowid, *_ in conn.execute("PRAGMA foreign_key_check"):
        out.add(rowid if rowid is not None else -1)
    return sorted(out)


def account_time_shape(conn):
    """Accounts (HIR-560) whose own times, or the times on their sign-ins, sessions,
    profile, last search, saved or archived jobs, are not in the one stored format."""

    def bad(*cols):
        return " OR ".join(f"{c} IS NULL OR {c} NOT GLOB '{_TS_GLOB}'" for c in cols)

    return _ids(
        conn,
        f"SELECT id FROM user WHERE {bad('created_at', 'last_seen_at')}"
        f" UNION SELECT user_id FROM user_identity WHERE {bad('created_at')}"
        f" UNION SELECT user_id FROM session WHERE {bad('created_at', 'expires_at')}"
        f" UNION SELECT user_id FROM user_profile WHERE {bad('updated_at')}"
        f" UNION SELECT user_id FROM user_last_search WHERE {bad('updated_at')}"
        f" UNION SELECT user_id FROM user_saved_job WHERE {bad('saved_at')}"
        f" UNION SELECT user_id FROM user_archived_job WHERE {bad('archived_at')}",
    )


def session_too_long(conn):
    return _ids(
        conn,
        "SELECT rowid FROM session WHERE strftime('%s', expires_at) - strftime('%s', created_at) > ?",
        (SESSION_DAYS * 86400,),
    )


def login_link_too_long(conn):
    return _ids(
        conn,
        "SELECT rowid FROM login_token"
        " WHERE strftime('%s', expires_at) - strftime('%s', created_at) > ?"
        " OR (used_at IS NOT NULL AND (used_at < created_at OR used_at > expires_at))",
        (LOGIN_LINK_MINUTES * 60,),
    )


def saved_retired_copy(conn):
    """Saved or archived jobs (HIR-740) pointing at a copy folded into another job (HIR-591):
    the fold moves them, so one left behind is a job the person can no longer open, or one
    they archived that comes back into their list as the kept job. An archived row is
    reported as its rowid negated, so a row of each table never counts as one."""
    return _ids(
        conn,
        "SELECT s.rowid FROM user_saved_job s JOIN job j ON j.id = s.job_id"
        " WHERE j.duplicate_of IS NOT NULL"
        " UNION SELECT -x.rowid FROM user_archived_job x JOIN job j ON j.id = x.job_id"
        " WHERE j.duplicate_of IS NOT NULL",
    )


def saved_and_archived(conn):
    """Saved jobs (rowids) whose person has archived the same job (HIR-865). The site's own
    clicks remove one when they write the other; a fold of two copies once moved both."""
    return _ids(
        conn,
        "SELECT s.rowid FROM user_saved_job s JOIN user_archived_job x"
        " ON x.user_id = s.user_id AND x.job_id = s.job_id",
    )


RULES: tuple[Rule, ...] = (
    Rule(
        "company",
        "Every job names the company that posts it.",
        "A job with no company can never be recognised as a duplicate, so every repost becomes a second row and its skills count twice.",
        "HIR-198, HIR-207; app/ingest.py docstring",
        CONSTRAINT,
        "jobs",
        blank_company,
    ),
    Rule(
        "title",
        "Every job has a title.",
        "No title means no career track and no title filter: the job lands in AI Engineer by default.",
        "app/ingest.py title screen; schema allows NULL",
        CONSTRAINT,
        "jobs",
        blank_title,
    ),
    Rule(
        "family",
        "Every job belongs to exactly one career track.",
        "A job with no track is missing from every track's count and from the track filter.",
        "HIR-186; app/queries.py Filters ('every job has one')",
        CONSTRAINT,
        "jobs",
        no_family,
    ),
    Rule(
        "family-today",
        "A job's stored track is the one today's title rule gives it.",
        "After a track rule changes, old jobs sit in the old track: the per-track counts mix two rules (HIR-452).",
        "HIR-186, HIR-452, HIR-408; migrations 017/027/028",
        PROPERTY,
        "jobs",
        family_drift,
    ),
    Rule(
        "in-scope",
        "Every stored job passes today's title screen (an AI/ML role, a track's pattern, never a sales role).",
        "Out-of-scope roles inflate the totals every share is divided by.",
        "app/ingest.py in_scope_title; HIR-246",
        MONITOR,
        "jobs",
        out_of_scope_title,
    ),
    Rule(
        "no-duplicates",
        "No posting is stored twice: no two jobs share a company and an identical title.",
        "The same role counts twice in every chart and shows twice in the job list.",
        "HIR-108 (dedup's exact-title rule); app/dedup.py",
        CONSTRAINT,
        "jobs (each extra copy)",
        duplicate_postings,
    ),
    Rule(
        "sighting",
        "Every job was seen somewhere: it has at least one source row.",
        "A job with no source has no link and no open/closed status the rule can compute.",
        "app/queries.py open rule; app/ingest.py",
        MONITOR,
        "jobs",
        no_sighting,
    ),
    Rule(
        "city-is-a-place",
        "A job's first city is one of its places.",
        "The list shows a city the city filter and city counts do not count it under.",
        "migration 022 (enforced by trigger)",
        CONSTRAINT,
        "jobs",
        city_not_a_place,
    ),
    Rule(
        "known-place",
        "Every place a job is counted under is a place we collect.",
        "A job under an unknown place is in no city's count and no city filter finds it.",
        "app/scope.py PLACE_STATE; migration 022",
        CONSTRAINT,
        "jobs",
        unknown_place,
    ),
    Rule(
        "remote-or-office",
        "A job is either EU-remote or tied to named cities, not both.",
        "The same job counts under Remote (EU) and under a city, so the remote share is overstated.",
        "app/geo.py places_of ('a city match wins'); HIR-495 ticket",
        MONITOR,
        "jobs",
        remote_and_city,
    ),
    Rule(
        "remote-is-eu",
        "A job counted as EU-remote is one today's remote rule still calls EU-remote.",
        "US-only remote jobs show to a Berlin job-seeker as jobs they could take.",
        "HIR-98, HIR-110, HIR-455; app/geo.py",
        MONITOR,
        "jobs",
        remote_not_eu,
    ),
    Rule(
        "timestamp-shape",
        "Every stored first-seen / last-seen / created time has the one format (2026-11-07T15:42:00Z).",
        "A time in another format sorts wrong as text, so open/closed is wrong for that job with no error.",
        "HIR-209; app/ingest.py check_timestamp",
        CONSTRAINT,
        "jobs",
        bad_timestamp,
    ),
    Rule(
        "seen-order",
        "A job and each of its sightings were first seen no later than last seen.",
        "A backwards window can make a closed job count as open, or the reverse.",
        "app/ingest.py docstring (first_seen never later, last_seen never earlier)",
        CONSTRAINT,
        "jobs",
        seen_backwards,
    ),
    Rule(
        "seen-covers-sightings",
        "A job's seen window covers every one of its sightings.",
        "A job's own dates disagree with its sources': the 30/90-day windows and the open rule read different dates.",
        "app/ingest.py min()/max() of the seen window",
        MONITOR,
        "jobs",
        window_misses_sightings,
    ),
    Rule(
        "feed-id",
        "Every sighting from a feed carries the feed's own id for the posting.",
        "Without the id, the 'already stored' check cannot fire and the same posting is stored again each day.",
        "migration 001 UNIQUE (source, source_job_id); NULLs escape it",
        CONSTRAINT,
        "sightings",
        feed_sighting_without_id,
    ),
    Rule(
        "repost-count",
        "A job's repost count is never more than its extra sightings.",
        "An inflated repost count misreports how often a company re-advertises.",
        "DECISIONS 2026-10-19 Reposts; HIR-6",
        CONSTRAINT,
        "jobs",
        repost_count_impossible,
    ),
    Rule(
        "no-fake-sites",
        "No stored job links to a site known to publish fake postings.",
        "Hidden from the public already; a stored one still sits in the labelling and eval pools.",
        "HIR-441; app/ingest.py BLOCKED_SITES",
        MONITOR,
        "jobs",
        blocked_site,
    ),
    Rule(
        "read-has-skills",
        "A full-length posting the model has read has at least one skill.",
        "A read job with no skills shrinks every share on the chart and ranks wrongly on Best fit.",
        "HIR-172, HIR-193, HIR-38; ticket ('every job has skills')",
        MONITOR,
        "jobs",
        read_with_no_skills,
    ),
    Rule(
        "one-reading",
        "Every skill on a job comes from the job's current reading (or a person's accepted proposal).",
        "Skills from an older reading linger next to the new ones: the job asks for both answers at once.",
        "app/pipeline.py ('a job holds exactly one extraction')",
        MONITOR,
        "jobs",
        skills_from_another_reading,
    ),
    Rule(
        "unread-no-skills",
        "A job the model has not read has no skills stored.",
        "Skills with no reading behind them cannot be traced or re-measured.",
        "app/pipeline.py; HIR-484, HIR-486",
        MONITOR,
        "jobs",
        skills_on_unread_job,
    ),
    Rule(
        "known-skill",
        "Every skill stored on a job is on today's skill list.",
        "A skill missing from the list vanishes from the chart with no error anywhere.",
        "taxonomy/README.md; scripts/record_skill_ids.py",
        MONITOR,
        "jobs",
        unknown_skill,
    ),
    Rule(
        "grounded",
        "Every skill's quote appears in the text the model was shown.",
        "A quote not in the posting is evidence nobody can find on the job page.",
        "app/extract.py parse_skills; HIR-160",
        MONITOR,
        "jobs",
        ungrounded_quote,
    ),
    Rule(
        "groups-have-partners",
        "An 'any one of' group on a job has at least two skills.",
        "A one-skill group makes the match score count an alternative to nothing (HIR-485).",
        "app/extract.py _settle_groups; HIR-251, HIR-485",
        MONITOR,
        "jobs",
        lonely_group,
    ),
    Rule(
        "whole-answers",
        "Seniority, German, degree and production answers are whole: a level has its basis, a stated answer its quote.",
        "A half answer shows a filter result with no quote to back it, or drops out of one filter but not another.",
        "app/extract.py parse_*; migrations 004/006/013",
        CONSTRAINT,
        "jobs",
        half_answer,
    ),
    Rule(
        "version-stamps",
        "A job marked up to date for a reader version also names the reading it holds.",
        "A job marked up to date with no reading named is not queued again until the reader"
        " changes, and meanwhile nothing says where its skills came from.",
        "HIR-224, HIR-500; migration 019",
        CONSTRAINT,
        "jobs",
        version_stamps_disagree,
    ),
    Rule(
        "blank-twice-dropped",
        "No stored job has been read blank twice in a row.",
        "Such a job should have been dropped: it sits on the dashboard with nothing read.",
        "HIR-172, HIR-199; app/pipeline.py",
        EVERY_STATE,
        "jobs",
        blank_twice_still_stored,
    ),
    Rule(
        "reading-logged",
        "Every reading the dashboard shows is in the permanent reading log.",
        "A reading with no log row cannot be audited or used to train a cheaper reader later.",
        "HIR-170; app/pipeline.py unlogged_extractions",
        MONITOR,
        "jobs",
        reading_not_logged,
    ),
    Rule(
        "dropped-stays-dropped",
        "A posting dropped as unreadable is not stored again under the same feed id.",
        "The same unreadable posting is read twice and dropped again every day, at a cost.",
        "HIR-176; migration 024",
        MONITOR,
        "jobs",
        dropped_but_stored,
    ),
    Rule(
        "proposal-resolved",
        "An accepted proposed skill names the skill it became, and only an accepted one does.",
        "An accepted proposal with no skill behind it is a suggestion that went nowhere.",
        "migration 001 (proposed_skill)",
        CONSTRAINT,
        "proposals",
        proposal_half_resolved,
    ),
    Rule(
        "check-consistent",
        "A link check that found nothing records no matched job and no feed.",
        "Feed coverage (found / checked) is computed from these rows; a contradiction skews it.",
        "migration 005; app/check.py",
        CONSTRAINT,
        "link checks",
        check_contradicts_itself,
    ),
    Rule(
        "no-dangling-links",
        "No row points at a job or an account that no longer exists.",
        "Counts that join on the missing job silently skip the row; a deleted account's data outlives it.",
        "schema foreign keys (enforced only when a connection turns them on); HIR-560",
        CONSTRAINT,
        "rows",
        dangling_link,
    ),
    Rule(
        "account-time-shape",
        "Every time stored for an account (created, last seen, session, profile, last search, saved or archived job) has the one format.",
        "A time in another format sorts wrong as text: a session can look unexpired, or a saved list misorders.",
        "HIR-560; migration 039",
        CONSTRAINT,
        "accounts",
        account_time_shape,
    ),
    Rule(
        "session-30-days",
        "No session is valid for more than 30 days from sign-in.",
        "A longer session keeps a lost or shared device signed in past what the privacy policy says.",
        "HIR-559 (sessions last 30 days); migration 039",
        MONITOR,
        "sessions",
        session_too_long,
    ),
    Rule(
        "login-link-15-min",
        "An emailed sign-in link expires at most 15 minutes after it was sent, and is used, if at all, inside that window.",
        "A long-lived or late-used link lets anyone who later reads the email sign in as its owner.",
        "HIR-559 (links valid 15 minutes, used once); migration 039",
        MONITOR,
        "sign-in links",
        login_link_too_long,
    ),
    Rule(
        "saved-job-live",
        "No saved or archived job points at a copy that was folded into another job.",
        "The saved job opens on a page the site no longer shows; the person loses it from their list.",
        "HIR-591 (folding moves every row tied to a job); HIR-560",
        MONITOR,
        "saved jobs",
        saved_retired_copy,
    ),
    Rule(
        "saved-or-archived",
        "No person has the same job both saved and archived.",
        "The job shows in their Saved list while their job list hides it as archived, so the two lists contradict each other.",
        "HIR-740 (archiving removes the save, saving removes the archive); HIR-865 (a fold keeps the later one); app/account_data.py",
        MONITOR,
        "saved jobs",
        saved_and_archived,
    ),
    Rule(
        "employer-today",
        "A job's stored employer is the one today's employer rule gives it.",
        "After an employer rule changes, older jobs keep the recruiter's name or an old spelling beside new ones, and duplicates the tidy names would have revealed stay hidden (HIR-795).",
        "HIR-539, HIR-703, HIR-795; app/employer.py",
        PROPERTY,
        "jobs",
        employer_drift,
    ),
    Rule(
        "title-today",
        "A job's stored title is the one today's title rule gives it.",
        "After a title rule changes, older jobs keep board junk around the title beside clean new ones, and duplicates the tidy titles would have revealed stay hidden (HIR-795).",
        "HIR-540, HIR-795; app/titles.py",
        PROPERTY,
        "jobs",
        title_drift,
    ),
)


# --- running ---------------------------------------------------------------------------


def refuse_live(path: Path) -> None:
    resolved = Path(path).resolve()
    # Resolve the live folder too: on a Mac /var is a link to /private/var (HIR-615).
    live = LIVE_DIR.resolve()
    if resolved == live or live in resolved.parents:
        raise SystemExit(
            f"refusing to read {resolved}: that is the server's live database."
            f" Copy last night's backup and point this at the copy."
        )


def run(conn: sqlite3.Connection, rules=RULES) -> list[dict]:
    out = []
    retired = retired_ids(conn)
    for rule in rules:
        ids = rule.check(conn)
        if rule.unit.startswith("jobs"):
            ids = [i for i in ids if i not in retired]
        out.append(
            {
                "key": rule.key,
                "sentence": rule.sentence,
                "guard": rule.guard,
                "unit": rule.unit,
                "broken": len(ids),
                "examples": ids[:EXAMPLES],
            }
        )
    return out


def table(results: list[dict]) -> str:
    lines = ["| rule | broken | examples |", "| --- | --- | --- |"]
    for r in results:
        ex = ", ".join(str(i) for i in r["examples"]) or "—"
        lines.append(f"| {r['key']} | {r['broken']} {r['unit']} | {ex} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("db", type=Path, help="a COPY of the database (never the live file)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    refuse_live(args.db)
    conn = connect_readonly(args.db)
    results = run(conn)
    print(json.dumps(results, indent=2) if args.json else table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
