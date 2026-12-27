"""Read queries behind the dashboard: stats, skill frequencies, related skills, job list, job detail.

Does: turn a Filters object into SQL, compute document frequency over the filtered job
set (count of jobs mentioning each skill ÷ jobs in the set), the skills that co-occur with
the selected ones (share against the same set's baseline), and the open/closed status of a job.
`rising_skills` counts the jobs open during each of two back-to-back periods and hands the
counts to app.rising, which owns the comparison and its thresholds.
The job list also searches two ways that do not blur: `query` over company and title,
`text` over the posting text itself (the FTS5 index migration 014 keeps in step with it).
`text_counts` counts the same matches per place and per career track.

Does NOT: write anything, know about HTTP, or call a model. Frontend-only concerns
(profile match, chip ordering) are computed from these results elsewhere.

Open rule (the one the UI states in a tooltip): a job with at least one feed sighting is
open while a feed listed it within FEED_OPEN_DAYS of now; a job known only from search
sources or manual adds is assumed open for MANUAL_OPEN_DAYS after it was last seen.

Public rule (HIR-395): every read here answers for the public, so it leaves out what is
still incubating (app/scope.py): a job on an incubating career track, and a job posted
only for incubating places. A job posted for a live place as well is shown, as a job in
its live places only. A job whose link goes to a site known to publish fake postings is
left out as well (HIR-441, `ingest.BLOCKED_SITES`), and so is a job from an employer that hires
stand-ins for other people's job interviews (HIR-748, `ingest.BLOCKED_EMPLOYERS`), and a job
whose last place a cleanup took off, which is in no market we track (HIR-653). `public_clause` is that rule; the reads that take
`include_incubating` exist for the tools that work behind the site (labelling, the add
paths, evals), and no public route or MCP tool passes it.

Invariants: pure functions of (connection, filters, now, and the states in app/scope.py);
every count is a count of distinct jobs; percentages are over the filtered set, never the
whole table; with `include_incubating` left off, nothing returned names an incubating
place or belongs to an incubating track.
"""

import json
import re
import sqlite3
import statistics
from functools import lru_cache
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from app import scope
from app.db import live_job_clause
from app.extract import SENIORITY_LEVELS
from app.full_text import THIN_CHARS
from app.geo import CITIES, COLLECTING_SINCE, REMOTE_EU
from app.html_text import clean_posting_text
from app.ingest import (
    BLOCKED_EMPLOYERS,
    BLOCKED_SITES,
    DROPPED_SNIPPET_SITES,
    SALES_TEXT_EXCLUSIONS,
    SALES_TEXT_PHRASES,
    SALES_TITLE_PHRASES,
)
from app.rising import skill_change_calculation
from app.sources import registry

# Complete feeds list every live posting on every poll, so not seeing a job for
# FEED_OPEN_DAYS means it closed. Search sources are queried with a published-since limit
# (JSearch: the last week; Arbeitsagentur: the last 30 days; Arbeitnow's list holds only
# about the last week, HIR-787; Startup Jobs is read only 3 pages deep into a ~2,000-result
# search, HIR-842), so a job stops being re-seen
# at a fixed age whether or not it is still live, and absence there proves nothing; a hand
# add is seen once. A job known only from them is assumed open for MANUAL_OPEN_DAYS after
# its last sighting: 30 days, after which it is probably filled (HIR-533; it was 60, which
# kept weeks-dead postings ranked like live ones). When a complete feed has the job, only
# that feed's last sighting counts. FEED_OPEN_DAYS is 2 (HIR-739, was 3): the polls run
# daily, so one missed poll does not close a live job, and a taken-down posting leaves the
# list a day sooner. Either way a job whose posting link the daily check found dead is
# closed until a source lists it again (`posting_check`, app/posting_check.py).
# Which source is which kind is declared once, in the source registry (HIR-202).
FEED_SOURCES = registry.COMPLETE_SOURCES
SEARCH_SOURCES = registry.SEARCH_SOURCES
MANUAL_SOURCES = registry.MANUAL_SOURCES
FEED_OPEN_DAYS = 2
MANUAL_OPEN_DAYS = 30
WINDOWS = ("open", "30d", "90d", "all")
REQUIREMENTS = ("required", "all")
# The seniority levels are the ones the model's form allows (HIR-311): one list, so a new
# level cannot reach the model and be refused by the filter.
SENIORITIES = SENIORITY_LEVELS
# A filter-only value: the jobs whose posting names no level (HIR-671, the city page's
# "Not stated" option). Never a level the model may answer, so it is not in SENIORITIES;
# the MCP tools do not offer it.
SENIORITY_UNSTATED = "unstated"
# The job families a visitor may filter by (HIR-186): the live career tracks of
# app/scope.py, as they stood when the process started. Ingest assigns one to every new job
# from its title. `make_filters` asks scope again on every request, so a track that is
# incubating is refused as a filter value exactly like a name nobody ever defined (HIR-395).
FAMILIES = scope.live_tracks()
# Single-choice filters over the German / degree / production attributes. "open" on degree
# means a person without one can still apply: no degree named, marked optional, or
# equivalent experience accepted.
GERMAN_FILTERS = {
    "any": None,
    "none": "j.german IS NULL",
    "not_required": "(j.german IS NULL OR j.german = 'nice_to_have')",
    "required": "j.german = 'required'",
}
# Production experience (HIR-69): German's four keys exactly, so "not_required" means the
# same thing for both — not asked for, or asked for but marked optional.
PRODUCTION_FILTERS = {
    "any": None,
    "none": "j.production IS NULL",
    "not_required": "(j.production IS NULL OR j.production = 'nice_to_have')",
    "required": "j.production = 'required'",
}
DEGREE_FILTERS = {
    "any": None,
    "none": "j.degree IS NULL",
    "open": "(j.degree IS NULL OR j.degree_or_equivalent = 1 OR j.degree_requirement = 'nice_to_have')",
    "required": "(j.degree IS NOT NULL AND j.degree_or_equivalent = 0 AND j.degree_requirement = 'required')",
}
LEGACY_VERSION = "legacy"  # jobs imported with the hackathon extractor's skills and no real JD text
_NOT_LEGACY = "(j.extracted_version IS NULL OR j.extracted_version != 'legacy')"
# Read by the current extractor's line, not a legacy import and not waiting for its first
# reading (HIR-914, HIR-1082): a job the model has never read yet has no skills because
# nobody looked, so in the chart's denominator it pulled every share down after each
# collection. A job queued for a second reading after a repair (extracted_version cleared,
# read_version still set) keeps its stored skills on the chart until the new reading lands.
# The job list still shows unread jobs, marked unread (HIR-484). Both `extracted_version`
# and `read_version` are in the job_filter index (migration 061), so this keeps the chart's
# queries off the job rows (HIR-712). The `+` keeps SQLite off `extracted_version`'s own
# index: nearly every job has been read, so through it nearly every row is fetched whole,
# posting text included (HIR-1013).
_READ_NOT_LEGACY = (
    "((+j.extracted_version IS NOT NULL OR j.read_version IS NOT NULL)"
    " AND j.extracted_version IS NOT 'legacy'"
    " AND j.read_version IS NOT 'legacy')"
)
# Below this many characters the stored text is a fragment (a cut-off screenshot
# transcript, a teaser), not a posting: extraction finds little or nothing, and counting
# the job would only shrink every share on the chart. DECISIONS 2026-10-21.
MIN_TEXT_CHARS = 400
_LONG_ENOUGH = f"length(j.description_text) >= {MIN_TEXT_CHARS}"


# Stored postings whose title names a sales role, or whose text says the role carries a
# sales quota, are out of the chart, like the two kinds above; ingest no longer stores
# them, and nothing is deleted (DECISIONS 2026-11-16, HIR-246; 2026-12-10, HIR-319). Built
# from ingest's own tuples so the two cannot drift; tests/test_queries.py checks this SQL
# agrees with ingest.sales_title and ingest.sales_text posting by posting.
# The text half is one sum of `instr`s, written exactly as migration 057 indexes it, so the
# chart reads the answer from the job_filter index and never a posting's text (HIR-712):
# zero when no phrase is in the text (after stripping colleague exclusions, HIR-1243). A
# change to SALES_TEXT_PHRASES or SALES_TEXT_EXCLUSIONS needs a migration that rebuilds
# that index; the query-plan tests in tests/test_queries.py fail without one.
def _sales_text_expr(column: str) -> str:
    low = f"lower({column})"
    terms = []
    for phrase in SALES_TEXT_PHRASES:
        expr = low
        for excl in SALES_TEXT_EXCLUSIONS:
            if excl.startswith(phrase + " "):
                expr = f"replace({expr}, '{excl}', ' ')"
        terms.append(f"instr({expr}, '{phrase}')")
    return " + ".join(terms)


_SALES_TEXT_HITS = _sales_text_expr("j.description_text")
_NOT_SALES = (
    "("
    + " AND ".join(
        [f"lower(coalesce(j.title, '')) NOT LIKE '%{phrase}%'" for phrase in SALES_TITLE_PHRASES]
        + [f"({_SALES_TEXT_HITS}) = 0"]
    )
    + ")"
)
# related_skills: how many of the selected skill's jobs a skill must share before it is
# worth showing (below that, one odd stack of skills reads as a 4x lift), and how many of
# the ranked rows the panel gets. DECISIONS 2026-10-28.
MIN_CO_JOBS = 5
RELATED_LIMIT = 10
# related_skills: a skill in more than this share of the whole filter set is left out of the
# panel (HIR-80). Its row can be at most a third more common among the selected jobs than
# overall, and reads "100% · vs 80% of all jobs" whatever is selected, so it carries no signal.
BASELINE_CEILING = 0.75
# skills_together (HIR-672): how many of the most-asked skills the profile drawer may
# suggest from. Six are shown at a time and the row refills as skills are added, so the
# pool is a few rows' worth; past it a skill is too rarely asked to be a likely next one.
SUGGEST_POOL = 30
# rising_skills (HIR-232): the length of each of the two periods compared, how many risers
# and how many fallers the panel gets, and the smallest move, in percentage points, worth
# calling a rise or a fall (below 1 point the two shares can print as the same whole
# percent). Whether a move can be trusted at all is app.rising's call, not one of these.
RISING_DAYS = 28
RISING_LIMIT = 5
RISING_MIN_CHANGE = 1.0


def _days_ago(now: str, days: int) -> str:
    current_time = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (current_time - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Filters:
    cities: tuple[str, ...] = ()  # () = all
    seniorities: tuple[str, ...] = ()  # () = all, including unknown
    families: tuple[str, ...] = ()  # () = all; every job has one (HIR-186)
    german: str = "any"  # key of GERMAN_FILTERS
    degree: str = "any"  # key of DEGREE_FILTERS
    production: str = "any"  # key of PRODUCTION_FILTERS
    requirement: str = "required"  # 'required' | 'all'
    window: str = "open"  # 'open' | '30d' | '90d' | 'all'
    # Job list and related panel only, never the chart. Several ids mean AND: the jobs
    # that list every one of them. () = no skill filter.
    skill_ids: tuple[str, ...] = ()
    query: str = ""  # job list only: whole words in the company or title (HIR-664)
    text: str = ""  # job list only: words that must appear in the posting text


# --- the job set ----------------------------------------------------------------------


# The longest `text` a search takes. The full-text search slows down faster than the number of
# words (80,000 words took 40s on MCP; 25,000 words in 50,000 chars took 3.7s on /api/jobs), so
# a longer one is refused before it runs (HIR-1009, HIR-1239). A real search is a few words;
# this is about 200 of them.
MAX_TEXT = 1000


def make_filters(
    known_skills,
    *,
    cities=(),
    seniorities=(),
    families=(),
    requirement="required",
    window="open",
    german="any",
    degree="any",
    production="any",
    skill_ids=(),
    query="",
    text="",
) -> Filters:
    """Filters from request values, or ValueError naming the first bad one. The one check
    shared by the dashboard API and the MCP tools, so both accept exactly the same values.
    Cities are not checked: a place we don't collect matches no jobs. Several skill ids
    mean AND; deduplicated, order kept, so a skill sent twice adds no redundant clause."""
    for seniority in seniorities:
        if seniority not in SENIORITIES and seniority != SENIORITY_UNSTATED:
            raise ValueError(f"bad seniority {seniority!r}")
    for family in families:
        if family not in scope.live_tracks():
            raise ValueError(f"bad family {family!r}")
    if requirement not in REQUIREMENTS:
        raise ValueError(f"bad requirement {requirement!r}")
    if window not in WINDOWS:
        raise ValueError(f"bad window {window!r}")
    if german not in GERMAN_FILTERS:
        raise ValueError(f"bad german {german!r}")
    if degree not in DEGREE_FILTERS:
        raise ValueError(f"bad degree {degree!r}")
    if production not in PRODUCTION_FILTERS:
        raise ValueError(f"bad production {production!r}")
    for skill_id in skill_ids:
        if skill_id not in known_skills:
            raise ValueError(f"unknown skill {skill_id!r}")
    if len(text) > MAX_TEXT:
        raise ValueError(
            f"text must be at most {MAX_TEXT} characters (it has {len(text)}): search for a few words"
        )
    return Filters(
        cities=tuple(cities),
        seniorities=tuple(seniorities),
        families=tuple(families),
        requirement=requirement,
        window=window,
        german=german,
        degree=degree,
        production=production,
        skill_ids=tuple(dict.fromkeys(skill_ids)),
        query=query,
        text=text,
    )


_HAS_FEED = (
    f"EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id AND s.source IN {FEED_SOURCES})"
)


_FEED_SEEN = (
    f"EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id AND s.source IN {FEED_SOURCES}"
    f" AND s.last_seen >= ?)"
)


# A job retired as a copy of another (HIR-591, migration 038) is neither open nor public,
# whatever its dates say: its row is kept so nothing is deleted, but it shows nowhere.
_NOT_RETIRED = live_job_clause()


# A job whose posting link the daily check found dead (HIR-739, migration 045) is closed
# until a source lists it again: the dead link must be no older than the last sighting.
# Closed only from the moment it was found dead (HIR-881): asked as of an earlier moment
# (the "What's rising" periods), the job was still open then and counts.
_LINK_NOT_DEAD = (
    "NOT EXISTS (SELECT 1 FROM posting_check c WHERE c.job_id = j.id"
    " AND c.dead_at >= j.last_seen AND c.dead_at <= ?)"
)


def _open_cutoffs(now: str) -> tuple[str, str]:
    return _days_ago(now, FEED_OPEN_DAYS), _days_ago(now, MANUAL_OPEN_DAYS)


def open_clause(now: str) -> tuple[str, list]:
    """SQL (over alias j) that is true when the job counts as open (rule above FEED_SOURCES).
    A retired copy (`duplicate_of` set) is never open, nor is a job whose link was found
    dead since it was last seen and by `now` (`posting_check`)."""
    return (
        f"({_NOT_RETIRED} AND {_LINK_NOT_DEAD}"
        f" AND ({_FEED_SEEN} OR (NOT {_HAS_FEED} AND j.last_seen >= ?)))",
        # One `now` per placeholder in the dead-link rule: the counts benchmark swaps that
        # rule for one that asks nothing (tests/test_bench_counts.py), and takes no value.
        [
            *([now] * _LINK_NOT_DEAD.count("?")),
            *_open_cutoffs(now),
        ],
    )


def _marks(values) -> str:
    return ",".join("?" * len(values))


# The company name lowercased with the usual separators taken out: SQL's near-twin of
# `ingest.squashed_name`, which BLOCKED_EMPLOYERS is written in.
_SQUASHED_COMPANY = "lower(j.company)"
for _sep in (" ", "-", ".", "_", ",", "''"):
    _SQUASHED_COMPANY = f"replace({_SQUASHED_COMPANY}, '{_sep}', '')"


def _pure_snippet_sql() -> tuple[str, list[str]]:
    """Compact single-pass pure-SQLite `EXISTS (WITH ...)` predicate true when every
    `job_source` row for `j.id` (at least one) has an authority host in
    `DROPPED_SNIPPET_SITES` (mirrors `ingest.dropped_snippet_site`)."""
    checks = " OR ".join("h = ? OR h LIKE ?" for _ in DROPPED_SNIPPET_SITES)
    params: list[str] = []
    for site in DROPPED_SNIPPET_SITES:
        params.extend((site, f"%.{site}"))
    sql = (
        "EXISTS ("
        "WITH u(s) AS MATERIALIZED (SELECT lower(coalesce(url, '')) FROM job_source WHERE job_id = j.id), "
        "a(s) AS MATERIALIZED (SELECT CASE "
        "WHEN instr(s, '://') > 0 THEN substr(s, instr(s, '://') + 3) "
        "WHEN substr(s, 1, 2) = '//' THEN substr(s, 3) "
        "ELSE '' END FROM u), "
        "b(s) AS MATERIALIZED (SELECT substr(s, 1, min("
        "CASE WHEN instr(s, '/') > 0 THEN instr(s, '/') ELSE length(s) + 1 END, "
        "CASE WHEN instr(s, '?') > 0 THEN instr(s, '?') ELSE length(s) + 1 END, "
        "CASE WHEN instr(s, '#') > 0 THEN instr(s, '#') ELSE length(s) + 1 END) - 1) FROM a), "
        "c(s) AS MATERIALIZED (SELECT CASE WHEN instr(s, '@') > 0 "
        "THEN substr(s, instr(s, '@') + 1) ELSE s END FROM b), "
        "d(h) AS MATERIALIZED (SELECT rtrim(CASE WHEN instr(s, ':') > 0 "
        "THEN substr(s, 1, instr(s, ':') - 1) ELSE s END, '.') FROM c) "
        f"SELECT 1 FROM (SELECT count(*) AS n, sum(CASE WHEN {checks} THEN 0 ELSE 1 END) AS bad FROM d)"
        " WHERE n > 0 AND bad = 0)"
    )
    return sql, params


def public_clause() -> tuple[str, list]:
    """SQL (over alias j) true for the jobs the public may see (HIR-395): not on an
    incubating track, and not posted only for incubating places. A job with no place at
    all (some hand-added ones) is shown, unless a cleanup took its last place off
    (`job_place_removed`, HIR-653): then it is in no market we track and is hidden. Nor a job any of whose links goes to a
    site known to publish fake postings (HIR-441): ingest no longer stores those, and this
    keeps the ones stored before out of every public read, with nothing deleted. Built
    from ingest's own tuple, so the two cannot drift. Nor a copy retired into another job
    (HIR-591), in any window. Nor a job from an employer that hires stand-ins for other
    people's job interviews (HIR-748, `ingest.BLOCKED_EMPLOYERS`), for the same reason as
    the fake-posting sites. Nor a job whose *only* sightings are from dropped snippet-only
    aggregators (HIR-667, `ingest.DROPPED_SNIPPET_SITES`); multi-source jobs with any
    direct or other-board sighting remain visible. Nor a thin (< THIN_CHARS), already-read,
    non-legacy posting with zero skills stored (HIR-456), which has no fit score and stays
    stored for `full_text.thin_jobs()` to enrich."""
    pure_snip, pure_snip_params = _pure_snippet_sql()
    thin_no_skill = (
        f"NOT ({_READ_NOT_LEGACY} AND length(j.description_text) < ?"
        " AND NOT EXISTS (SELECT 1 FROM skill_mention zsm WHERE zsm.job_id = j.id))"
    )
    parts = [
        _NOT_RETIRED,
        "NOT EXISTS (SELECT 1 FROM job_source bs WHERE bs.job_id = j.id AND ("
        + " OR ".join("instr(lower(bs.url), ?) > 0" for _ in BLOCKED_SITES)
        + "))",
        f"NOT {pure_snip}",
        thin_no_skill,
        "NOT (j.extracted_version IS NULL AND j.read_version IS NULL AND j.unreadable_version IS NOT NULL)",
        f"coalesce({_SQUASHED_COMPANY}, '') NOT IN ({_marks(BLOCKED_EMPLOYERS)})",
        "(EXISTS (SELECT 1 FROM job_place pl WHERE pl.job_id = j.id)"
        " OR NOT EXISTS (SELECT 1 FROM job_place_removed pr WHERE pr.job_id = j.id))",
    ]
    params = list(BLOCKED_SITES) + pure_snip_params + [THIN_CHARS] + list(BLOCKED_EMPLOYERS)
    tracks = [*scope.incubating_tracks(), *scope.HIDDEN_FAMILIES]
    places = list(scope.incubating_places())
    if tracks:
        parts.append(f"(j.family IS NULL OR j.family NOT IN ({_marks(tracks)}))")
        params += tracks
    if places:
        parts.append(
            f"(NOT EXISTS (SELECT 1 FROM job_place ipl WHERE ipl.job_id = j.id"
            f" AND ipl.place IN ({_marks(places)}))"
            f" OR EXISTS (SELECT 1 FROM job_place lpl WHERE lpl.job_id = j.id"
            f" AND lpl.place NOT IN ({_marks(places)})))"
        )
        params += places + places
    return " AND ".join(parts), params


def _public_place(column: str) -> tuple[str, list]:
    """SQL true when `column` holds a place the public may see: per-place counts never
    carry an incubating place, even for a job that is shown under its live place."""
    places = list(scope.incubating_places())
    return (f"{column} NOT IN ({_marks(places)})", places) if places else ("1=1", [])


def is_public(conn: sqlite3.Connection, job_id: int) -> bool:
    """Does this job exist and may the public see it?"""
    public_rule, public_params = public_clause()
    return (
        conn.execute(
            f"SELECT 1 FROM job j WHERE j.id = ? AND {public_rule}", [job_id] + public_params
        ).fetchone()
        is not None
    )


def _menu_clause(menu: str, value, now: str) -> tuple[str, list]:
    """SQL (over alias j) true for the jobs one filter menu keeps at one setting, "" when
    that setting keeps every job. `menu` is a key of OPTION_DIMENSIONS, `value` what that
    field of Filters holds. The one place these rules are written: `job_set_clause` picks
    jobs with it and `option_counts` counts with it, so the two cannot disagree."""
    if menu == "seniorities":
        if not value:
            return "", []
        levels = [s for s in value if s != SENIORITY_UNSTATED]
        # `+` keeps SQLite off the level's own index: through it, every job at that level
        # (a third of them) is read whole, posting text included. The job_filter index
        # (migration 041) holds the level and answers the filter without the rows (HIR-712).
        either = [f"+j.seniority IN ({_marks(levels)})"] if levels else []
        if SENIORITY_UNSTATED in value:
            either.append("+j.seniority IS NULL")
        return f"({' OR '.join(either)})", levels
    if menu == "window":
        if value == "open":
            return open_clause(now)
        if value in ("30d", "90d"):
            return "j.last_seen >= ?", [_days_ago(now, 30 if value == "30d" else 90)]
        return "", []
    rules = {"german": GERMAN_FILTERS, "degree": DEGREE_FILTERS, "production": PRODUCTION_FILTERS}
    return rules[menu].get(value) or "", []


def job_set_clause(
    filters: Filters, now: str, include_legacy: bool = False, include_incubating: bool = False
) -> tuple[str, list]:
    """WHERE fragment (over alias j) selecting the jobs the filters describe.

    Unless include_incubating, only jobs the public may see (`public_clause`), and a city
    filter never matches through an incubating place.

    Unless include_legacy, four kinds of job are out of the chart (the job list shows them):
    jobs the model has not read yet, whose missing skills mean "not looked at" rather than
    "asks for none" (HIR-914), legacy imports, whose skills never came from the evaluated
    extractor, jobs whose
    text is shorter than MIN_TEXT_CHARS, a fragment rather than a posting, and jobs whose
    title names a sales role or whose text says it carries a sales quota, which are outside
    the market the chart measures (HIR-246, HIR-319).

    Returns (job_clause, job_params): the SQL text, and the values for its ? slots, in
    order. Callers name them that way and pass the params to the query beside the clause.
    """
    parts, params = ([] if include_legacy else [_READ_NOT_LEGACY, _LONG_ENOUGH, _NOT_SALES]), []
    cities = filters.cities
    if not include_incubating:
        public_rule, public_params = public_clause()
        if public_rule:
            parts.append(public_rule)
            params += public_params
        cities = tuple(city for city in filters.cities if city not in scope.incubating_places())
    if filters.cities and not cities:
        parts.append(
            "0=1"
        )  # only incubating places were asked for: no job, as for a place we do not collect
    elif cities:
        # Any of the job's places, not only its first: a Berlin + Munich job is in both (HIR-289).
        parts.append(
            f"EXISTS (SELECT 1 FROM job_place jpl WHERE jpl.job_id = j.id"
            f" AND jpl.place IN ({_marks(cities)}))"
        )
        params += list(cities)
    if filters.families:
        parts.append(f"j.family IN ({','.join('?' * len(filters.families))})")
        params += list(filters.families)
    for menu in OPTION_DIMENSIONS:
        menu_rule, menu_params = _menu_clause(menu, getattr(filters, menu), now)
        if menu_rule:
            parts.append(menu_rule)
            params += menu_params
    return (" AND ".join(parts) or "1=1"), params


def _mention_clause(filters: Filters, alias: str = "m") -> tuple[str, list]:
    if filters.requirement == "required":
        return f"{alias}.requirement = 'required'", []
    return "1=1", []


def _skills_clause(filters: Filters, prefix: str = "sm") -> tuple[str, list]:
    """SQL (over alias j) true for the jobs that list *every* skill in filters.skill_ids.

    One EXISTS per selected skill, ANDed: a skill set of two is read as "and", not "or".
    Each subquery gets its own alias, so the requirement filter applies per skill and the
    clause can sit beside an aggregate's own mention row. No skills selected: "1=1".

    Returns (skill_clause, skill_params): the SQL text, and the values for its ? slots,
    in order. The skills' counterpart of job_set_clause's (job_clause, job_params).
    """
    parts, params = [], []
    for index, skill_id in enumerate(filters.skill_ids):
        alias = f"{prefix}{index}"
        mention_clause, mention_params = _mention_clause(filters, alias)
        parts.append(
            f"EXISTS (SELECT 1 FROM skill_mention {alias}"
            f" WHERE {alias}.job_id = j.id AND {alias}.skill_id = ? AND {mention_clause})"
        )
        params += [skill_id] + mention_params
    return (" AND ".join(parts) or "1=1"), params


# --- posting-text search ----------------------------------------------------------------


def fts_query(text: str) -> str:
    """Turn what a person typed into an FTS5 MATCH expression: every word must appear.

    FTS5 reads bare input as a query language (AND/OR/NOT, NEAR, column filters, "*"), so
    typing `AND` or an unbalanced quote would either change the meaning or raise a syntax
    error. Each whitespace-separated word is therefore wrapped in double quotes, which
    makes it a literal string token, and the quoted words are ANDed. A word with no letter
    or digit ("&", "/", "-") is dropped (HIR-840): the index splits on punctuation, so it
    holds no token for such a word, and the quoted word would match no posting at all,
    emptying the whole search. Returns "" when nothing is left to search for, which the
    caller reads as "no text filter".
    """
    # A null character ends the string inside SQLite's full-text parser, which then fails
    # with "unterminated string" (16 Dec); it is never part of a word anyone types.
    words = [word.replace('"', "") for word in text.replace("\x00", " ").split()]
    return " AND ".join(f'"{word}"' for word in words if any(ch.isalnum() for ch in word))


_FTS_CLAUSE = "j.id IN (SELECT rowid FROM job_fts WHERE job_fts MATCH ?)"


# --- company/title search -----------------------------------------------------------------

# The company-and-title box matches whole words (HIR-664): "intern" finds "Intern (m/w/d)"
# and "Data Intern", not "Internationaler Versicherungsmakler". What was typed is one
# phrase, as before; only its two ends must sit on a word edge (no letter, digit or "_"
# on the far side). SQLite's LIKE cannot see word edges, so the clause calls a small
# Python function registered on the connection just before the query runs.
_WORDS_FN = "hr_has_words"


@lru_cache(maxsize=64)
def _word_pattern(typed: str) -> re.Pattern:
    words = [re.escape(word) for word in typed.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)


def has_words(haystack: str | None, typed: str) -> bool:
    """True when `typed` appears in `haystack` as whole words, case ignored."""
    if not haystack or not typed.split():
        return False
    return bool(_word_pattern(typed).search(haystack))


def _register_words(conn: sqlite3.Connection) -> None:
    conn.create_function(
        _WORDS_FN, 2, lambda haystack, typed: int(has_words(haystack, typed)), deterministic=True
    )


# --- stats ------------------------------------------------------------------------------


def stats(conn: sqlite3.Connection, now: str, skills_tracked: int) -> dict:
    """The header's counts. Every one is over the jobs the public may see (HIR-395): an
    incubating place or track adds to none of them, and is no key of the two breakdowns."""
    public_rule, public_params = public_clause()
    open_rule, open_params = open_clause(now)
    place_clause, place_params = _public_place("jpl.place")
    # Evaluate visibility and status once per job. Only the two city breakdowns
    # expand a multi-place posting, so it still counts once in every global total.
    row = conn.execute(
        f"""
        WITH eligible AS MATERIALIZED (
            SELECT j.id, j.family, lower(j.company) company, j.last_seen,
                   ({open_rule}) is_open, j.extracted_version = ? legacy,
                   ({_NOT_LEGACY} AND NOT {_LONG_ENOUGH}) too_short,
                   ({GERMAN_FILTERS["required"]}) german,
                   ({DEGREE_FILTERS["required"]}) degree,
                   ({PRODUCTION_FILTERS["required"]}) production
            FROM job j WHERE {public_rule}
        ), places AS MATERIALIZED (
            SELECT e.family, jpl.place FROM eligible e
            CROSS JOIN job_place jpl ON jpl.job_id = e.id
            WHERE e.is_open AND {place_clause}
        )
        SELECT count(*) jobs, count(*) FILTER (WHERE is_open) opened,
               count(DISTINCT company) companies, max(last_seen) last_updated,
               count(*) FILTER (WHERE legacy) legacy, count(*) FILTER (WHERE too_short) too_short,
               count(*) FILTER (WHERE is_open AND german) german,
               count(*) FILTER (WHERE is_open AND degree) degree,
               count(*) FILTER (WHERE is_open AND production) production,
               (SELECT json_group_object(place, n) FROM (
                   SELECT place, count(*) n FROM places GROUP BY place
               )) by_city,
               (SELECT json_group_object(family, n) FROM (
                   SELECT family, count(*) n FROM eligible
                   WHERE is_open AND family IS NOT NULL GROUP BY family
               )) by_family,
               (SELECT json_group_array(json_array(family, place, n)) FROM (
                   SELECT family, place, count(*) n FROM places
                   WHERE family IS NOT NULL GROUP BY family, place
               )) by_family_city
        FROM eligible
        """,
        open_params + [LEGACY_VERSION] + public_params + place_params,
    ).fetchone()
    by_family_city: dict[str, dict[str, int]] = {}
    for family, place, n in json.loads(row["by_family_city"]):
        by_family_city.setdefault(family, {})[place] = n
    return {
        "jobs": row["jobs"],
        "open": row["opened"],
        "open_by_city": json.loads(row["by_city"]),
        "open_by_family": json.loads(row["by_family"]),
        "open_by_family_city": by_family_city,
        "companies": row["companies"],
        "skills_tracked": skills_tracked,
        "last_updated": row["last_updated"],
        "legacy": row["legacy"],
        "too_short": row["too_short"],
        "open_german_required": row["german"],
        "open_degree_required": row["degree"],
        "open_production_required": row["production"],
        "open_rule": {"feed_days": FEED_OPEN_DAYS, "manual_days": MANUAL_OPEN_DAYS},
    }


# --- skill frequencies -----------------------------------------------------------------


def _skill_rows(counts: dict[str, int], total: int) -> list[dict]:
    """One row per skill from {skill_id: n}: count and pct over `total`, the denominator
    the caller chose. Sorted by count desc, then id. The shared tail of the chart, the
    related-skills panel and the drawer's suggestions."""
    return [
        {"skill_id": skill_id, "count": n, "pct": round(100 * n / total, 1) if total else 0.0}
        for skill_id, n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def _job_bits(ids: str | None) -> int:
    """SQL's group_concat of job ids as one number with a bit set per job. The jobs two such
    sets share are `a & b`, and `.bit_count()` is how many."""
    bits = 0
    for job_id in (ids or "").split(","):
        if job_id:
            bits |= 1 << int(job_id)
    return bits


def _jobs_by_skill(
    conn: sqlite3.Connection, filters: Filters, now: str, with_places: bool = False
) -> tuple[int, dict[str, int], dict[str, int]]:
    """Which jobs of the filter set (`job_set_clause`; filters.skill_ids is not applied)
    list each skill, read once, so every count over them needs no further query (HIR-1013).

    Returns (total, skills, places): `total` jobs in the set, `skills` {skill_id: jobs} for
    the mentions the requirement filter keeps, and, with_places, `places` {place: jobs} for
    the places the public may see, in name order. Jobs are sets as `_job_bits` makes them.
    """
    job_clause, job_params = job_set_clause(filters, now)
    mention_clause, mention_params = _mention_clause(filters)
    # The jobs are picked first, once, and only their mentions are read (HIR-372). Joined
    # the other way round, SQLite walked every stored mention and re-checked the whole job
    # filter for each one, posting text included: many times the work, on the request
    # every page makes. CROSS JOIN is SQLite's way of fixing the join order as written.
    sql = (
        f"WITH js AS MATERIALIZED (SELECT j.id FROM job j WHERE {job_clause})"
        f" SELECT 'total' kind, NULL name, count(js.id) jobs FROM js"
        f" UNION ALL SELECT 'skill', m.skill_id, group_concat(m.job_id) FROM js"
        f" CROSS JOIN skill_mention m ON m.job_id = js.id"
        f" WHERE {mention_clause} GROUP BY m.skill_id"
    )
    params = job_params + mention_params
    if with_places:
        place_clause, place_params = _public_place("jpl.place")
        sql += (
            f" UNION ALL SELECT 'place', jpl.place, group_concat(jpl.job_id) FROM js"
            f" CROSS JOIN job_place jpl ON jpl.job_id = js.id"
            f" WHERE {place_clause} GROUP BY jpl.place"
        )
        params += place_params
    total, skills, places = 0, {}, {}
    for kind, name, jobs in conn.execute(sql, params):
        if kind == "total":
            total = jobs
        else:
            (skills if kind == "skill" else places)[name] = _job_bits(jobs)
    return total, skills, dict(sorted(places.items()))


def _counts(jobs_by_skill: dict[str, int]) -> dict[str, int]:
    return {skill_id: jobs.bit_count() for skill_id, jobs in jobs_by_skill.items()}


def skill_frequency(
    conn: sqlite3.Connection,
    filters: Filters,
    now: str,
    *,
    with_places: bool = True,
    with_city_totals: bool = False,
) -> dict:
    """{'total': n_jobs, 'skills': [{skill_id, count, pct, by_city: {city: count}}...]} sorted by count desc."""
    need_places = with_places or with_city_totals
    total, jobs, places = _jobs_by_skill(conn, filters, now, with_places=need_places)
    skills = _skill_rows(_counts(jobs), total)
    if with_places:
        # A job in two places counts once in `count` and once in each place's `by_city` (HIR-289).
        for skill in skills:
            listing = jobs[skill["skill_id"]]
            skill["by_city"] = {
                place: n for place, there in places.items() if (n := (listing & there).bit_count())
            }
    result = {"total": total, "skills": skills}
    if with_city_totals:
        # The place sets include eligible jobs even when they have no matching mentions.
        result["city_totals"] = _counts(places)
    return result


def related_skills(conn: sqlite3.Connection, filters: Filters, now: str) -> dict:
    """What the jobs listing every skill in filters.skill_ids also list.

    Returns {'selected_count', 'total', 'skills': [...]}; with one skill selected the
    answer is identical to the single-skill version this grew out of.

    Every number is over the current filter set (city, seniority, German, degree, window),
    never over all jobs: `total` is that whole set, `selected_count` the jobs in it that
    list the selected skill, and each row's

      pct      = count / selected_count          — the share people read
      base_pct = base count / total              — the same skill across the whole set
      lift     = (count/selected_count) / (base/total)

    Lift is what *selects* the list (Python tops every raw share list; lift surfaces the
    skills that are specific to these jobs), and it comes from the counts, never from the
    rounded percentages. The RELATED_LIMIT rows it picks are then returned by pct desc,
    count desc, so the panel reads top-down by the number it shows. Rows seen in fewer than
    MIN_CO_JOBS of the selected jobs are dropped — one odd stack otherwise reads as a 4x lift.
    Every selected skill is excluded from the rows. No skill selected, or no job in the
    filter set listing all of them: no rows. Several skills are ANDed (`_skills_clause`),
    so `selected_count` shrinks as skills are added and MIN_CO_JOBS prunes the rows
    faster; `selected_count > 0` with no rows is that pruning, and the UI says so.
    A skill in more than BASELINE_CEILING of the whole set (Python, most days) is dropped
    too, judged from the counts: next to any selection it reads near 100% and says nothing.
    """
    total, jobs, _ = _jobs_by_skill(conn, filters, now)
    empty = {"selected_count": 0, "total": total, "skills": []}
    if not filters.skill_ids or not total:
        return empty
    # The jobs listing every selected skill, under the same requirement filter as the
    # mentions: what `_skills_clause` selects in the job list.
    selected = jobs.get(filters.skill_ids[0], 0)
    for skill_id in filters.skill_ids[1:]:
        selected &= jobs.get(skill_id, 0)
    selected_count = selected.bit_count()
    if not selected_count:
        return empty
    base_count = _counts(jobs)  # the baseline, by construction the same filter set
    beside = {
        skill_id: (listing & selected).bit_count()
        for skill_id, listing in jobs.items()
        if skill_id not in filters.skill_ids
    }
    skills = []
    for skill in _skill_rows(beside, selected_count):
        if skill["count"] < MIN_CO_JOBS:
            continue
        base_job_count = base_count[skill["skill_id"]]
        if base_job_count > BASELINE_CEILING * total:
            continue
        skill["base_pct"] = round(100 * base_job_count / total, 1)
        skill["lift"] = round((skill["count"] / selected_count) / (base_job_count / total), 3)
        skills.append(skill)
    skills.sort(key=lambda skill: (-skill["lift"], -skill["count"], skill["skill_id"]))
    top = skills[:RELATED_LIMIT]
    # Lift picks the ten; the panel then reads top-down by the number it shows. (Every row
    # here shares the denominator selected_count, so pct ranks exactly as count does.)
    top.sort(key=lambda skill: (-skill["pct"], -skill["count"], skill["skill_id"]))
    return {"selected_count": selected_count, "total": total, "skills": top}


def skills_together(conn: sqlite3.Connection, filters: Filters, now: str) -> dict:
    """The profile drawer's suggested skills (HIR-672, spec §7a item 6), unranked.

    Returns {'total', 'skills': [{skill_id, count, pct}...], 'together': {id: {other: n}}}:
    `skills` is the SUGGEST_POOL most-asked skills of the filter set (count desc, then id),
    and `together[a][b]` the jobs in the set that list both pool skill `a` and skill `b`,
    for every `b` seen beside it (never `a` itself). The requirement filter applies to both
    sides, so with "required" a pair counts only jobs that require both.

    The ranking happens in the browser, against the profile there: the server is never
    told the profile (DECISIONS 2026-11-01). That is why `b` ranges over every skill rather
    than the visitor's: whatever they add, the row refills without another request.
    """
    total, jobs, _ = _jobs_by_skill(conn, filters, now)
    pool = _skill_rows(_counts(jobs), total)[:SUGGEST_POOL]
    together = {
        a["skill_id"]: {
            b: n
            for b, listing in sorted(jobs.items())
            if b != a["skill_id"] and (n := (listing & jobs[a["skill_id"]]).bit_count())
        }
        for a in pool
    }
    return {"total": total, "skills": pool, "together": together}


def skill_salaries(
    conn: sqlite3.Connection, filters: Filters, now: str, skill_ids: list[str]
) -> dict[str, dict]:
    """The typical stated salary of the jobs behind each of `skill_ids` (HIR-557).

    The jobs are the ones skill_frequency counts for a skill under the same filters, and,
    when filters.skill_ids names skills, only those that list every one of them, as
    related_skills counts them. Of those, only jobs stating a yearly US-dollar salary
    count (SALARY_CURRENCY, SALARY_PERIOD): pay in another currency or per hour is never
    put in the same median. A job stating only a top figure ("up to X", no min, HIR-570)
    has no middle and does not count.

    Returns {skill_id: {"median_salary_mid", "salary_n"}} for every id asked for:
    salary_n is how many jobs the median is built on; median_salary_mid is the median of
    each job's (min + max) / 2, rounded to a whole amount, or None when salary_n is below
    MIN_SALARY_JOBS, as too few to say anything.
    """
    out = {sid: {"median_salary_mid": None, "salary_n": 0} for sid in skill_ids}
    if not skill_ids:
        return out
    job_clause, job_params = job_set_clause(filters, now)
    mention_clause, mention_params = _mention_clause(filters)
    selected_clause, selected_params = _skills_clause(filters)
    mids: dict[str, list[float]] = {}
    # Materialize the filtered jobs first, then keep only those with a yearly USD salary
    # before joining skill_mention (HIR-1269): avoids SQLite walking skill_mention first
    # and re-fetching full job rows (posting text included) across 50 skills.
    if len(filters.cities) == 1:
        city = filters.cities[0]
        paid_cte = (
            "paid AS MATERIALIZED ("
            "SELECT js.id AS job_id,"
            " CASE WHEN b.job_id IS NOT NULL THEN b.salary_min ELSE f.salary_min END AS salary_min,"
            " CASE WHEN b.job_id IS NOT NULL THEN b.salary_max ELSE f.salary_max END AS salary_max"
            " FROM js"
            " LEFT JOIN job_pay_band b ON b.job_id = js.id AND b.place = ? AND b.active = 1"
            " LEFT JOIN job_facts f ON f.job_id = js.id"
            " WHERE CASE WHEN b.job_id IS NOT NULL THEN b.salary_min ELSE f.salary_min END IS NOT NULL"
            " AND CASE WHEN b.job_id IS NOT NULL THEN b.salary_currency ELSE f.salary_currency END = ?"
            " AND CASE WHEN b.job_id IS NOT NULL THEN b.salary_period ELSE f.salary_period END = ?"
            ")"
        )
        paid_params = [city, SALARY_CURRENCY, SALARY_PERIOD]
    else:
        paid_cte = (
            "paid AS MATERIALIZED ("
            "SELECT js.id AS job_id, f.salary_min, f.salary_max FROM js"
            " CROSS JOIN job_facts f ON f.job_id = js.id"
            " WHERE f.salary_min IS NOT NULL AND f.salary_currency = ? AND f.salary_period = ?"
            ")"
        )
        paid_params = [SALARY_CURRENCY, SALARY_PERIOD]
    for row in conn.execute(
        f"WITH js AS MATERIALIZED ("
        f"SELECT j.id FROM job j WHERE {job_clause} AND {selected_clause}"
        f"), {paid_cte}"
        f" SELECT DISTINCT m.skill_id, paid.job_id, paid.salary_min, paid.salary_max"
        f" FROM paid CROSS JOIN skill_mention m ON m.job_id = paid.job_id"
        f" WHERE {mention_clause} AND m.skill_id IN ({_marks(skill_ids)})",
        job_params + selected_params + paid_params + mention_params + list(skill_ids),
    ):
        mids.setdefault(row["skill_id"], []).append((row["salary_min"] + row["salary_max"]) / 2)
    for sid, values in mids.items():
        out[sid] = {
            "median_salary_mid": round(statistics.median(values))
            if len(values) >= MIN_SALARY_JOBS
            else None,
            "salary_n": len(values),
        }
    return out


def city_totals(conn: sqlite3.Connection, filters: Filters, now: str) -> dict[str, int]:
    """Jobs per city in the filtered set — the denominators for compare mode."""
    job_clause, job_params = job_set_clause(filters, now)
    place_clause, place_params = _public_place("jpl.place")
    # Jobs first (CROSS JOIN fixes the order as written, HIR-712): their filter is answered
    # from the job_filter index. Places first, SQLite fetched every job's row by id, and a
    # row holds the whole posting text: ~40 MB read per request on a copy of the live data.
    return {
        row["place"]: row["n"]
        for row in conn.execute(
            f"SELECT jpl.place, count(*) n FROM job j CROSS JOIN job_place jpl ON jpl.job_id = j.id"
            f" WHERE {job_clause} AND {place_clause} GROUP BY jpl.place",
            job_params + place_params,
        )
    }


# --- what's rising ----------------------------------------------------------------------


def _open_during(
    conn: sqlite3.Connection, filters: Filters, start: str, end: str
) -> tuple[int, dict[str, int]]:
    """(jobs open at any moment between start and end, {skill_id: how many of them list it}).

    Open during a period = first seen by its end, and still open at its start by the
    dashboard's own open rule (`open_clause`, asked as of `start`): so a job counts in every
    period it was open in, and a job that stays open counts in both periods compared."""
    base_clause, base_params = job_set_clause(replace(filters, window="all"), end)
    open_rule, open_params = open_clause(start)
    where, params = (
        f"{base_clause} AND j.first_seen <= ? AND {open_rule}",
        base_params + [end] + open_params,
    )
    mention_clause, mention_params = _mention_clause(filters)
    total = conn.execute(f"SELECT count(*) FROM job j WHERE {where}", params).fetchone()[0]
    # Jobs first, then only their mentions, as skill_frequency does (HIR-372, HIR-378).
    rows = conn.execute(
        f"WITH js AS MATERIALIZED (SELECT j.id FROM job j WHERE {where})"
        f" SELECT m.skill_id, count(DISTINCT m.job_id) n FROM js"
        f" CROSS JOIN skill_mention m ON m.job_id = js.id"
        f" WHERE {mention_clause} GROUP BY m.skill_id",
        params + mention_params,
    )
    return total, {row["skill_id"]: row["n"] for row in rows}


def rising_skills(
    conn: sqlite3.Connection,
    filters: Filters,
    now: str,
    skill_added: dict[str, str],
    collecting_since: dict[str, str] = COLLECTING_SINCE,
) -> dict:
    """Skills asked for by a larger or smaller share of open jobs in the last RISING_DAYS
    days than in the RISING_DAYS before (HIR-232), for the filters' cities and families.

    Reads only `cities` (none = every live place), `families` and `requirement` from filters.
    An incubating place is no part of the answer (HIR-395): it is not among "every live
    place", so its recent start date cannot hold the whole comparison back, and asked for
    by name it answers like a place we do not collect.
    The shares, the change and whether a change can be trusted are app.rising's
    `skill_change_calculation`, with its own thresholds; nothing here repeats them.

    Two things are held back, because their early numbers would be an artefact:
    - a place whose collection began after the earlier period started (`collecting_since`,
      or a place with no date there): everything open on its first day was "first seen"
      that day, so every skill would look as if it rose. A place named in the filters holds
      the whole answer back: status 'not_enough_data', reason 'new_city', and `ready_from`
      the first day both periods are covered for all of them. With no place named, the
      comparison runs over the live places that are ready and leaves the others out
      (HIR-442), so one newly launched city does not hide the answer for every other;
      only when none is ready is it 'new_city', `ready_from` the day the first one is.
      `places` says which: `included` (the places counted; empty when nothing was) and
      `excluded` ({place, ready_from}, ready_from null for a place we do not collect).
    - a skill added to the list after the earlier period started (`skill_added`, or a skill
      with no date there): postings that closed before it existed were never read with it.

    Otherwise status is 'ok' when at least one skill had enough jobs behind it to compare,
    else 'not_enough_data' with reason 'few_jobs'. `risers` and `fallers` each hold at most
    RISING_LIMIT rows, largest move first, and only moves of RISING_MIN_CHANGE points or
    more; each row carries both counts and both shares.
    """
    current_start, previous_start = _days_ago(now, RISING_DAYS), _days_ago(now, 2 * RISING_DAYS)
    result = {
        "status": "not_enough_data",
        "reason": "new_city",
        "ready_from": None,
        "window_days": RISING_DAYS,
        "current": {"start": current_start, "end": now, "open_jobs": None},
        "previous": {"start": previous_start, "end": current_start, "open_jobs": None},
        "places": {"included": [], "excluded": []},
        "risers": [],
        "fallers": [],
    }
    hidden = scope.incubating_places()
    ready, waiting = [], []
    for place in filters.cities or scope.live_places():
        since = None if place in hidden else collecting_since.get(place)
        if since is not None and since <= previous_start[:10]:
            ready.append(place)
        else:
            ready_from = (
                None
                if since is None
                else (
                    datetime.strptime(since, "%Y-%m-%d") + timedelta(days=2 * RISING_DAYS)
                ).strftime("%Y-%m-%d")
            )
            waiting.append({"place": place, "ready_from": ready_from})
    result["places"]["excluded"] = waiting
    if waiting and (filters.cities or not ready):
        # Named places wait for the last of them; with none named, for the first to be ready.
        dates = [w["ready_from"] for w in waiting]
        if filters.cities:
            ready_from = None if None in dates else max(dates)
        else:
            ready_from = min((d for d in dates if d), default=None)
        return {**result, "ready_from": ready_from}
    result["places"]["included"] = ready
    if waiting:
        filters = replace(filters, cities=tuple(ready))

    current_total, current_counts = _open_during(conn, filters, current_start, now)
    previous_total, previous_counts = _open_during(conn, filters, previous_start, current_start)
    result["current"]["open_jobs"], result["previous"]["open_jobs"] = current_total, previous_total
    rows, comparable = [], False
    for skill_id in sorted(set(current_counts) | set(previous_counts)):
        if skill_added.get(skill_id, "9999-12-31") > previous_start[:10]:
            continue
        calculation = skill_change_calculation(
            current_counts.get(skill_id, 0),
            current_total,
            previous_counts.get(skill_id, 0),
            previous_total,
        )
        if calculation is None:
            continue
        comparable = True
        if abs(calculation["total_change"]) >= RISING_MIN_CHANGE:
            rows.append(
                {
                    "skill_id": skill_id,
                    "current_count": current_counts.get(skill_id, 0),
                    "previous_count": previous_counts.get(skill_id, 0),
                    "current_share": round(calculation["current_share"], 1),
                    "previous_share": round(calculation["previous_share"], 1),
                    "change": round(calculation["total_change"], 1),
                }
            )
    if not comparable:
        return {**result, "reason": "few_jobs"}
    rows.sort(key=lambda row: (-abs(row["change"]), row["skill_id"]))
    return {
        **result,
        "status": "ok",
        "reason": None,
        "risers": [row for row in rows if row["change"] > 0][:RISING_LIMIT],
        "fallers": [row for row in rows if row["change"] < 0][:RISING_LIMIT],
    }


# --- jobs -------------------------------------------------------------------------------

_PLACE_ORDER = {place: position for position, place in enumerate([*CITIES, REMOTE_EU])}


def _places(
    conn: sqlite3.Connection, job_ids: list[int], include_incubating: bool = False
) -> dict[int, list[str]]:
    """{job id: every place it is posted for}, in geo's order, so the job's own city (the
    first place) leads (HIR-289). Incubating places are left out unless asked for."""
    places_by_job: dict[int, list[str]] = {job_id: [] for job_id in job_ids}
    place_clause, place_params = ("1=1", []) if include_incubating else _public_place("place")
    if job_ids:
        for row in conn.execute(
            f"SELECT job_id, place FROM job_place WHERE job_id IN ({_marks(job_ids)}) AND {place_clause}",
            job_ids + place_params,
        ):
            places_by_job[row["job_id"]].append(row["place"])
    for job_places in places_by_job.values():
        job_places.sort(key=lambda place: (_PLACE_ORDER.get(place, len(_PLACE_ORDER)), place))
    return places_by_job


def _shown_city(city: str | None, places: list[str], include_incubating: bool) -> str | None:
    """The job's own city, unless that city is incubating: then the first place the public
    may see, so a job shown for its live place never names its incubating one."""
    if include_incubating or city not in scope.incubating_places():
        return city
    return places[0] if places else None


# A job's stated salary (HIR-557): the same stored value the opened job's Salary box shows
# (app/job_facts.py, HIR-545), as written there: base pay, in the posting's own currency
# and period. No row, or no salary in it, means the posting does not state pay.
_SALARY_MAX = "(SELECT f.salary_max FROM job_facts f WHERE f.job_id = j.id)"

SORTS = {
    "newest": "j.first_seen DESC, j.id DESC",
    "oldest": "j.first_seen ASC, j.id ASC",
    "reposts": "j.repost_count DESC, j.first_seen DESC",
    "company": "lower(j.company) ASC, j.first_seen DESC",
    # Highest stated maximum first; jobs that state no pay last, newest first among them.
    "salary": f"{_SALARY_MAX} IS NULL, {_SALARY_MAX} DESC, j.first_seen DESC, j.id DESC",
}
# The per-skill typical salary (HIR-557) counts only yearly US-dollar pay, so amounts in
# different currencies or per hour are never put together, and needs this many jobs
# stating such pay before it gives a figure.
SALARY_CURRENCY, SALARY_PERIOD = "USD", "year"
MIN_SALARY_JOBS = 5


def _salary(row) -> dict | None:
    """{min, max, currency, period} from a row or dict holding the job_facts salary
    columns, or None when the posting states no pay. min is None for "up to X" (HIR-570)."""
    if row["salary_max"] is None:
        return None
    return {
        "min": row["salary_min"],
        "max": row["salary_max"],
        "currency": row["salary_currency"],
        "period": row["salary_period"],
    }


def _salary_max_sql(filters: Filters) -> tuple[str, list]:
    """SQL expression for a job's effective salary_max under `filters` (HIR-1288)."""
    if len(filters.cities) == 1:
        return (
            "COALESCE("
            "(SELECT b.salary_max FROM job_pay_band b WHERE b.job_id = j.id AND b.place = ? AND b.active = 1),"
            f" {_SALARY_MAX})",
            [filters.cities[0]],
        )
    return _SALARY_MAX, []


def _pay_bands(
    conn: sqlite3.Connection,
    job_ids: list[int],
    include_incubating: bool = False,
    only_places: tuple[str, ...] = (),
) -> dict[int, list[dict]]:
    """Active per-city/zone salary bands keyed by job_id (HIR-1288)."""
    out: dict[int, list[dict]] = {job_id: [] for job_id in job_ids}
    if not job_ids:
        return out
    where = [f"job_id IN ({_marks(job_ids)})", "active = 1"]
    params: list = list(job_ids)
    if not include_incubating:
        place_sql, place_params = _public_place("place")
        where.append(place_sql)
        params += place_params
    if only_places:
        where.append(f"place IN ({_marks(only_places)})")
        params += list(only_places)
    for r in conn.execute(
        "SELECT job_id, place, zone_label, salary_min, salary_max, salary_currency, salary_period"
        f" FROM job_pay_band WHERE {' AND '.join(where)} ORDER BY job_id, place",
        params,
    ):
        out[r["job_id"]].append(
            {
                "place": r["place"],
                "zone_label": r["zone_label"],
                "min": r["salary_min"],
                "max": r["salary_max"],
                "currency": r["salary_currency"],
                "period": r["salary_period"],
            }
        )
    return out


def _status(
    row,
    now: str,
    sources: list[dict],
    dead_at: str | None = None,
    cutoffs: tuple[str, str] | None = None,
) -> str:
    """Python twin of open_clause, over a job row and its job_source rows (need last_seen,
    and duplicate_of when present) and the time its posting link was last found dead
    (`posting_check.dead_at`), if ever. A retired copy (`duplicate_of` set) is never open
    (HIR-678)."""
    if (row["duplicate_of"] if "duplicate_of" in row.keys() else None) is not None:
        return "closed"
    if dead_at is not None and row["last_seen"] <= dead_at <= now:
        return "closed"
    feed_seen = [source["last_seen"] for source in sources if source["source"] in FEED_SOURCES]
    if feed_seen:
        feed_cutoff = cutoffs[0] if cutoffs else _days_ago(now, FEED_OPEN_DAYS)
        return "open" if max(feed_seen) >= feed_cutoff else "closed"
    manual_cutoff = cutoffs[1] if cutoffs else _days_ago(now, MANUAL_OPEN_DAYS)
    return "open" if row["last_seen"] >= manual_cutoff else "closed"


def apply_url(sources: list[dict]) -> str | None:
    """The link the job's Apply button goes to, and the one the daily link check opens
    (HIR-843): the likeliest live one. An unflagged link always beats a link marked
    `link_mismatch` (HIR-532), though a job whose only link is marked still keeps showing
    it. Then a complete feed's or company board's link first (that source lists every live
    posting, so a link it still lists is live), then the kept job's own sightings ahead of
    links moved from a folded copy (`folded`, HIR-1111), then the most recently seen, then
    the earliest sighting. None when no sighting has a link. Needs each source's source,
    url, first_seen and last_seen (and folded / link_mismatch when present). Pure."""
    with_url = sorted((s for s in sources if s.get("url")), key=lambda s: s["first_seen"])
    if not with_url:
        return None
    # Stable sort: ties keep the earliest sighting first.
    with_url.sort(
        key=lambda s: (
            not s.get("link_mismatch"),
            s["source"] in FEED_SOURCES,
            not s.get("folded"),
            s["last_seen"],
        ),
        reverse=True,
    )
    return with_url[0]["url"]


def _job_list_clause(
    filters: Filters, now: str, include_incubating: bool = False, min_salary: int | None = None
) -> tuple[str, list]:
    """WHERE fragment (over alias j) for the job list's jobs: the job set (legacy and short
    postings included, as the list shows them), every selected skill, the company/title
    words and the posting-text words. One clause for list_jobs and text_counts, so a
    count and the page of jobs behind it cannot disagree.

    min_salary (the MCP tools only, HIR-557; the dashboard has no such filter, so it is
    not one of Filters): only jobs whose stated salary max is at least this, in the
    job's own currency and period. A job that states no pay is left out."""
    job_clause, job_params = job_set_clause(
        filters, now, include_legacy=True, include_incubating=include_incubating
    )
    params = list(job_params)
    where = [job_clause]
    if filters.skill_ids:
        skill_clause, skill_params = _skills_clause(filters, "m")  # every selected skill, ANDed
        where.append(skill_clause)
        params += skill_params
    if filters.query.strip():
        typed = filters.query.strip()
        where.append(f"({_WORDS_FN}(j.company, ?) OR {_WORDS_FN}(j.title, ?))")
        params += [typed, typed]
    match = fts_query(filters.text)
    if match:
        where.append(_FTS_CLAUSE)
        params.append(match)
    if min_salary is not None:
        sal_expr, sal_params = _salary_max_sql(filters)
        where.append(f"{sal_expr} >= ?")
        params += sal_params + [min_salary]
    return " AND ".join(where), params


def matching_job_ids(
    conn: sqlite3.Connection, filters: Filters, now: str, job_ids: list[int]
) -> list[int]:
    """Which of `job_ids` the job list would show under these filters, smallest id first.
    The same clause as list_jobs, so a signed-in person's list can take their archived
    jobs out of list_jobs's total exactly (HIR-740)."""
    if not job_ids:
        return []
    _register_words(conn)
    where_sql, params = _job_list_clause(filters, now)
    return [
        r[0]
        for r in conn.execute(
            f"SELECT j.id FROM job j WHERE {where_sql}"
            " AND j.id IN (SELECT value FROM json_each(?)) ORDER BY j.id",
            params + [json.dumps(list(job_ids))],
        )
    ]


def matching_job_ids_by_city(
    conn: sqlite3.Connection, filters: Filters, now: str, job_ids: list[int]
) -> dict[str, list[int]]:
    """matching_job_ids split over the cities in the filter, as city_split counts them: a
    job posted for two of the chosen cities is under both. In compare mode the list takes
    these off each city's number beside its count (HIR-766). Empty without a city filter."""
    if not job_ids or not filters.cities:
        return {}
    _register_words(conn)
    where_sql, params = _job_list_clause(filters, now)
    place_clause, place_params = _public_place("jpl.place")
    by_city: dict[str, list[int]] = {}
    for row in conn.execute(
        f"SELECT DISTINCT j.id, jpl.place FROM job j JOIN job_place jpl ON jpl.job_id = j.id"
        f" WHERE {where_sql} AND {place_clause} AND jpl.place IN ({_marks(filters.cities)})"
        " AND j.id IN (SELECT value FROM json_each(?)) ORDER BY jpl.place, j.id",
        params + place_params + list(filters.cities) + [json.dumps(list(job_ids))],
    ):
        by_city.setdefault(row["place"], []).append(row["id"])
    return by_city


def text_counts(
    conn: sqlite3.Connection, filters: Filters, now: str, min_salary: int | None = None
) -> dict:
    """How many jobs match the job list's filters, in all, per place and per career track:
    the numbers behind "how many Berlin AI engineer jobs mention Claude?" (HIR-400).

    The same jobs list_jobs returns for these filters, so `total` equals its total. A job
    posted for several places counts once in each of them; with a city filter, only the
    chosen places are counted. A job with no career track counts in total only. Never an
    incubating place or track (HIR-395).

    Returns {"total": n, "by_city": {place: n}, "by_family": {family: n}}, each split
    largest first, ties in the dashboard's place order or by name; places and tracks with
    no matching job are left out.
    """
    _register_words(conn)
    where_sql, params = _job_list_clause(filters, now, min_salary=min_salary)
    total = conn.execute(f"SELECT count(*) FROM job j WHERE {where_sql}", params).fetchone()[0]
    place_clause, place_params = _public_place("jpl.place")
    if filters.cities:
        place_clause += f" AND jpl.place IN ({_marks(filters.cities)})"
        place_params = place_params + list(filters.cities)
    places = conn.execute(
        f"SELECT jpl.place, count(DISTINCT j.id) n FROM job j JOIN job_place jpl ON jpl.job_id = j.id"
        f" WHERE {where_sql} AND {place_clause} GROUP BY jpl.place",
        params + place_params,
    ).fetchall()
    families = conn.execute(
        f"SELECT j.family, count(*) n FROM job j WHERE {where_sql} AND j.family IS NOT NULL GROUP BY j.family",
        params,
    ).fetchall()
    by_city = sorted(
        places, key=lambda r: (-r["n"], _PLACE_ORDER.get(r["place"], len(_PLACE_ORDER)), r["place"])
    )
    by_family = sorted(families, key=lambda r: (-r["n"], r["family"]))
    return {
        "total": total,
        "by_city": {r["place"]: r["n"] for r in by_city},
        "by_family": {r["family"]: r["n"] for r in by_family},
    }


# The city page's filter menus (HIR-671): each option of each menu, and what the visitor
# sees when they press "show all". Keys are the dashboard's own filter values.
OPTION_DIMENSIONS = {
    "seniorities": [(level,) for level in SENIORITIES] + [(SENIORITY_UNSTATED,)],
    "german": ["any", "not_required"],
    "degree": list(DEGREE_FILTERS),
    "production": list(PRODUCTION_FILTERS),
    "window": list(WINDOWS),
}
# "Show all": every filter the menus set back to its default; city, job family, the
# selected skills, the company/title search and "Required only" are left as they are. The
# window goes back to "open" (HIR-1316, revisiting HIR-788), matching the Skill demand chart.
_SHOW_ALL = dict(
    seniorities=(), german="any", degree="any", production="any", window="open", text=""
)
# The single-pass CTE still scans window="all" so the 30d/90d/all window menu counts are
# computed in the same pass as "open" (HIR-950).
_BASE_CLEARED = {**_SHOW_ALL, "window": "all"}


def option_counts(conn: sqlite3.Connection, filters: Filters, now: str) -> dict:
    """How many jobs the job list holds now, with its menus cleared, and under each option of
    each menu (HIR-671: "98 of 143 jobs", and the number beside every choice).

    An option's number is the list's count with that one menu set to that option and every
    other filter as it is, so it says what picking it alone would leave. For seniority each
    level is counted on its own ("junior", ..., "unstated" for jobs that name no level).
    The same jobs as list_jobs for the same filters, so `total` equals its total.

    One pass over the jobs, not one per option (HIR-950): the jobs the filters keep with
    every menu cleared are each marked with which settings they fit, and an option's number
    is how many fit it and the other menus' settings. `all` also clears the posting-text
    search, so it takes a pass of its own when there is one.

    Returns {"total": n, "all": n, "options": {menu: {option: n}}}.
    """

    _register_words(conn)
    marks: dict[tuple, str] = {}  # (menu, setting) -> its column in `marked`
    columns, column_params = [], []

    def mark(menu: str, value) -> list[str]:
        """The column saying whether a job fits this setting; none if every job does."""
        rule, params = _menu_clause(menu, value, now)
        if not rule:
            return []
        if (menu, value) not in marks:
            marks[menu, value] = f"fits{len(marks)}"
            columns.append(f"{rule} AS {marks[menu, value]}")
            column_params.extend(params)
        return [marks[menu, value]]

    chosen = {menu: mark(menu, getattr(filters, menu)) for menu in OPTION_DIMENSIONS}
    open_default = mark("window", _SHOW_ALL["window"])
    tallies = [[c for fits in chosen.values() for c in fits], open_default]  # `total`, then `all`
    for menu, values in OPTION_DIMENSIONS.items():
        others = [c for other, fits in chosen.items() if other != menu for c in fits]
        tallies += [others + mark(menu, value) for value in values]

    cleared = replace(filters, **{**_BASE_CLEARED, "text": filters.text})
    where_sql, params = _job_list_clause(cleared, now)
    counts = ", ".join(f"count(*) FILTER (WHERE {' AND '.join(fits) or '1=1'})" for fits in tallies)
    # MATERIALIZED: each mark is worked out once per job, not again in every tally.
    total, everything, *numbers = conn.execute(
        f"WITH marked AS MATERIALIZED (SELECT {', '.join(columns)} FROM job j WHERE {where_sql})"
        f" SELECT {counts} FROM marked",
        column_params + params,
    ).fetchone()
    if fts_query(filters.text):
        where_sql, params = _job_list_clause(replace(filters, **_SHOW_ALL), now)
        everything = conn.execute(
            f"SELECT count(*) FROM job j WHERE {where_sql}", params
        ).fetchone()[0]

    number = iter(numbers)
    options = {
        menu: {(value[0] if isinstance(value, tuple) else value): next(number) for value in values}
        for menu, values in OPTION_DIMENSIONS.items()
    }
    return {"total": total, "all": everything, "options": options}


def place_counts(conn: sqlite3.Connection, filters: Filters, now: str) -> dict:
    """The city picker's numbers (HIR-833): how many jobs the job list would hold in each
    place if the visitor picked it now, every other filter as it is.

    `by_place` is list_jobs's total with the city filter set to that one place, for every
    public place with a matching job. `total` is list_jobs's total for the cities in the
    filter as given, each job once: the picker's "All of Germany" asks with every German
    place, and a job posted for two of them is one job there, not two.

    Returns {"by_place": {place: n}, "total": n}.
    """
    _register_words(conn)
    where_sql, params = _job_list_clause(replace(filters, cities=()), now)
    place_clause, place_params = _public_place("jpl.place")
    # Jobs first, as in city_totals (HIR-712): a job's row holds the posting text.
    by_place = {
        row["place"]: row["n"]
        for row in conn.execute(
            f"SELECT jpl.place, count(*) n FROM job j CROSS JOIN job_place jpl ON jpl.job_id = j.id"
            f" WHERE {where_sql} AND {place_clause} GROUP BY jpl.place",
            params + place_params,
        )
    }
    where_sql, params = _job_list_clause(filters, now)
    total = conn.execute(f"SELECT count(*) FROM job j WHERE {where_sql}", params).fetchone()[0]
    return {"by_place": by_place, "total": total}


def list_jobs(
    conn: sqlite3.Connection,
    filters: Filters,
    now: str,
    sort: str = "newest",
    limit: int = 20,
    offset: int = 0,
    include_incubating: bool = False,
    min_salary: int | None = None,
    since: str | None = None,
) -> dict:
    """Find the jobs that match a set of filters, one page at a time.

    This is the dashboard's job list and the search_jobs tool's search: both call it,
    so they always agree. Every filter must match (they combine with AND).

    Example: open Berlin jobs that require RAG, newest first, the first 20:
    list_jobs(conn, filters, now) with filters built from skill "rag" and city "Berlin".

    Args:
        conn: an open database connection.
        filters: which window of jobs, which skills, city, seniority and so on, and
            any words to find in the company, title or posting text.
        now: the current time, as an ISO string. A job is open or closed relative to it.
        sort: "newest" (default), "oldest", "reposts" (most re-advertised first),
            "company" or "salary" (highest stated salary maximum first, jobs that state
            no pay last). An unknown value falls back to "newest".
        limit: how many jobs to return.
        offset: how many matching jobs to skip, to reach the next page.
        include_incubating: also return jobs from incubating places and tracks. Off for
            everything public; only tools behind the site turn it on (HIR-395).
        min_salary: only jobs whose stated salary max is at least this (`_job_list_clause`).
        since: only jobs first seen on or after this ISO day (match_profile).

    Returns:
        A dict with:
            total: how many jobs match in all, not just on this page.
            jobs: this page's jobs, in the chosen order. Each has its id, company,
                title, places, family, seniority, first_seen, last_seen, status
                (open or closed), sources (where it was posted, with links),
                apply_url (the link its Apply button goes to: `apply_url`, HIR-843),
                required_skills and nice_skills (skill ids), skill_counts, and its
                german, degree and production requirements, read (False while
                the model has not read the posting yet: then those are unknown), and
                salary ({min, max, currency, period}, or None when the posting
                states no pay), and work_mode (on_site, hybrid, remote, or None when the
                posting does not say or the facts reading has not run; HIR-604), and
                summary (the two-sentence summary the opened job leads with, or None until
                the facts reading ran; HIR-694, for the list row's one line of summary).
            limit, offset: as passed in.
        When nothing matches, total is 0 and jobs is an empty list.
    """
    if filters.query.strip():
        _register_words(conn)
    where_sql, params = _job_list_clause(filters, now, include_incubating, min_salary)
    if since is not None:
        where_sql += " AND j.first_seen >= ?"
        params.append(since)
    total = conn.execute(f"SELECT count(*) FROM job j WHERE {where_sql}", params).fetchone()[0]
    if sort == "salary":
        sal_expr, sal_params = _salary_max_sql(filters)
        order = f"{sal_expr} IS NULL, {sal_expr} DESC, j.first_seen DESC, j.id DESC"
        order_params = sal_params + sal_params
    else:
        order = SORTS.get(sort, SORTS["newest"])
        order_params = []
    rows = conn.execute(
        f"{_LIST_SELECT} WHERE {where_sql} ORDER BY {order} LIMIT ? OFFSET ?",
        params + order_params + [limit, offset],
    ).fetchall()
    return {
        "total": total,
        "jobs": _list_rows(conn, rows, now, include_incubating, filters.cities),
        "limit": limit,
        "offset": offset,
    }


# The columns of one job in the list's short form: list_jobs and jobs_by_ids both read it.
_LIST_SELECT = (
    "SELECT j.id, j.company, j.title, j.city, j.family, j.seniority, j.seniority_basis, j.first_seen, j.last_seen,"
    " j.repost_count, j.extracted_version, j.duplicate_of, length(j.description_text) AS text_len, j.german, j.degree, j.degree_requirement, j.degree_or_equivalent, j.production,"
    " f.salary_min, f.salary_max, f.salary_currency, f.salary_period, f.work_mode, f.summary,"
    " (SELECT c.dead_at FROM posting_check c WHERE c.job_id = j.id) AS dead_at"
    " FROM job j LEFT JOIN job_facts f ON f.job_id = j.id"
)


def jobs_by_ids(
    conn: sqlite3.Connection,
    job_ids: list[int],
    now: str,
    active_cities: tuple[str, ...] = (),
) -> list[dict]:
    """These jobs in the job list's short form (list_jobs's `jobs`), smallest id first.

    For the Saved and Archived views (HIR-869) and hydrating match_profile's top results
    (HIR-1297): one request for every kept job instead of one full job each. No filter and
    no window applies, so a closed or old kept job still comes back; only a job the public
    may not see, or one that no longer exists, is left out. The browser sorts the set itself."""
    if not job_ids:
        return []
    public_rule, public_params = public_clause()
    rows = conn.execute(
        f"{_LIST_SELECT} WHERE {public_rule} AND j.id IN (SELECT value FROM json_each(?)) ORDER BY j.id",
        public_params + [json.dumps(list(job_ids))],
    ).fetchall()
    return _list_rows(conn, rows, now, False, active_cities)


def match_candidates(
    conn: sqlite3.Connection,
    filters: Filters,
    now: str,
    include_incubating: bool = False,
) -> list[dict]:
    """Every job matching `filters` with only the fields `fit.ranked_fits` reads (HIR-1297).

    Returns jobs in the same newest-first order as `list_jobs(..., sort='newest')` without
    paginating with OFFSET or hydrating sources, apply_url, places, salary, summary or
    nice-to-have skills for jobs outside the top limit."""
    where_sql, params = _job_list_clause(filters, now, include_incubating)
    rows = conn.execute(
        "SELECT j.id, j.title, j.seniority, j.first_seen, j.extracted_version,"
        " j.german, j.degree, j.degree_requirement, j.degree_or_equivalent, j.production"
        f" FROM job j WHERE {where_sql} ORDER BY {SORTS['newest']}",
        params,
    ).fetchall()
    if not rows:
        return []
    read_ids = [row["id"] for row in rows if row["extracted_version"] is not None]
    required: dict[int, list[str]] = {job_id: [] for job_id in read_ids}
    groups: dict[int, dict[int, list[str]]] = {job_id: {} for job_id in read_ids}
    if read_ids:
        for mention in conn.execute(
            "WITH ids AS (SELECT value AS id FROM json_each(?))"
            " SELECT m.job_id, m.skill_id, m.alternative_group"
            " FROM ids CROSS JOIN skill_mention m ON m.job_id = ids.id"
            " WHERE m.requirement = 'required'"
            " ORDER BY m.job_id, m.skill_id",
            (json.dumps(read_ids),),
        ):
            job_id = mention["job_id"]
            required[job_id].append(mention["skill_id"])
            if mention["alternative_group"] is not None:
                groups[job_id].setdefault(mention["alternative_group"], []).append(
                    mention["skill_id"]
                )
    jobs = []
    for row in rows:
        job_id = row["id"]
        is_read = row["extracted_version"] is not None
        jobs.append(
            {
                "id": job_id,
                "title": row["title"],
                "seniority": row["seniority"],
                "first_seen": row["first_seen"],
                "read": is_read,
                "german": row["german"],
                "degree": row["degree"],
                "degree_requirement": row["degree_requirement"],
                "degree_or_equivalent": bool(row["degree_or_equivalent"]),
                "production": row["production"],
                "required_skills": required[job_id] if is_read else [],
                "required_groups": (
                    [g for _, g in sorted(groups[job_id].items()) if len(g) > 1] if is_read else []
                ),
            }
        )
    return jobs


def _list_rows(
    conn: sqlite3.Connection,
    rows: list,
    now: str,
    include_incubating: bool = False,
    active_cities: tuple[str, ...] = (),
) -> list[dict]:
    """The selected job rows (_LIST_SELECT) as list_jobs returns them, with their sources,
    skills, places and per-city/zone pay bands."""
    job_ids = [row["id"] for row in rows]
    sources_by_job: dict[int, list] = {job_id: [] for job_id in job_ids}
    apply_sources_by_job: dict[int, list] = {job_id: [] for job_id in job_ids}
    if job_ids:
        for source_row in conn.execute(
            f"SELECT job_id, source, url, first_seen, last_seen, found_via, folded, link_mismatch"
            f" FROM job_source"
            f" WHERE job_id IN ({','.join('?' * len(job_ids))}) ORDER BY first_seen",
            job_ids,
        ):
            source = {
                "source": source_row["source"],
                "url": source_row["url"],
                "first_seen": source_row["first_seen"],
                "last_seen": source_row["last_seen"],
                "found_via": source_row["found_via"],
            }
            sources_by_job[source_row["job_id"]].append(source)
            apply_sources_by_job[source_row["job_id"]].append(
                {
                    **source,
                    "folded": source_row["folded"],
                    "link_mismatch": source_row["link_mismatch"],
                }
            )
    skill_counts: dict[int, dict] = {
        job_id: {"required": 0, "nice_to_have": 0} for job_id in job_ids
    }
    required: dict[int, list] = {job_id: [] for job_id in job_ids}
    nice: dict[int, list] = {job_id: [] for job_id in job_ids}
    groups: dict[int, dict] = {job_id: {} for job_id in job_ids}
    nice_groups: dict[int, dict] = {job_id: {} for job_id in job_ids}
    if job_ids:
        for mention in conn.execute(
            f"SELECT job_id, skill_id, requirement, alternative_group FROM skill_mention"
            f" WHERE job_id IN ({','.join('?' * len(job_ids))}) ORDER BY skill_id",
            job_ids,
        ):
            skill_counts[mention["job_id"]][mention["requirement"]] += 1
            (required if mention["requirement"] == "required" else nice)[mention["job_id"]].append(
                mention["skill_id"]
            )
            if mention["alternative_group"] is not None:
                by_group = groups if mention["requirement"] == "required" else nice_groups
                by_group[mention["job_id"]].setdefault(mention["alternative_group"], []).append(
                    mention["skill_id"]
                )
    places = _places(conn, job_ids, include_incubating)
    pay_bands = _pay_bands(conn, job_ids, include_incubating, only_places=active_cities)
    cutoffs = _open_cutoffs(now) if rows else None
    jobs = []
    for row in rows:
        job = dict(row)
        bands = pay_bands[row["id"]]
        if len(active_cities) == 1 and len(bands) == 1:
            b = bands[0]
            job["salary"] = {
                "min": b["min"],
                "max": b["max"],
                "currency": b["currency"],
                "period": b["period"],
            }
        else:
            job["salary"] = _salary(row)
        if bands:
            job["pay_bands"] = bands
        for column in ("salary_min", "salary_max", "salary_currency", "salary_period"):
            del job[column]
        job["places"] = places[row["id"]]
        job["city"] = _shown_city(job["city"], job["places"], include_incubating)
        # A job ingest stored that the model has not read yet: its skills and requirements
        # are unknown, not absent (HIR-484). A re-read at a newer version keeps the old reading.
        job["read"] = job["extracted_version"] is not None
        job["legacy"] = job.pop("extracted_version") == LEGACY_VERSION
        job["too_short"] = not job["legacy"] and job.pop("text_len") < MIN_TEXT_CHARS
        job["degree_or_equivalent"] = bool(job["degree_or_equivalent"])
        job["sources"] = sources_by_job[row["id"]]
        job.pop("duplicate_of", None)
        job["status"] = _status(row, now, job["sources"], job.pop("dead_at"), cutoffs)
        job["apply_url"] = apply_url(apply_sources_by_job[row["id"]])
        job["skill_counts"] = skill_counts[row["id"]]
        # Ids only, both lists. The browser-side profile match scores a job on the required
        # ones and breaks ties on the nice-to-have ones (HIR-51); the profile itself never
        # reaches this process, so the ranking cannot happen here.
        job["required_skills"] = required[row["id"]]
        job["nice_skills"] = nice[row["id"]]
        # Required skills that are alternatives to each other ("Python, Go or Java"): the
        # match counts each list as one requirement, met by any member (HIR-251). Lists of
        # two or more ids, in group-number order; every id is also in required_skills.
        job["required_groups"] = [
            group for _, group in sorted(groups[row["id"]].items()) if len(group) > 1
        ]
        # The same for nice-to-have skills ("nice to have: AWS or GCP"), so the assistant
        # tools can write such a group as one item (HIR-487). The match does not read it:
        # nice-to-have skills only break ties, one id at a time.
        job["nice_groups"] = [
            group for _, group in sorted(nice_groups[row["id"]].items()) if len(group) > 1
        ]
        jobs.append(job)
    return jobs


def city_split(conn: sqlite3.Connection, filters: Filters, now: str) -> dict:
    """How the job list's jobs split over the cities in its filter (HIR-663).

    A job posted for two of the chosen cities is one row in the list but counts in each
    city, so the per-city numbers add up to more than the list's total. This says by how
    much, so the list can tell the reader "25 open jobs (2 listed in both cities)". The
    same jobs as list_jobs for these filters; never an incubating place.

    Returns {"by_city": {place: n}, "in_several": n}: jobs per chosen city, and how many
    jobs are in more than one of them. Empty and 0 without a city filter.
    """
    if not filters.cities:
        return {"by_city": {}, "in_several": 0}
    _register_words(conn)
    where_sql, params = _job_list_clause(filters, now)
    place_clause, place_params = _public_place("jpl.place")
    rows = conn.execute(
        f"SELECT DISTINCT j.id, jpl.place FROM job j JOIN job_place jpl ON jpl.job_id = j.id"
        f" WHERE {where_sql} AND {place_clause} AND jpl.place IN ({_marks(filters.cities)})",
        params + place_params + list(filters.cities),
    ).fetchall()
    by_city: dict[str, int] = {}
    per_job: dict[int, int] = {}
    for row in rows:
        by_city[row["place"]] = by_city.get(row["place"], 0) + 1
        per_job[row["id"]] = per_job.get(row["id"], 0) + 1
    return {"by_city": by_city, "in_several": sum(1 for n in per_job.values() if n > 1)}


def job_detail(
    conn: sqlite3.Connection, job_id: int, now: str, include_incubating: bool = False
) -> dict | None:
    """One job in full, or None when there is no such job. A job the public may not see
    yet (`public_clause`) is "no such job" too, unless include_incubating (HIR-395)."""
    if not include_incubating and not is_public(conn, job_id):
        return None
    row = conn.execute(
        "SELECT id, company, title, city, location_raw, family, seniority, seniority_basis, seniority_signal,"
        " german, german_basis, german_signal, degree, degree_requirement, degree_or_equivalent, degree_signal,"
        " production, production_basis, production_signal,"
        " first_seen, last_seen, repost_count, extracted_version, duplicate_of, description_text, length(description_text) AS text_len,"
        " (SELECT c.dead_at FROM posting_check c WHERE c.job_id = job.id) AS dead_at"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()
    if not row:
        return None
    job = dict(row)
    # A posting stored as markup before ingest cleaned it is shown as text all the same
    # (HIR-420). Never the other way round: nothing here hands a reader the posting's HTML.
    job["description_text"] = clean_posting_text(job["description_text"] or "")
    job["places"] = _places(conn, [job_id], include_incubating)[job_id]
    job["city"] = _shown_city(job["city"], job["places"], include_incubating)
    source_rows = [
        dict(source)
        for source in conn.execute(
            "SELECT source, source_job_id, url, found_via, first_seen, last_seen, posted_at, folded,"
            " link_mismatch FROM job_source WHERE job_id = ? ORDER BY first_seen",
            (job_id,),
        )
    ]
    job["apply_url"] = apply_url(source_rows)
    for source in source_rows:
        del source["folded"]
        del source["link_mismatch"]
    job["sources"] = source_rows
    job.pop("duplicate_of", None)
    job["status"] = _status(row, now, job["sources"], job.pop("dead_at"))
    job["read"] = job["extracted_version"] is not None  # as in list_jobs (HIR-484)
    job["legacy"] = job["extracted_version"] == LEGACY_VERSION
    job["too_short"] = not job["legacy"] and (job.pop("text_len") or 0) < MIN_TEXT_CHARS
    job["degree_or_equivalent"] = bool(job["degree_or_equivalent"])
    job["skills"] = [
        dict(mention)
        for mention in conn.execute(
            "SELECT skill_id, requirement, raw_text, alternative_group FROM skill_mention WHERE job_id = ?"
            " ORDER BY requirement = 'required' DESC, skill_id",
            (job_id,),
        )
    ]
    job["proposed"] = [
        dict(proposal)
        for proposal in conn.execute(
            "SELECT id, label, raw_text, status FROM proposed_skill WHERE job_id = ? ORDER BY id",
            (job_id,),
        )
    ]
    job["has_screenshot"] = (
        conn.execute("SELECT 1 FROM screenshot WHERE job_id = ?", (job_id,)).fetchone() is not None
    )
    from app import geo, job_facts  # here, not on top: job_facts imports this module

    # The opened job's summary and plain facts (HIR-545); None until the facts reading ran.
    job["facts"] = job_facts.facts_for(conn, job_id)
    job["salary"] = _salary(job["facts"]) if job["facts"] else None
    bands = _pay_bands(conn, [job_id], include_incubating)[job_id]
    if bands:
        job["pay_bands"] = bands
    # Which set of fact boxes the page shows: salary for US places, language elsewhere.
    job["region"] = geo.REGION_OF.get(job["city"]) if job["city"] else None
    return job
