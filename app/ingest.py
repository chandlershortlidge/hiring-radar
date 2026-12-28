"""Put postings into the database: still-listed, repost, new-source sighting, or new job.

Does: for each posting decide, in order —
  1. same (source, source_job_id) already stored → still listed: bump last_seen, nothing else;
  2. same company + near-identical text as an existing job → merge: add a job_source row;
     it's a repost (repost_count+1) only when that source had a *different* id for this job
     and none of those ids is in the current fetch — the earlier listing went away. Only
     board feeds (REPOST_SOURCES) can say that; a second id listed at the same time is a
     concurrent duplicate and just merges — unless its title differs, which on an
     employer's own board makes it a different role and a new job (HIR-718);
  3. otherwise insert a new job.
Every place a sighting names is recorded against its job in `job_place`, on all three
paths, so a posting for Berlin and Munich — or a Munich copy merged into a Berlin job —
counts under both (HIR-289); `job.city` stays the first place. A place a repair took off a
job on purpose (`job_place_removed`, HIR-589) is never added back by a later sighting.
Also applies the title/city filters so feeds' unrelated postings never become rows:
a title needs both an AI/ML domain term and a technical role term, or to match the title
pattern of a career track added in app/scope.py (HIR-395), and must not name a
sales role (sales_title, HIR-246); a feed posting whose text says the role carries a sales
quota is dropped too (sales_text, HIR-319). A track limited to some places takes only a posting
that names one of them (outside_track_places, HIR-397). Live and incubating places and tracks are stored
alike: what the public may see is decided when it is read (app/queries.py). A posting with no
company is dropped here too (HIR-207): dedup matches on company first, so a blank-company
row can never be recognised as a duplicate and every repost of it from another source
becomes a second row. A feed posting that was already dropped for reading blank twice is
passed over as well (HIR-176): dropping deletes the job, so without the memory in
`dropped_posting` the feed's next listing of it would be stored, read twice and dropped
again every day. A posting whose company name reads as a recruitment agency or a job
portal is dropped as well, but only when it came from a country-wide source (HIR-220):
board sources are screened before the board is ever added, and a posting a person added by
hand was chosen deliberately. A posting that links to a site known to publish fake
postings is dropped whatever its source (HIR-441). A new job is labelled with its job family (family_of, from the title
alone) as it is inserted. Every sighting written gets `link_mismatch` set when its link's
address names a job that shares no word with the stored title (HIR-527): stored, marked
for review, never dropped. The company stored is the employer's name, not a reposting
board's or recruiter's, and tidied (app/employer.py, HIR-539). The title stored is the job
title without the board's junk around it (places, salaries, "View role", requisition ids;
app/titles.py, HIR-540); the screen and the places read the title as the feed sent it.

Does NOT: call the model (see app/pipeline.py), fetch anything, or delete rows. It does
not know where a posting came from either: the settings a hand-added posting is stored
with live in app/add.py, which is the one entry point for those (HIR-210).

`in_scope_title` and `agency_name_word` are the two pure screens that decide what may be
stored, and both live here so there is one copy of each: app/discover.py imports
`agency_name_word` for its board screen rather than keeping its own word list (HIR-220).
The whole set of checks and their order has one copy too: `stops` (and `screen`, its first
answer), which `ingest_one`, the link checker (app/check.py) and the board search
(app/discover.py) all ask, with `was_dropped` for the one check that reads the database
(HIR-427).

Invariants: one DB transaction per posting, and a screenshot passed in shares it — the
image and the job it belongs to are both stored or neither is, because the "have I added
this screenshot already?" check reads the image, so a job left without its image would be
added again from the same file (HIR-210); `job.first_seen` never moves later (a
backdated sighting may move it earlier); `job.last_seen` never moves earlier; a posting that fails the filters is counted, not stored (the agency screen runs last, so
the title, city and company counts mean what they always did); no row in `job` is ever written with a blank company; every timestamp written is of the form 2026-11-07T15:42:00Z (check_timestamp).
"""

import json
import re
import sqlite3
import urllib.parse
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from app import dedup, employer, scope, titles
from app.db import live_job_clause
from app.geo import active_place, place_of, places_of
from app.html_text import clean_posting_text
from app.sources import Posting, registry

# A title is in scope only when it names an AI/ML domain AND a technical role. Either half
# alone is noise: feeds carry "Industrial AI" in sales titles and "Agent" in call-centre and
# retail ones, and plain "Software Engineer" is not what this project measures. Still broad
# within that rule; the taxonomy decides what the skills are later. German domain words
# (KI, Künstliche Intelligenz) are in because the Arbeitsagentur feed carries German titles;
# "Artificial Intelligence" because titles spell AI out too; "robot learning" (the exact
# phrase, not "robot" or "learning" alone) because robot learning is ML for robots (HIR-1125);
# "computer vision" (exact phrase, not "vision" alone) and "vlm" (Vision-Language Model)
# because CV/VLM engineering roles are core AI/ML (HIR-1308).
DOMAIN_PATTERN = re.compile(
    r"\b(ai|ki|künstliche intelligenz|artificial intelligence|ml|mlops|llmops|llm|genai|generative ai|nlp|deep learning|"
    r"agentic|agent|prompt|machine learning|robot learning|computer vision|vlm|data scien\w*|applied scientist|research engineer)\b",
    re.I,
)

# `applied scientist` and `research engineer` sit in DOMAIN_PATTERN as well: they carry the
# domain in the role name, so they satisfy both halves on their own, as they did before.
ROLE_PATTERN = re.compile(r"\b(engineer\w*|developer|scientist|researcher|architect|mlops)\b", re.I)


# Board feeds return a company's whole board on every fetch, so an id missing from the
# fetch was taken down. Everything else returns a sample (search sources, capped or
# windowed aggregators) or isn't a feed (manual adds), so absence there proves nothing
# and never makes a repost. DECISIONS 2026-10-19 "Reposts".
REPOST_SOURCES = registry.BOARD_SOURCES


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Every timestamp this project stores has exactly this shape: UTC, to the second, ending in
# Z — 2026-11-07T15:42:00Z. SQLite has no date type, so first_seen and last_seen are plain
# text and everything that reads them compares them as text: the open/closed rule in
# app/queries.py (open_clause) and the min()/max() below that move a job's seen window. A
# value in any other format sorts wrong, and silently — an offset ("+00:00") sorts after
# "Z", milliseconds make a longer string that compares as later, and a bare date is shorter
# than every full timestamp, so it looks older than everything. Callers may pass their own
# `when` (scripts/import_legacy.py, scripts/seed_demo.py), so the check sits here, where
# every stored timestamp goes through. HIR-209.
#
# Not applied to job_source.posted_at: that is kept as the feed gave it, in whatever format
# that is (app/sources/__init__.py), and nothing compares it as text.
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# [0-9], not \d: in Python \d matches any script's digits ("20٢6"), which sort after
# every real timestamp. HIR-512.
_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


def check_timestamp(when: str) -> str:
    """Returns `when` unchanged, or raises ValueError naming what is wrong with it."""
    if not isinstance(when, str) or not _TIMESTAMP.match(when):
        raise ValueError(
            f"timestamp {when!r} is not of the form 2026-11-07T15:42:00Z (UTC, to the second,"
            f" ending in Z). Stored timestamps are compared as text, so another format sorts"
            f" wrong without any error."
        )
    try:
        datetime.strptime(when, TIMESTAMP_FORMAT)
    except ValueError as e:
        raise ValueError(f"timestamp {when!r} is not a real date or time: {e}") from None
    return when


# Titles that say the job is selling, not building (DECISIONS 2026-11-16, HIR-246): the
# charts measure what engineers are asked to know, and a seller's posting names the same
# technologies as things to sell. Plain lowercase substrings, not a regex, because
# app/queries.py builds its SQL from this same tuple to keep already-stored postings out of
# the charts, and SQLite has LIKE but no regex: one list, two readers. `sales` counts only
# directly before a role word, so "ML Engineer, Sales Forecasting" (builds for a sales
# team) stays in; `presales` in any spelling counts anywhere. ASCII only, and no `%`, `_`
# or quote characters: they go into LIKE patterns verbatim.
SALES_TITLE_PHRASES = ("presales", "pre-sales", "pre sales", "sales engineer", "sales architect")


def sales_title(title: str | None) -> bool:
    """True when the title names a sales role. Pure."""
    low = (title or "").lower()
    return any(p in low for p in SALES_TITLE_PHRASES)


# Wordings by which a posting's own text says the role carries a sales quota (DECISIONS
# 2026-12-10, HIR-319): a seller with an engineering-looking title ("AI Solutions
# Engineer") that the title list cannot catch. Kept short on purpose: a wrong match
# silently drops a real engineering job, so pay boilerplate ("OTE", "commission"), "sales
# cycle", "pre-sales" and a bare "quota" are left out. Same rules as SALES_TITLE_PHRASES:
# plain lowercase substrings, read here and by app/queries.py's SQL, ASCII only, no `%`,
# `_` or quote characters.
SALES_TEXT_PHRASES = ("quota-carrying", "quota carrying", "carry a quota", "carry a revenue quota")
# Words for another person after "quota-carrying" / "quota carrying" (HIR-1243): a builder
# posting that talks about working with sales colleagues ("earn credibility with a
# quota-carrying rep", Harvey job 1069) is not itself a seller. Singular prefixes cover
# plurals ("rep" -> "reps", "seller" -> "sellers", "ae" -> "aes", "account executive" ->
# "account executives", "team" -> "teams"). Same rules as SALES_TEXT_PHRASES: plain
# lowercase ASCII substrings, no `%`, `_` or quote characters, read here and by
# app/queries.py's SQL.
SALES_TEXT_OTHER_PERSON = ("rep", "seller", "ae", "account executive", "team")
SALES_TEXT_EXCLUSIONS = tuple(
    f"{prefix} {noun}"
    for prefix in ("quota-carrying", "quota carrying")
    for noun in SALES_TEXT_OTHER_PERSON
)


def sales_text(text: str | None) -> bool:
    """True when the posting's text says the role carries a sales quota. Pure."""
    low = (text or "").lower()
    for phrase in SALES_TEXT_PHRASES:
        cleaned = low
        for excl in SALES_TEXT_EXCLUSIONS:
            if excl.startswith(phrase + " "):
                cleaned = cleaned.replace(excl, " ")
        if phrase in cleaned:
            return True
    return False


def _ai_ml_title(title: str) -> bool:
    """The built-in rule the five original tracks share: an AI/ML domain AND a technical role."""
    return bool(DOMAIN_PATTERN.search(title) and ROLE_PATTERN.search(title))


def added_track(title: str | None) -> str | None:
    """The first track with a title pattern of its own (app/scope.py) that this title
    matches, or None. Read at call time, so a track added to the list is collected from the
    next posting on. Pure."""
    for name, track in scope.TRACKS.items():
        if track.title_pattern and re.search(track.title_pattern, title or "", re.I):
            return name
    return None


def in_scope_title(title: str) -> bool:
    """May a posting with this title be stored? The built-in AI/ML rule, or the pattern of
    a track added since (HIR-395); never a sales title. Whether the track is live or
    incubating makes no difference here: both are collected."""
    return (_ai_ml_title(title) or added_track(title) is not None) and not sales_title(title)


# A conservative screen for "recruitment agency or job aggregator": its postings are not
# written by the hiring company, so they distort skill counts the way the aggregator
# headline rows did (DECISIONS 2026-11-03, HIR-123; HIR-104). Substring match on a
# lowercased name with every separator removed, so "talent-partners" and "talentpartners"
# read alike. Conservative on purpose: a missed agency is one noisy feed that can be
# disabled, while a false positive silently drops a real employer — which is why every
# verdict is counted and reported (`skipped_agency` below, and discover's own report).
#
# Lives here, beside in_scope_title, because both are screens on what may be stored and
# there must be exactly one of each: app/discover.py applies this same list to a board's
# token before the board is added, and imports it from here (HIR-220). The dependency
# cannot run the other way — app/discover.py already imports in_scope_title from this
# module.
AGENCY_WORDS = (
    "recruit",
    "staffing",
    "headhunt",
    "jobboard",
    "jobportal",
    "jobsite",
    "aggregator",
    "personalberatung",
    "personalvermittlung",
    "zeitarbeit",
    "workforce",
    "placement",
    "resourcing",
    "talentpartner",
    "talentsolutions",
    "talentacquisition",
    "talentgroup",
    "manpower",
    "randstad",
    "adecco",
    "hays",
    "michaelpage",
    "roberthalf",
    "kellyservices",
    "experis",
    "robertwalters",
    "pagegroup",
    "huntscanlon",
    "jobrapido",
    "jobleads",
    "learn4good",
    "ziprecruiter",
    "indeed",
    "glassdoor",
    "monsterjobs",
)


def squashed_name(*parts: str | None) -> str:
    """The parts lowercased and stripped to letters and digits, joined. Pure."""
    return "".join(ch for p in parts if p for ch in p.lower() if ch.isalnum())


def agency_name_word(*parts: str | None) -> str | None:
    """The agency/aggregator word these name parts match, or None. Pure."""
    text = squashed_name(*parts)
    return next((w for w in AGENCY_WORDS if w in text), None)


# Sites seen publishing fake postings that send applicants to a data-harvesting form
# (HIR-441: "Northwind Intelligence", an invented employer, listed on kerjainti.web.id with
# an application form on infolokerupdate.web.id; it reached us through JSearch, the one
# source whose links point anywhere on the web). A posting that names one of these in its
# link or anywhere in its text is not stored, from any source, hand-added ones included:
# unlike an agency's posting, there is no reading of it a person could have meant to keep.
# Plain lowercase names, matched as substrings, so a subdomain or a path makes no
# difference; app/queries.py hides already-stored jobs by this same tuple, on their link.
# Add a name only from a posting actually seen, never from a guess at a whole class of
# sites: a false positive silently drops a real employer.
BLOCKED_SITES = ("kerjainti.web.id", "infolokerupdate.web.id")


def blocked_site(url: str | None, text: str | None = None) -> str | None:
    """The blocked site this link or posting text names, or None. Pure."""
    low = f"{url or ''}\n{text or ''}".lower()
    return next((site for site in BLOCKED_SITES if site in low), None)


# Snippet-only aggregators dropped as collected sources (HIR-667, HIR-502; Chandler
# 2026-12-26). Separate from BLOCKED_SITES (fake/scam sites) so historical rows do not
# trip invariants.blocked_site and multi-source direct-employer jobs stay visible.
# Host-only match (including subdomains); body text is never matched.
DROPPED_SNIPPET_SITES = ("jobleads.com", "us.trabajo.org", "talents.vaia.com")


def dropped_snippet_site(url: str | None) -> str | None:
    """The dropped snippet-aggregator site in this URL's host, or None. Pure."""
    if not url:
        return None
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return None
    if not host:
        return None
    return next(
        (site for site in DROPPED_SNIPPET_SITES if host == site or host.endswith("." + site)),
        None,
    )


# Postings that hire someone to sit another person's job interview (HIR-748: job 3716,
# "Skillstand In" on talents.vaia.com, "a 1099 contractor role representing a candidate in
# a final onsite interview"). Not a job, and its link is an ordinary job board, so the
# site list above cannot catch it: the employer's name, or the posting's own wording, does.
# Same rule as the sites: every source, no hand-added escape, and only names and wording
# actually seen, never a guess at a class ("interview coaching" is a real job).
# BLOCKED_EMPLOYERS is matched on the whole name squashed to letters and digits
# (squashed_name), so spacing and case make no difference; app/queries.py hides
# already-stored jobs by it.
BLOCKED_EMPLOYERS = ("skillstandin",)
STAND_IN_WORDING = re.compile(
    r"skill\s*stand[\s-]*in\b"
    r"|represent(?:s|ing)? a candidate in (?:a|an|the|their) [\w\s-]{0,30}?interview",
    re.IGNORECASE,
)


def interview_stand_in(company: str | None, text: str | None = None) -> str | None:
    """What marks this posting as hiring a stand-in for someone's interview, or None. Pure."""
    if squashed_name(company) in BLOCKED_EMPLOYERS:
        return f"the employer {company!r}"
    if m := STAND_IN_WORDING.search(text or ""):
        return f"the wording {m.group(0)!r}"
    return None


# A link that names a different job than the one stored (HIR-527). Job 1577, an AI
# engineer role, was stored with a link to ".../job/plastics-process-engineer-arlington-vt";
# job 2639, a software and AI role, with one to a security-staff job in Bonn. Most job
# links carry the posting's title in their address, so an address whose words share none
# with the stored title points somewhere else. The sighting is still stored, with
# `job_source.link_mismatch` set, for a person to review (migration 032): the text was
# read correctly, only the link is in doubt.
#
# Words that say nothing about which job it is are left out on both sides: the address's
# own furniture (URL_WORDS) and, in the title, level and role words every posting shares
# (GENERIC_TITLE_WORDS: "engineer" alone would match the plastics job above). An AI/ML term
# on both sides counts as a match too, so "machine-learning-engineer" fits "AI Engineer".
# An address with fewer than MIN_LINK_WORDS words is not judged: a board's numeric or
# hashed link ("/acme/jobs/4567", "view?id=...") names no job at all.
URL_WORDS = frozenset(
    (
        "www",
        "http",
        "https",
        "html",
        "htm",
        "php",
        "aspx",
        "jsp",
        "job",
        "jobs",
        "view",
        "viewjob",
        "detail",
        "details",
        "jobdetail",
        "jobdetails",
        "jobsuche",
        "jobboerse",
        "posting",
        "postings",
        "position",
        "positions",
        "career",
        "careers",
        "karriere",
        "stellenangebot",
        "stellenangebote",
        "stelle",
        "stellen",
        "apply",
        "vacancy",
        "vacancies",
        "opening",
        "openings",
        "offer",
        "offers",
        "listing",
        "listings",
        "external",
        "companies",
        "company",
        "search",
        "id",
        "en",
        "de",
        "us",
        "uk",
        "gb",
        "inline",
        "rc",
        "ref",
        "gh",
        "jid",
    )
)
GENERIC_TITLE_WORDS = frozenset(
    (
        "engineer",
        "engineers",
        "engineering",
        "developer",
        "developers",
        "entwickler",
        "entwicklerin",
        "senior",
        "junior",
        "lead",
        "staff",
        "principal",
        "head",
        "mid",
        "level",
        "intern",
        "internship",
        "working",
        "student",
        "werkstudent",
        "remote",
        "hybrid",
        "onsite",
        "full",
        "part",
        "time",
        "fulltime",
        "parttime",
        "the",
        "and",
        "for",
        "with",
        "und",
        "of",
        "in",
        "at",
        "to",
        "or",
        "oder",
        "mit",
        "im",
        "ii",
        "iii",
        "iv",
        "mwd",
        "mfd",
        "fmd",
        "mfx",
        "all",
        "gn",
        "new",
        "team",
    )
)
MIN_LINK_WORDS = 3

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SEPARATORS = re.compile(r"[\W_]+")


def _words(text: str) -> list[str]:
    """Lowercase letter-only words of two or more letters; a token with a digit is an id."""
    return [w for w in _SEPARATORS.split(text.lower()) if len(w) >= 2 and w.isalpha()]


def link_words(url: str | None) -> list[str]:
    """The words in a link's address (its path, not the site's name) that could name a job,
    in order. Pure."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(url or "").path)
    return [w for w in _words(_UUID.sub(" ", path.lower())) if w not in URL_WORDS]


_CATEGORY_PATH_RE = re.compile(
    r"/(?:category|software_development|software_entwicklung|info_technology)(?:/|$)",
    re.I,
)


def link_mismatch(url: str | None, title: str | None) -> bool:
    """True when the link's address names a job and shares no word with this title. Pure."""
    parsed = urllib.parse.urlsplit(url or "")
    host = (parsed.hostname or "").lower()
    if (
        (host == "learn4good.com" or host.endswith(".learn4good.com"))
        and _CATEGORY_PATH_RE.search(parsed.path)
    ) or (
        (host == "hercjobs.org" or host.endswith(".hercjobs.org"))
        and "/category/" in parsed.path.lower()
    ):
        return False
    found = link_words(url)
    if len(set(found)) < MIN_LINK_WORDS:
        return False
    stem = lambda w: w[:-1] if len(w) > 3 and w.endswith("s") else w  # noqa: E731
    wanted = {stem(w) for w in _words(title or "") if w not in GENERIC_TITLE_WORDS}
    if wanted & {stem(w) for w in found}:
        return False
    return not (DOMAIN_PATTERN.search(title or "") and DOMAIN_PATTERN.search(" ".join(found)))


# The sources the agency screen applies to at ingest: the country-wide ones — the
# Bundesagentur für Arbeit, arbeitnow, JSearch, Startup Jobs — which hand us whoever
# published the posting (DECISIONS 2026-11-09, HIR-220). Derived from the registry's kinds,
# so a country-wide source added later is screened by being registered. Deliberately not
# the board sources: a board is screened before it is ever added, so screening its postings
# again would let a board we chose store nothing at all. Nor the manual sources: a person
# who adds a posting by hand has chosen it, the same reason `trust_title` exists.
SCREENED_SOURCES = registry.of_kind("feed", "search")


# Which job family a posting belongs to, from the title alone (HIR-186). Every
# stored job already passed in_scope_title, so the title is enough to bucket the pool at no
# model cost; a model-assigned family can replace this later without the column changing.
# First match wins, in list order: `ml-platform` before `ml-engineer` so "ML Platform
# Engineer" is platform, and a title naming two families takes the earlier entry. The same
# rule, in the same order, backfills existing rows in app/migrations/017_job_family.sql and,
# since the scientist titles were sorted (HIR-452), re-labels every row in
# 027_job_family_scientist.sql; tests/test_ingest.py asserts all three agree. See
# DECISIONS.md "Job family is a title rule (v1)" for the accepted misfiles.
#
# A title with "scientist" in it is sorted by the kind of scientist (HIR-452,
# decisions/2026-11-24-hir-452-scientist-titles.md): a data scientist by the first row, a
# machine-learning scientist by the `ml-engineer` row, and any other scientist ("AI
# Scientist", "Research Scientist", "Applied Scientist") by the `research` row. Before, no
# row named them and they fell through to `ai-engineer`.
#
# Every collected track, live or incubating; the list and each track's state are
# app/scope.py's (HIR-395). A track added there carries a title pattern of its own, and
# takes only titles the built-in AI/ML rule does not pass: the five tracks below keep
# exactly the titles they had, so an added track cannot widen or narrow what they show.
# Except a track marked `outranks_built_in`, whose pattern is tried first (HIR-408:
# Forward Deployed Engineer, decided by the FDE words before any of the rows below, so
# "Forward Deployed Machine Learning Engineer" is FDE). Its stored jobs are re-labelled
# by app/migrations/028_forward_deployed_engineer.sql, which holds that rule in SQL; the two
# HIR-536 rules below have no SQL copy.
FAMILIES = scope.tracks()
STORED_FAMILIES = scope.stored_families()

# Punctuation becomes a space before the whole-word `mle` test, so "(MLE)" and "MLE, Berlin"
# count. The SQL backfill normalises exactly this set of characters.
_FAMILY_PUNCT = "-/(),."

_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("data-scientist", ("data scien", "datenwissenschaft")),
    ("ml-platform", ("mlops", "ml platform", "ml-platform", "ml infra", "platform engineer")),
    (
        "ml-engineer",
        (
            "machine learning engineer",
            "machine-learning engineer",
            "ml engineer",
            "ml-engineer",
            "machine learning scientist",
            "machine-learning scientist",
            "ml scientist",
            "ml-scientist",
        ),
    ),
    ("research", ("research", "scientist")),
)


# HIR-536 (Chandler, 2026-12-01; decisions/2026-12-04-hir-536-customer-facing-and-non-ai-
# titles.md). Two title rules tried after the FDE words and before the rows below. Python
# only: stored jobs are re-labelled by scripts/refamily_jobs.py through the repair
# workflow, not by a migration, so the SQL copy in migrations 017/027/028 is the rule as it
# stood before them (tests/test_ingest.py checks it on the titles neither rule touches).
#
# 1. Customer-facing AI roles are Forward Deployed Engineer: solutions engineer or
#    architect, applied AI engineer or architect, field (AI / applications) engineer,
#    deployed AI engineer, customer AI engineer, and a client- or customer-facing engineer.
#    This replaces HIR-408's boundary that left "AI Solutions Engineer" where it was.
_FDE_ROLE = re.compile(
    r"\bsolutions?\b.{0,30}?\b(?:engineer|architect)"
    r"|\bapplied\s+(?:ai|ml|ai/ml)\b.{0,20}?\b(?:engineer|architect)"
    r"|\bfield\s+(?:ai\s+|applications?\s+)?engineer"
    r"|\bdeployed\s+ai\s+engineer"
    r"|\bcustomer\s+ai\s+engineer"
    r"|(?=.*\b(?:client|customer)[\s-]facing\b).*\bengineer"
    # HIR-649: "forward deployed" with no engineer word ("Forward Deployed Data Scientist").
    r"|\bforward[\s-]deploy(?:ed|ment)\b"
    # HIR-823: an AI deployment engineer puts the product to work at customers. Not when the
    # title says "edge": that role puts models onto devices ("Edge AI Deployment Engineer").
    r"|^(?!.*\bedge\b).*\bai\s+deployment\s+engineer"
    # HIR-1226: an AI customer engineer builds prototypes with customers. Only the role: a
    # team called "AI Customer Engineering" does not count.
    r"|\bai\s+customer\s+engineer\b",
    re.I,
)
# 2. A title whose job is not AI/ML work, with an AI word beside it, leaves the AI families
#    for the hidden non-ai-other family: DevOps/SRE, mobile, frontend, chip and board design,
#    support, networking, cyber security, and AI-trainer gigs. Unless the title also names an
#    AI/ML role outright ("Machine Learning Scientist / Data Engineer" stays ML). Data and
#    analytics engineering moved to their own live track `data-engineer` (HIR-399).
# HIR-961: an AI word directly before "test (automation) engineer", joined by a space,
# hyphen or slash, marks a role that builds AI testing/test-generation rather than ordinary
# QA or manual test automation ("AI-Test Automation Engineer", "GenAI Test Automation
# Engineer", "AI/ML Test Automation Engineer", "LLM Test Automation Engineer", "Agentic AI
# Test Automation Engineer", and the same spellings for "Test Engineer").
_AI_TEST_PREFIX = r"\b(?:ai|genai|ai\s*/\s*ml|ml\s*/\s*ai|llm)[\s/-]+"

_NOT_AI_ROLE = re.compile(
    r"\bdevops\b|\bsre\b|\bsite\s+reliability\b"
    r"|\bandroid\b|\bios\b|\bmobile\s+(?:developer|engineer|app)"
    r"|\bfront[\s-]?end\b"
    r"|\bpcb\b|\bsta\s+engineer|\bstatic\s+timing\b|\bchip\s+design\b|\bphysical\s+design\b"
    r"|\bsupport\s+engineer|\bcustomer\s+success\b"
    r"|\bnetwork\s+operations\b"
    r"|\bcyber[\s-]?security\b|\bsecurity\s+research\s+engineer"
    r"|\bai[\s-]+trainer\b|\bai\s+training\b|\bai\s+code\s+ranking\b|\bget\s+paid\s+to\b"
    # HIR-649 (audit of 2026-12-05): hardware, power and thermal design; chip verification
    # and CAD; mechanical; IT systems; SEO; legal; DevSecOps; cloud QA; AI-trainer gigs
    # named by the expert they want ("Mac Expert"). "IT" only in capitals, so the word "it"
    # never counts.
    r"|\bhardware\s+(?:development|design)\s+engineer"
    r"|\bpower\s+(?:systems?|electronics|supply|supplies|delivery|conversion)\b|\bpsu\b"
    r"|\bthermal\s+management\b"
    r"|\bhigh[\s-]speed\s+(?:communication|interconnect|serdes|signal)|\bsignal\s+integrity\b"
    r"|\bdesign\s+verification\b|\b(?:accelerator|silicon|hardware)\s+validation\b"
    # CAD only as the job itself ("CAD Automation Engineer"), not as what the AI works on
    # ("AI on CAD geometry" is geometric deep learning). Legal only as legal engineering
    # or a law student ("Jura"): "AI Legal Engineer" titles include AI product roles, so
    # the title alone cannot tell them from lawyer roles (HIR-649 follow-up).
    r"|\bcad\s+(?:automation\s+)?(?:engineer|designer|developer|specialist|technician)"
    r"|\bmechanical\s+engineer"
    r"|(?-i:\bIT\b)[\s-]+(?:\w+[\s-]+)?(?:systems?|admin\w*|infrastructure|support)\b"
    r"|\bseo\b"
    r"|\bjura\b|\blegal\s+engineering\b"
    r"|\bdevsecops\b"
    r"|\b(?:cloud|software|platform)\s+quality\s+engineer"
    r"|\bmac(?:os)?\s+expert\b"
    # HIR-688 (audit of 2026-12-07): IT operations (a title that opens with "Operations
    # Engineer"; "AI Operations Engineer", "Machine Learning Operations Engineer" and "AI
    # Delivery & Operations Engineer" are AI work and stay); test and QA roles ("Test Engineer", "(ML QA)",
    # but not "AI Test Engineer", which builds AI test generation); Azure DevOps and Azure
    # platform roles ("Plattform" is German); browser engineering; "Dev Ops" written apart;
    # system-on-chip design ("SoC" in that spelling only, so a security "SOC" never counts);
    # quality-management systems; identity security.
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s+)*operations\s+engineer"
    rf"|^(?!.*{_AI_TEST_PREFIX}test\s+engineer).*\btest\s+engineer|\bqa\b"
    r"|\bazure\s+(?:devops|plat?tform\s+engineer)"
    r"|\bchromium\b|\bweb\s+rendering\b|\bbrowser\s+engineer"
    r"|\bdev\s+ops\b"
    r"|(?-i:\bSoC\b)"
    r"|\bquality\s+(?:systems?|management)\s+engineer"
    r"|\bsecurity\s+engineer\W+identity\b"
    # HIR-701: a title that opens with "Security Engineer" (after seniority words) is a
    # security role ("Security Engineer, GRC Frameworks & AI Governance"), unless the title
    # names an AI-security focus: securing agents, models, LLMs or an AI platform, AI red
    # teaming, AI safety, "AI & Application Security". Those roles secure AI systems and
    # stay in the AI track (HIR-701 follow-up, every one read on its posting text), as do
    # "AI Security Engineer" titles and "Applied AI" security titles (HIR-688).
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s*(?:/\s*)?)*security\s+engineer\b"
    r"(?!.*\b(?:applied\s+ai|agent\w*|agentic|ai\s+platform|ai\s+safety|ai\s+red\s+team"
    r"|red\s+team\w*|model\s+security|llms?|genai|ai\s+security"
    r"|ai\s*(?:&|and)\s*(?:\w+\s+)?security)\b)"
    # HIR-701: embedded Linux and device work; SAP/ABAP development; a full-stack title
    # whose subject is a web stack ("Full Stack Software Engineer – React, Node.js …"), and
    # UI engineering. A full-stack title naming AI first ("Full Stack Engineer - AI") or an
    # AI engineer ("Full Stack AI Engineer") keeps its family.
    r"|\blinux\s+(?:device|kernel|driver)|\bdevice[\s-]drivers?\b|\byocto\b|\bfirmware\b"
    r"|\bembedded\s+(?:linux|software|firmware)\b"
    r"|\babap\b|\bsap\s+(?:sd|mm|fico?|basis)\b"
    r"|\bfull[\s-]?stack\s+(?:software\s+)?(?:engineer|developer)\W+"
    r"(?:react|angular|vue|node|next|typescript|javascript|java|php)\b"
    r"|\bui\s+engineer"
    # HIR-719 (audit of 2026-12-09), each checked on its posting text and against every
    # stored title sharing its words: an AI-trainer gig titled "Software Engineer — Agentic
    # Coding" (the whole title; "Full Stack Software Engineer - AI-Driven Development &
    # Agentic Coding" is a real job and stays); a funded training course titled "Prompt
    # Engineer/AI Consultant"; the product role "Product Engineer - AI Finance" (other
    # "Product Engineer, AI" titles build AI products and stay); "Data and Cloud
    # Engineer" (data pipelines); "Qualitätsingenieur" (QA); and AI infrastructure on
    # on-prem VMware/Citrix/Windows ("für on-prem Infrastruktur", IT operations).
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s+)*software\s+engineer\s*[-–—]+\s*"
    r"agentic\s+coding\W*$"
    r"|\bprompt\s+engineer\s*/\s*ai\s+consultant\b"
    r"|^\W*product\s+engineer\s*[-–—]+\s*ai\s+finance\b"
    r"|\bdata\s+(?:and|&)\s+cloud\s+engineer"
    r"|\bqualit(?:ä|ae|a)ts?ingenieur"
    r"|\bon[\s-]?prem\w*\s+infrastru[ck]tur"
    # HIR-823: a full-stack internship whose AI words only name a programme ("Full-Stack
    # Engineering Intern, AI for Social Impact"). "AI for" a product or field stays.
    r"|\bfull[\s-]?stack\s+(?:software\s+)?(?:engineer(?:ing)?|developer|development)\s+"
    r"intern(?:ship)?\W+ai\s+for\s+(?:social\s+)?(?:impact|good)\b"
    # HIR-938: "Test Automation Engineer AI" automates manual test cases, and "Linux Compute
    # Engineer" runs IT's compute servers. "AI Test Automation Engineer" builds AI agents
    # that write and run tests and stays, like "AI Test Engineer" (HIR-688).
    rf"|^(?!.*{_AI_TEST_PREFIX}test\s+automation\s+engineer).*\btest\s+automation\s+engineer"
    r"|\blinux\s+compute\s+engineer"
    # HIR-999 (audit of 2026-12-17) / HIR-1073: "AI Value Engineer" writes business cases for
    # AI spending (other "Value Engineer" titles are not touched); a title that opens with
    # "Azure Engineer" runs Azure accounts (including "AI Search", job 4389), unless it goes on
    # to name AI/ML/MLOps/LLM work ("Azure Engineer, MLOps", "Azure Engineer – Machine
    # Learning", "Azure Engineer - Generative AI", "Azure Engineer, OpenAI & LLM Applications");
    # "Azure AI Engineer" is AI work and stays; an engineer whose subject is the "AI-Powered
    # Release" builds release tooling (only when nothing follows, so "AI-Powered Release Notes"
    # stays); and an AI systems engineer for trusted or secure execution runs keys, identities
    # and attestation (every other "AI Systems Engineer" stays).
    r"|\bai\s+value\s+engineer"
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)(?:\s*/\s*|\s+))*azure\s+engineer\b"
    r"(?!.*\b(?:mlops|ml|machine[\s-]learning|deep[\s-]learning|generative\s+ai|gen[\s-]?ai"
    r"|llms?|large\s+language\s+models?|openai|agentic|ai\s+agents?|applied\s+ai"
    r"|ai\s+platform|computer\s+vision|nlp)\b)"
    r"|\bengineer\s*,\s*ai[\s-]powered\s+release\b(?!\s+\w)"
    r"|\bai\s+systems\s+engineer\s*[:,|–—-]\s*(?:trusted|secure)\s+execution\b"
    # HIR-1130 (audit of 2026-12-18) / HIR-1174: an application security engineer, unless
    # AI/ML is named before it ("AI Staff Application Security Engineer", "ML Application
    # Security Engineer") or an AI-security focus after it (HIR-701), except "AI Security
    # Testing" (job 3762, testing software with AI tools); memory systems for accelerators
    # (DRAM; agent-memory titles stay); an architect of infrastructure deployment or of the
    # AI network fabric (data-centre power, cooling and cabling); e-commerce where "AI-Native"
    # in brackets only says how the team works; hardware production and factory testing.
    r"|^(?!.*\b(?:ai|ml|machine[\s-]learning|genai|llms?)\b.*\bapplication\s+security)"
    r".*\bapplication\s+security\s+engineer"
    r"(?!.*\b(?:applied\s+ai|agent\w*|llms?|genai|ai\s+platform|ai\s+safety"
    r"|red\s+team\w*|model\s+security|ai\s+security(?!\s+testing\b)"
    r"|ai\s*(?:&|and|/)\s*(?:\w+\s+)?security)\b)"
    r"|\bmemory\s+systems?\s+engineer\b.*\baccelerators?\b"
    r"|\barchitect\b.*\binfrastructure\s+deployment\b|\bai\s+fabric\s+architect"
    r"|\bengineer\s*,\s*e-?commerce\s*\(\s*ai[\s-]native\s*\)"
    r"|\bhardware\s+production\b|\bfactory\s+test\s+infrastructure\b"
    # HIR-1226 (audit of 2026-12-19): buying ads ("Paid Acquisition"); a title that opens
    # with "Learning Architect" (staff training; "Machine Learning Architect" stays); a
    # marketing web developer; a technical onboarding engineer (sets a product up at
    # customers); and a title that opens with "Produktverantwortliche(r)" (product owner).
    r"|\bpaid\s+acquisition\b"
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s+)*learning\s+architect\b"
    r"|\bmarketing\s+web\s+developer"
    r"|\btechnical\s+onboarding\s+engineer"
    r"|^\W*produktverantwortliche"
    # HIR-1317 (Swarm test, 2026-12-27): physical hardware cooling/acoustics roles for AI
    # servers (job 5885: "Hardware Engineer Liquid Cooling & Acoustics for AI Servers") and
    # titles that open with "(Senior/...) Hardware Engineer". AI/ML/robotics hardware titles
    # ("AI Hardware Research Engineer", "Applied AI Engineer, Top Hardware Priorities",
    # "ML Engineer — Adaptive Power and Thermal Systems", "Hardware Engineer / AI Engineer")
    # do not start with plain "Hardware Engineer" or are kept by _AI_ROLE_NAMED.
    r"|^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s+)*hardware\s+engineer\b"
    r"|\b(?:liquid|server|data[\s-]?cent(?:er|re))\s+cooling\b",
    re.I,
)
# HIR-938: two titles where forward-deployed (or applied AI) engineering is the team, not the
# role, so they are tried before the FDE words. A title that opens with "(Technical) Program
# Manager" is not an engineering job; "Data Scientist, Forward Deployed Engineering" is a data
# scientist ("Forward Deployed Data Scientist" and "... Engineer" name the role and stay FDE).
_SENIORITY = r"^\W*(?:(?:senior|junior|lead|staff|principal|sr\.?)\s+)*"
_PROGRAM_MANAGER = re.compile(_SENIORITY + r"(?:technical\s+)?program(?:me)?\s+manager\b", re.I)
_FDE_TEAM_DATA_SCIENTIST = re.compile(
    _SENIORITY + r"data\s+scientist\s*[,|–—-]\s*forward[\s-]deployed\s+engineering\b", re.I
)
# HIR-999: a title that opens with "ML Engineer" and names data science only after a dash,
# comma or colon is an ML engineer; data science is the team ("Principal ML Engineer — Lead
# Global Data Science"). A title that also says "Data Scientist" stays a data scientist.
# Tried just before the rows above, whose first row would take it for the words "data scien".
_ML_ENGINEER_DATA_SCIENCE_TEAM = re.compile(
    _SENIORITY + r"(?:ml|machine[\s-]learning)\s+engineer\s*[:,|–—-]"
    r"(?!.*\bdata\s+scientist).*\bdata\s+science\b",
    re.I,
)
# HIR-649: a role that is not engineering at all, even when its title names an AI role as
# the audience ("Developer Growth Lead — AI Engineer Acquisition" is marketing). Tried
# before the AI-role exception below.
# HIR-688: an AI-engineer title whose team is a mobile app, named after a comma ("Helix AI
# Engineer, Android" builds the consumer Android app), is the app role. An AI engineer
# who builds on-device AI on Android ("Android Full-stack AI Engineer") keeps the AI title.
# HIR-701: a paid expert or survey panel is a gig, not a job, for any track (even with no AI
# word in the title, HIR-399). Tried alongside _PROGRAM_MANAGER before added_track.
_PAID_PANEL = re.compile(r"\b(?:expert|survey|paid)\s+panel\b", re.I)
# HIR-701: a data-lakehouse title without a Data Engineer role word is still data engineering
# even when it says "Data AI Engineer"; tried after `data-engineer` (HIR-399) so real Data
# Engineer titles naming Lakehouse land in `data-engineer` while non-DE lakehouse roles stay
# in `non-ai-other`.
_LAKEHOUSE_NON_AI = re.compile(r"\blakehouse\b", re.I)
_NOT_AI_EVEN_IF_NAMED = re.compile(
    r"\bgrowth\s+lead\b|\bdeveloper\s+growth\b|\bengineer\s*,\s*(?:android|ios)\s*(?:\([^)]*\)\s*)*$"
    # HIR-744: a systems administrator is IT work, even when the title names the AI
    # engineering team it looks after ("AI Engineering Ecosystem & Systems Administrator").
    r"|\bsystems?\s+administrator\b"
    # HIR-719: AI-trainer gigs that name a research role: an expert wanted for a framework
    # ("ML Research Engineer PyTorch Expert") or a title that ends in "- PhD" ("ML Research
    # Scientist - PhD"). PhD internships ("(Internship, Masters or PhD)", "2027 Start
    # (PhD)") end in a bracket and stay.
    r"|\b(?:pytorch|jax|tensorflow)\s+expert\b|\s[-–—]+\s*ph\.?d\.?\s*$"
    # HIR-1226: a freelance AI-trainer gig, even when it names the engineer it wants ("ML
    # Engineer Specialist - Freelance AI Trainer Project").
    r"|\bfreelance\s+ai[\s-]+trainer\b",
    re.I,
)
# HIR-688: MLOps written apart ("ML Ops Engineer") and AI infrastructure reliability roles
# are ML platform work. Tried last, only on a title no other rule placed, so a DevOps or
# SRE title stays where HIR-536 put it and "ML Engineer (Computer Vision & ML Ops)" or
# "Data Scientist/ML Ops Engineer" keep their family. Python only, like the rules above.
# HIR-744: "Machine Learning Infrastructure" written out is the same work as "ML infra",
# which the rows below already file as ML platform.
_ML_PLATFORM_EXTRA = re.compile(
    r"\bml[\s-]ops\b|\binfrastructure\s+reliability\b|\bmachine[\s-]learning\s+(?:infra|platform)",
    re.I,
)
# HIR-399: boundary between ML Platform and Data Engineer — pipelines/platforms for models
# stay in ml-platform; pipelines/platforms for data go to data-engineer.
_ML_PLATFORM_EXPLICIT = re.compile(
    r"\b(?:ml[\s-]?ops|ml[\s-]+platforms?|ml[\s-]+infra(?:structure)?"
    r"|machine[\s-]+learning[\s-]+(?:platforms?|infra(?:structure)?))\b",
    re.I,
)
# HIR-938: "ML & Optimization Engineer" is a machine learning engineer. Tried last too.
_ML_ENGINEER_EXTRA = re.compile(r"\bml\s*(?:&|and)\s*optimi[sz]ation\s+engineer", re.I)
# HIR-649: a misspelt "research" ("AI Reasearch Engineer"). Python only, like the rules
# above: the SQL copy of the rows below is the rule as it stood before HIR-536.
_RESEARCH_MISSPELT = re.compile(r"\breasearch\b", re.I)
_AI_ROLE_NAMED = re.compile(
    r"\b(?:machine[\s-]learning|ml|ai|ai/ml|ml/ai|llm|genai)[\s-]+(?:engineer|scientist|researcher)"
    r"|\bmle\b|\bdata\s+scien|(?<!security )\bresearch\s+(?:engineer|scientist)",
    re.I,
)
NOT_AI_FAMILY = scope.NON_AI_FAMILY


# HIR-744 (audit of 2026-12-10): AI-training gig platforms. They pay people by the hour to
# write and grade AI training data and post those gigs with engineer titles ("Backend
# Engineer For AI Systems", "Principal Python Engineer — ML Infrastructure"), so the title
# cannot catch them; the employer can. Their postings leave the AI families for the
# software engineer track, whatever the title. Names are compared lowercased with every
# separator removed, with an optional company-form ending ("Alignerr Corp",
# "DataAnnotation Tech").
# HIR-938: Begun recruits paid contributors (opinions on AI tools, AI training by the hour);
# no careers board of its own was found.
_GIG_PLATFORMS = ("dataannotation", "alignerr", "outlier", "mercor", "begun", "prolific")
_COMPANY_FORM = ("", "tech", "ai", "corp", "inc", "llc", "com")
# A gig platform that also hires its own staff, and the careers board where it posts them:
# a job with a link on that board is a real job and keeps its title's family. Mercor's
# staff roles are on its Ashby board; its gigs come through job boards and work.mercor.com.
_GIG_PLATFORM_STAFF_BOARD = {"mercor": "jobs.ashbyhq.com/mercor"}
# A gig platform whose staff jobs also reach us through job boards, where no link tells them
# from a gig: only a title with these words is a gig. Prolific (HIR-938) hires its own AI
# Research Engineer; its gigs are titled "... - AI Training".
_GIG_PLATFORM_TITLE = {"prolific": re.compile(r"\bai[\s-]+train(?:ing|er)\b", re.I)}


def _gig_platform(company: str | None) -> str | None:
    """The gig platform this employer name is, or None. Pure."""
    key = re.sub(r"[^a-z0-9]", "", (company or "").lower())
    for name in _GIG_PLATFORMS:
        if key.startswith(name) and key[len(name) :] in _COMPANY_FORM:
            return name
    return None


def gig_platform_posting(
    company: str | None, urls: Iterable[str | None] = (), title: str | None = None
) -> bool:
    """True when this is an AI-training gig: the employer is a gig platform, none of the
    job's links is on that platform's own careers board, and the title says it is a gig
    where the platform needs that (_GIG_PLATFORM_TITLE). Pure."""
    platform = _gig_platform(company)
    if platform is None:
        return False
    wording = _GIG_PLATFORM_TITLE.get(platform)
    if wording and not wording.search(title or ""):
        return False
    board = _GIG_PLATFORM_STAFF_BOARD.get(platform)
    return not (board and any(board in (u or "").lower() for u in urls))


def stored_family(conn: sqlite3.Connection, job_id: int, title: str, company: str | None) -> str:
    """The family today's rule gives a stored job: `family_of` with the job's employer and,
    for a gig platform with a staff board, every link the job was seen at. Reads only."""
    urls: list[str] = []
    if _gig_platform(company) in _GIG_PLATFORM_STAFF_BOARD:
        urls = [
            r[0]
            for r in conn.execute(
                "SELECT url FROM job_source WHERE job_id=? AND url IS NOT NULL", (job_id,)
            )
        ]
    return family_of(title, company, urls)


def family_of(title: str, company: str | None = None, urls: Iterable[str | None] = ()) -> str:
    """The job family (career track) of a posting. The title decides, except that an
    AI-training gig platform's posting is software engineer whatever its title (HIR-744).
    Without a company it is the title rule alone, as the collector's place screen uses it."""
    if gig_platform_posting(company, urls, title):
        return NOT_AI_FAMILY
    if _PROGRAM_MANAGER.search(title or ""):
        return NOT_AI_FAMILY
    if _PAID_PANEL.search(title or ""):
        return NOT_AI_FAMILY
    if _FDE_TEAM_DATA_SCIENTIST.search(title or ""):
        return "data-scientist"
    added = added_track(title)
    if added and (scope.TRACKS[added].outranks_built_in or not _ai_ml_title(title or "")):
        return added
    if _FDE_ROLE.search(title or ""):
        return "forward-deployed-engineer"
    if _NOT_AI_EVEN_IF_NAMED.search(title or ""):
        return NOT_AI_FAMILY
    if _NOT_AI_ROLE.search(title or "") and not _AI_ROLE_NAMED.search(title or ""):
        return NOT_AI_FAMILY
    if (
        added == "data-engineer"
        and not _AI_ROLE_NAMED.search(title or "")
        and not _ML_PLATFORM_EXPLICIT.search(title or "")
    ):
        return "data-engineer"
    if _LAKEHOUSE_NON_AI.search(title or ""):
        return NOT_AI_FAMILY
    if _RESEARCH_MISSPELT.search(title or ""):
        return "research"
    if _ML_ENGINEER_DATA_SCIENCE_TEAM.search(title or ""):
        return "ml-engineer"
    low = (title or "").lower()
    padded = low
    for ch in _FAMILY_PUNCT:
        padded = padded.replace(ch, " ")
    padded = f" {padded} "
    for family, needles in _FAMILY_RULES:
        if any(n in low for n in needles):
            return family
        if family == "ml-engineer" and " mle " in padded:
            return family
    if _ML_PLATFORM_EXTRA.search(title or ""):
        return "ml-platform"
    if _ML_ENGINEER_EXTRA.search(title or ""):
        return "ml-engineer"
    return "ai-engineer"


# What storing one posting did. `ingest_one` returns one of these as `Stored.kind`.
STILL_LISTED = "still_listed"  # this source already had this id: only last_seen moved
MERGED = "merged"  # same job, another source row added
REPOST = "repost"  # a merge where the earlier listing had gone away
NEW = "new"  # a new job row
SKIPPED_TITLE = "skipped_title"
SKIPPED_CITY = "skipped_city"
SKIPPED_COMPANY = "skipped_company"
SKIPPED_AGENCY = "skipped_agency"  # a country-wide source published an agency's posting
SKIPPED_UNREADABLE = (
    "skipped_unreadable"  # a feed re-listed a posting dropped for reading blank twice
)
# a known fake posting: it links to a site known for them (HIR-441), or it hires a stand-in
# for someone's job interview (HIR-748)
SKIPPED_BLOCKED = "skipped_blocked"
SKIPPED_TRACK_PLACE = (
    "skipped_track_place"  # its track is limited to places it does not name (HIR-397)
)
SKIPPED_SALES = "skipped_sales"  # its text says the role carries a sales quota (HIR-319)


@dataclass(frozen=True)
class Screenshot:
    """The image a screenshot posting was read off, stored with the job it creates."""

    data: bytes
    sha256: str
    media_type: str


@dataclass(frozen=True)
class Stored:
    """What storing one posting did, so no caller has to read it out of a string.

    `kind` is one of the twelve constants above. `job_id` is the job the posting ended up
    on, and is None only for the eight skipped kinds, where no job was touched.
    `refreshed` is True when re-ingesting an existing URL sighting replaced shorter stored
    text with a fuller description and queued the job for re-extraction (HIR-1182).
    """

    kind: str
    job_id: int | None = None
    refreshed: bool = False

    @property
    def is_new(self) -> bool:
        return self.kind == NEW

    def line(self) -> str:
        """One word for the CLI, with the id when a job was created."""
        return f"{NEW}:{self.job_id}" if self.is_new else self.kind


@dataclass
class Report:
    seen: int = 0
    still_listed: int = 0
    merged: int = 0
    reposts: int = 0
    new: int = 0
    skipped_title: int = 0
    skipped_city: int = 0
    skipped_company: int = 0
    skipped_agency: int = 0
    skipped_unreadable: int = 0
    skipped_blocked: int = 0
    skipped_track_place: int = 0
    skipped_sales: int = 0
    new_job_ids: list[int] = field(default_factory=list)

    def line(self) -> str:
        return (
            f"seen={self.seen} new={self.new} still_listed={self.still_listed} merged={self.merged} "
            f"reposts={self.reposts} skipped_title={self.skipped_title} skipped_city={self.skipped_city} "
            f"skipped_company={self.skipped_company} skipped_agency={self.skipped_agency} "
            f"skipped_unreadable={self.skipped_unreadable} skipped_blocked={self.skipped_blocked} "
            f"skipped_track_place={self.skipped_track_place} skipped_sales={self.skipped_sales}"
        )


def stops(p: Posting, *, require_city: bool = True, trust_title: bool = False):
    """Every check that stops this posting from being stored, as the SKIPPED_* names, in
    the order the collector applies them. Nothing yielded means it would be kept. Pure.

    This is the one copy of "would we collect this posting?" (HIR-427). `ingest_one` stores
    by it, the link checker (app/check.py) explains a miss by it and the board search
    (app/discover.py) counts a board's roles by it, so a check added here reaches all three
    with no further edit. Add a check at the end: the counts of the ones above it then keep
    meaning what they did.

    The one check that is not here is "was this posting already dropped as unreadable?"
    (`was_dropped`): it needs the database, and it only applies to a feed's fetch.

    require_city and trust_title are `ingest_one`'s, for a posting a person added by hand;
    a feed's posting is screened with the defaults.
    """
    yield from _title_and_city_stops(p, require_city=require_city, trust_title=trust_title)
    # No trust_title-style escape: this is the invariant of DECISIONS 2026-11-06 "A job is
    # never stored without a company". Blank means blank *to dedup* — the same company_key
    # that would have to match it — so punctuation alone ("-", "—") and a bare legal suffix
    # ("GmbH") are refused too: they key to the empty string and so could never match
    # anything either.
    if not dedup.company_key(p.company):
        yield SKIPPED_COMPANY
    # Country-wide sources only; see SCREENED_SOURCES for why boards and hand-added
    # postings are left out. HIR-220.
    if p.source in SCREENED_SOURCES and agency_name_word(p.company):
        yield SKIPPED_AGENCY
    # Every source, and no hand-added escape: see BLOCKED_SITES (HIR-441),
    # DROPPED_SNIPPET_SITES (HIR-667), and BLOCKED_EMPLOYERS (HIR-748).
    if (
        blocked_site(p.url, p.description_text)
        or dropped_snippet_site(p.url)
        or interview_stand_in(p.company, p.description_text)
    ):
        yield SKIPPED_BLOCKED
    # A track limited to some places takes a posting only when it names one of them
    # (HIR-397). Not for a hand-added posting stored without a city, which was chosen.
    if require_city and outside_track_places(p):
        yield SKIPPED_TRACK_PLACE
    # A seller's posting under a title that names no sales role (HIR-319). Skipped for a
    # hand-added posting, as the title check is.
    if not trust_title and sales_text(p.description_text):
        yield SKIPPED_SALES


def _title_and_city_stops(p: Posting, *, require_city: bool, trust_title: bool):
    """The first two of `stops`: the title and the city. They read neither the company nor
    the database, so `ingest_one` asks them before it looks up the stored jobs (HIR-861): most
    of a company board's postings are out of scope and stop here."""
    if not trust_title and not in_scope_title(p.title):
        yield SKIPPED_TITLE
    if require_city and active_place(p.location_raw, p.title, p.description_text, p.url) is None:
        yield SKIPPED_CITY


def outside_track_places(p: Posting) -> bool:
    """True when the posting's title is a track limited to some places (app/scope.py) and
    the posting names none of them. Pure.

    The limit holds only for titles the track's own pattern takes. A title the built-in
    AI/ML rule passes is collected everywhere, as it was before HIR-536, even when the
    HIR-536 non-AI rule files it under the software engineer track: that rule changes
    which track a job is on, not whether it is collected. Nor for a title the
    forward-deployed words take ("Technical Program Manager, Forward Deployed Engineering",
    HIR-938): filed as software engineer, still collected everywhere."""
    added = added_track(p.title)
    if _ai_ml_title(p.title or "") or (added and scope.TRACKS[added].outranks_built_in):
        return False
    allowed = scope.track_places(family_of(p.title))
    return allowed is not None and not set(
        places_of(p.location_raw, p.title, p.description_text, p.url)
    ) & set(allowed)


def screen(p: Posting, *, require_city: bool = True, trust_title: bool = False) -> str | None:
    """The first check that stops this posting (see `stops`), or None when it would be
    kept. Pure. The first is the one the collector counts the posting under."""
    return next(stops(p, require_city=require_city, trust_title=trust_title), None)


def was_dropped(conn: sqlite3.Connection, source: str, source_job_id: str | None) -> bool:
    """Was this feed posting dropped for reading blank twice (HIR-176)? Reads one row and
    writes nothing. Only a feed's fetch is passed over for it (`skip_dropped`), and only
    when the posting is not stored again since: `ingest_one` asks after its still-listed
    check, and a caller outside it should look the posting up first as well."""
    return (
        bool(source_job_id)
        and conn.execute(
            "SELECT 1 FROM dropped_posting WHERE source=? AND source_job_id=?",
            (source, source_job_id),
        ).fetchone()
        is not None
    )


class StoredJobs:
    """What `ingest_one` needs to know about every stored job to find the few that could
    match a posting, kept in memory between the postings of one fetch (HIR-861).

    Before, every posting read every stored job's company and posting text, twice. Now the
    names and titles are read once (no posting text), and each posting reads in full only
    the jobs its employer's name or its title points to.

    This is a filter, never the answer: every job it names is read again from the database
    and checked as before, so a job it remembers wrongly is only a wasted read. What it must
    never do is miss a job. Two things add jobs while a fetch runs: `ingest_one` storing a
    new one, which it tells this (`add`), and another process writing the database, which
    SQLite's `PRAGMA data_version` shows and which makes this read the names again. A writer
    on the same connection that changes a stored job's company, title or duplicate mark
    between two postings would not be seen: nothing does that inside `ingest`, and any other
    caller gets a fresh one per posting."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._version: int | None = None

    def _fresh(self) -> None:
        version = self.conn.execute("PRAGMA data_version").fetchone()[0]
        if version == self._version:
            return
        self.by_name: dict[str, list[int]] = {}
        self.by_company: dict[str, list[int]] = {}
        self.by_word: dict[str, set[int]] = {}
        self.titles: dict[int, str] = {}
        # A copy retired into another job (HIR-591) is noted for matching only, under its own
        # id: `_candidates` sends a match on it to the job it was folded into (HIR-1068). It
        # never names the employer (`same_name`).
        for r in self.conn.execute(
            "SELECT id, company, title, duplicate_of FROM job WHERE company IS NOT NULL"
        ):
            self._note(r[0], r[1], r[2], named=r[3] is None)
        self._version = version

    def add(self, job_id: int, company: str, title: str | None) -> None:
        """A job this connection stored since the names were read. Before the first read,
        nothing: that read will find it."""
        if self._version is not None:
            self._note(job_id, company, title)

    def _note(self, job_id: int, company: str, title: str | None, named: bool = True) -> None:
        if named:
            self.by_name.setdefault(employer.name_key(company), []).append(job_id)
        self.by_company.setdefault(dedup.company_key(company), []).append(job_id)
        self.titles[job_id] = title or ""
        for word in dedup.title_key(title or "").split():
            self.by_word.setdefault(word, set()).add(job_id)

    def same_name(self, name_key: str) -> list[int]:
        """The jobs stored under a spelling with this employer.name_key, maybe a few more."""
        self._fresh()
        return list(self.by_name.get(name_key, ()))

    def could_match(self, company: str | None, title: str) -> list[int]:
        """The jobs dedup can match this posting to (HIR-538): same company, or a title that
        agrees. Every word of the shorter title must be in the longer one, so a title that
        agrees shares a word with this one; only those are compared."""
        self._fresh()
        ids = set(self.by_company.get(dedup.company_key(company), ()))
        for word in dedup.title_key(title or "").split():
            ids |= {
                i
                for i in self.by_word.get(word, ())
                if i not in ids and dedup.titles_agree(title, self.titles[i])
            }
        return sorted(ids)


def _ids(ids: list[int]) -> str:
    return json.dumps(ids)


def _candidates(
    conn: sqlite3.Connection, company: str | None, title: str, jobs: StoredJobs
) -> list[dedup.Candidate]:
    # Same-company rows, plus rows under another company name whose title agrees: the only
    # ones dedup can match across names (HIR-538). The title test is cheap, so the costly
    # text cleaning and comparison run on a handful of rows, not the whole table; and only
    # those rows are read (HIR-861). The test is made again on what is read, so `jobs` only
    # has to name every row that could pass it.
    ids = _ids(jobs.could_match(company, title))
    ck = dedup.company_key(company)
    # A copy retired into another job (HIR-591) is never matched itself, but its text still
    # speaks for the job it was folded into (HIR-1068): Cloover's German posting listed again
    # matches only the German copy, whose kept job is the English text under another title.
    # Marked `retired=True` so `find_match` requires the texts to agree (HIR-1178): a later,
    # unrelated posting that only shares the retired copy's title must not disappear into the
    # kept job. A copy whose kept job was itself retired is left out.
    rows = conn.execute(
        "SELECT coalesce(r.duplicate_of, r.id) AS id, r.company, r.title, r.description_text,"
        " r.duplicate_of IS NOT NULL AS retired, r.freelance"
        " FROM job r LEFT JOIN job k ON k.id = r.duplicate_of WHERE r.company IS NOT NULL"
        " AND (r.duplicate_of IS NULL OR k.duplicate_of IS NULL AND k.id IS NOT NULL)"
        " AND r.id IN (SELECT value FROM json_each(?)) ORDER BY r.id",
        (ids,),
    ).fetchall()
    # Cleaned like the incoming posting, so a job stored as markup before HIR-420 still
    # matches its own posting arriving as text from another source.
    out = [
        dedup.Candidate(
            r["id"],
            r["company"],
            r["title"],
            clean_posting_text(r["description_text"]),
            retired=bool(r["retired"]),
            freelance=bool(r["freelance"]),
        )
        for r in rows
        if dedup.company_key(r["company"]) == ck or dedup.titles_agree(title, r["title"] or "")
    ]
    # A job whose board summary was replaced by the full text (HIR-667) is also known by that
    # summary: the board lists it again under a new id or title, and the rewritten summary
    # shares too little with the full text to be recognized by it.
    out += [
        dedup.Candidate(
            r["id"],
            r["company"],
            r["title"],
            clean_posting_text(r["summary"]),
            freelance=bool(r["freelance"]),
        )
        for r in conn.execute(
            "SELECT j.id, j.company, j.title, j.freelance, f.summary"
            " FROM full_text f JOIN job j ON j.id = f.job_id"
            " WHERE f.undone_at IS NULL AND j.company IS NOT NULL AND j.duplicate_of IS NULL"
            " AND f.job_id IN (SELECT value FROM json_each(?)) ORDER BY j.id",
            (ids,),
        )
        if dedup.company_key(r["company"]) == ck or dedup.titles_agree(title, r["title"] or "")
    ]
    return out


def _shown_company(
    conn: sqlite3.Connection, company: str | None, text: str | None, jobs: StoredJobs
) -> str | None:
    """The name this employer is shown under when stored jobs already carry it under
    another spelling employer.name_key counts as the same ("Databricks, Inc." arriving where
    "Databricks" is stored; "Adobe Systems" where "Adobe" is, HIR-721), picked by
    employer.shown_names over the stored spellings and this one, and their postings
    (HIR-703). Marks ("via <reposter>", "Unnamed client")
    stay as they are. Reads only the jobs `jobs` names under this key (HIR-861), and checks
    each again."""
    if not company or employer.is_via(company) or company == employer.UNNAMED:
        return company
    ck = employer.name_key(company)
    if not ck:
        return company
    spellings = {company: 1}
    texts = [text or ""]
    for r in conn.execute(
        "SELECT company, description_text FROM job WHERE company IS NOT NULL"
        " AND duplicate_of IS NULL AND id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (_ids(jobs.same_name(ck)),),
    ):
        if employer.name_key(r[0]) == ck and not employer.is_via(r[0]):
            spellings[r[0]] = spellings.get(r[0], 0) + 1
            texts.append(r[1] or "")
    return employer.shown_names(spellings, texts)[company]


def ingest_one(
    conn: sqlite3.Connection,
    p: Posting,
    when: str | None = None,
    require_city: bool = True,
    found_via: str | None = None,
    trust_title: bool = False,
    fetched_ids: frozenset[str] | None = None,
    screenshot: Screenshot | None = None,
    skip_dropped: bool = False,
    move_from: int | None = None,
    same_title_only: bool = False,
    jobs: StoredJobs | None = None,
) -> Stored:
    """Store one posting; see `Stored` for what comes back.

    trust_title skips the title filter — for postings a person chose by hand. It does not
    reach the agency screen, which no manual source goes through in the first place.
    fetched_ids is every source_job_id in the fetch this posting came from; without it
    (a single posting added by hand) nothing counts as a repost.
    screenshot is the image the posting was read off; it is written in the same
    transaction as the new job, and only when a new job is created (a posting that merges
    into a job already stored leaves that job's image alone, as it always has).
    skip_dropped passes over a posting whose (source, source_job_id) was dropped for
    reading blank twice (HIR-176). Only a feed's fetch sets it (`ingest`): a posting a
    person adds by hand was chosen, and is stored and read whatever happened to it before.

    move_from is a repair's (HIR-817): this posting's sighting is stored on that job, and
    is to be taken off it and stored as if it were new. The sighting row is moved, not
    copied, so it keeps its first_seen; the job it leaves is never a candidate. A posting
    today's rules would not store stays where it is.

    same_title_only is a repair's (HIR-878): the posting joins a stored job only when the
    two titles are the same (`dedup.title_key`); otherwise it becomes a job of its own. A
    repair splitting a role out of the wrong job must not put it straight into another
    wrong one, which the side-by-side test below cannot prevent when that job is closed or
    known only from a search service.

    jobs is `ingest`'s memory of the stored jobs' names and titles, kept across one fetch
    (HIR-861, `StoredJobs`); without it, this posting reads them itself.

    Raises ValueError if `when` is not of the form 2026-11-07T15:42:00Z — a caller's bug,
    not a posting this function can report on (check_timestamp).
    """
    when = check_timestamp(when or now_iso())
    # Every way a posting gets in passes here, so this is the one place that keeps markup
    # out of the stored text whatever the source promised (HIR-420). Plain text is untouched.
    text = clean_posting_text(p.description_text)
    if text != p.description_text:
        p = replace(p, description_text=text)
    # Title and city first (HIR-861): they don't depend on the company, and a posting they
    # stop is turned away without reading a stored job. They are the screen's first checks,
    # so the answer is the one the full screen below would give.
    stopped_by = next(
        _title_and_city_stops(p, require_city=require_city, trust_title=trust_title), None
    )
    if stopped_by:
        return Stored(stopped_by)
    # The employer, not the board or recruiter that reposted it, tidied (HIR-539). Before
    # the rest of the screen, so dedup and the stored row both see the employer's name.
    jobs = jobs if jobs is not None else StoredJobs(conn)
    company = _shown_company(
        conn, employer.employer_of(p.company, p.description_text, p.url), p.description_text, jobs
    )
    if company != p.company:
        p = replace(p, company=company)
    stopped_by = screen(p, require_city=require_city, trust_title=trust_title)
    if stopped_by:
        return Stored(stopped_by)
    city = place_of(p.location_raw, p.title, p.description_text, p.url)
    # The title as stored, without the board's junk around it (HIR-540). After the screen
    # and the place, which read the title as the feed sent it; `stored_title` never changes
    # where a job is placed, so a later re-read of the stored row agrees with this one.
    freelance = titles.is_freelance_title(p.title)
    title = titles.stored_title(p.location_raw, p.title, p.description_text, p.company, [p.url])

    moving: int | None = None  # the sighting row a repair moves (move_from)
    with conn:
        if p.source_job_id:
            row = conn.execute(
                "SELECT id, job_id FROM job_source WHERE source=? AND source_job_id=?",
                (p.source, p.source_job_id),
            ).fetchone()
            if row and move_from is not None and row["job_id"] == move_from:
                moving = row["id"]
            elif row:
                # `folded` is intentionally left untouched: re-sighting a folded copy's link
                # refreshes its last_seen without letting it reclaim the Apply link (HIR-1111).
                conn.execute(
                    "UPDATE job_source SET last_seen=?, board=coalesce(?, board) WHERE id=?",
                    (when, p.board, row["id"]),
                )
                conn.execute(
                    "UPDATE job SET last_seen=max(last_seen, ?) WHERE id=?", (when, row["job_id"])
                )
                _add_places(conn, row["job_id"], p)
                return Stored(STILL_LISTED, row["job_id"])
            # After the still-listed check, so a posting a person stored again by hand is
            # followed like any other; before dedup, so nothing about it is written.
            if skip_dropped and was_dropped(conn, p.source, p.source_job_id):
                return Stored(SKIPPED_UNREADABLE)
        elif p.url:
            # Re-adding a link stored earlier (e.g. a Bolt page whose menu text was stored
            # before page-data reading, HIR-1182): match the existing sighting by (source, url)
            # when company and title agree, replace shorter text with the fuller description
            # (queueing re-extraction), and add no second job_source row.
            row = _sighting_by_url(conn, p.source, p.url, p.company, title, move_from)
            if row:
                conn.execute(
                    "UPDATE job_source SET last_seen=?, board=coalesce(?, board) WHERE id=?",
                    (when, p.board, row["id"]),
                )
                conn.execute(
                    "UPDATE job SET last_seen=max(last_seen, ?) WHERE id=?",
                    (when, row["job_id"]),
                )
                refreshed = False
                if len(p.description_text) > len(row["description_text"] or ""):
                    conn.execute(
                        "UPDATE job SET description_text=?, extracted_version=NULL,"
                        " blank_extractions=0, unreadable_version=NULL WHERE id=?",
                        (p.description_text, row["job_id"]),
                    )
                    conn.execute(
                        "UPDATE job_facts SET facts_version=? WHERE job_id=?",
                        ("text-replaced", row["job_id"]),
                    )
                    refreshed = True
                _add_places(conn, row["job_id"], p)
                return Stored(STILL_LISTED, row["job_id"], refreshed=refreshed)

        candidates = [c for c in _candidates(conn, p.company, title, jobs) if c.job_id != move_from]
        if same_title_only:
            key = dedup.title_key(title or "")
            candidates = [c for c in candidates if dedup.title_key(c.title or "") == key]
        match = dedup.find_match(
            p.company, title, p.description_text, candidates, freelance=freelance
        )
        # HIR-718: the employer lists this and the matched job side by side under different
        # titles, so they are two roles, however alike their text (Databricks' "Sr. Forward
        # Deployed Engineer (FDE) - Healthcare" in Boston and "… - Emerging Enterprise &
        # DNB" in London; Cohere's "ML Ops" and "GPU Infrastructure"). Try the next best.
        while match and _listed_beside(conn, match.job_id, p, title, fetched_ids):
            candidates = [c for c in candidates if c.job_id != match.job_id]
            match = dedup.find_match(
                p.company, title, p.description_text, candidates, freelance=freelance
            )
        if match:
            job_id = match.job_id
            other_ids = {
                r[0]
                for r in conn.execute(
                    "SELECT source_job_id FROM job_source WHERE job_id=? AND source=? AND source_job_id IS NOT ?",
                    (job_id, p.source, p.source_job_id),
                )
            }
            is_repost = (
                p.source in REPOST_SOURCES
                and fetched_ids is not None
                and bool(other_ids)
                and not other_ids & fetched_ids
            )
            # Judged against the stored job's title, not the sighting's own: a sighting
            # merged into the wrong job carries a link to its own posting (HIR-527).
            stored_title = conn.execute("SELECT title FROM job WHERE id=?", (job_id,)).fetchone()[
                "title"
            ]
            _put_sighting(
                conn, moving, job_id, p, found_via, when, stored_title, folded=match.retired
            )
            conn.execute(
                "UPDATE job SET last_seen=max(last_seen, ?), first_seen=min(first_seen, ?) WHERE id=?",
                (when, when, job_id),
            )
            _add_places(conn, job_id, p)
            if is_repost:
                conn.execute("UPDATE job SET repost_count = repost_count + 1 WHERE id=?", (job_id,))
                return Stored(REPOST, job_id)
            return Stored(MERGED, job_id)

        cur = conn.execute(
            "INSERT INTO job (company, title, title_key, city, location_raw, description_text,"
            " family, freelance, first_seen, last_seen)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                p.company,
                title,
                dedup.title_key(title),
                city,
                p.location_raw,
                p.description_text,
                family_of(title, p.company, [p.url]),
                int(freelance),
                when,
                when,
            ),
        )
        job_id = cur.lastrowid
        _put_sighting(conn, moving, job_id, p, found_via, when, title)
        _add_places(conn, job_id, p)
        if screenshot is not None:
            _insert_screenshot(conn, job_id, screenshot)
    jobs.add(job_id, p.company, title)
    return Stored(NEW, job_id)


def _sighting_by_url(
    conn: sqlite3.Connection,
    source: str,
    url: str,
    company: str | None,
    title: str | None,
    move_from: int | None,
) -> sqlite3.Row | None:
    """Find an existing live-job sighting matching `(source, url)` (ignoring trailing slash)
    whose company and title agree with the incoming posting (HIR-1182)."""
    u = url.strip()
    if not u:
        return None
    alt = u.rstrip("/") if u.endswith("/") else u + "/"
    ck, tk = dedup.company_key(company), dedup.title_key(title or "")
    rows = conn.execute(
        "SELECT s.id, s.job_id, j.company, j.title, j.description_text FROM job_source s"
        " JOIN job j ON j.id = s.job_id"
        f" WHERE s.source = ? AND s.url IN (?, ?) AND {live_job_clause('j')}"
        " ORDER BY s.id",
        (source, u, alt),
    ).fetchall()
    return next(
        (
            r
            for r in rows
            if r["job_id"] != move_from
            and dedup.company_key(r["company"]) == ck
            and dedup.title_key(r["title"] or "") == tk
        ),
        None,
    )


def _put_sighting(
    conn: sqlite3.Connection,
    moving: int | None,
    job_id: int,
    p: Posting,
    found_via: str | None,
    when: str,
    job_title: str | None,
    *,
    folded: bool = False,
) -> None:
    """Store this sighting of `p` on job `job_id`; `moving` is the id of its existing row
    when a repair moves it there (`ingest_one`'s move_from), which keeps that row's
    first_seen. The link mismatch is judged against the job's title (HIR-527). When
    `folded` is True (matched via a retired copy's text, HIR-1111), a newly inserted row
    is marked `folded = 1` so it never outranks the kept job's own link."""
    mismatch = int(link_mismatch(p.url, job_title))
    if moving is not None:
        conn.execute(
            "UPDATE job_source SET job_id=?, last_seen=?, link_mismatch=?, folded=0 WHERE id=?",
            (job_id, when, mismatch, moving),
        )
        return
    if not p.source_job_id and p.url:
        u = p.url.strip()
        alt = u.rstrip("/") if u.endswith("/") else u + "/"
        existing = conn.execute(
            "SELECT id FROM job_source WHERE job_id=? AND source=? AND source_job_id IS NULL"
            " AND url IN (?, ?) ORDER BY id LIMIT 1",
            (job_id, p.source, u, alt),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE job_source SET last_seen=?, board=coalesce(?, board) WHERE id=?",
                (when, p.board, existing["id"]),
            )
            return
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, found_via, first_seen, last_seen,"
        " posted_at, link_mismatch, board, folded) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            job_id,
            p.source,
            p.source_job_id or None,
            p.url or None,
            found_via,
            when,
            when,
            p.posted_at,
            mismatch,
            p.board,
            int(folded),
        ),
    )


def _listed_beside(
    conn: sqlite3.Connection,
    job_id: int,
    p: Posting,
    title: str,
    fetched_ids: frozenset[str] | None,
) -> bool:
    """Is this board posting a different role from stored job `job_id` (HIR-718)? True when
    the posting comes from an employer's own board (REPOST_SOURCES), the job has another
    sighting on that board that is in this same fetch (the employer lists both at once), and
    the two titles differ. An employer posting one role once per city uses one title, so
    those copies still merge and the job counts under each city (HIR-289); a listing that
    replaced an earlier one is not in the fetch beside it, so a renamed repost still merges.
    Without `fetched_ids` (a posting added by hand) nothing is known to be listed beside it."""
    if p.source not in REPOST_SOURCES or fetched_ids is None:
        return False
    stored = conn.execute("SELECT title FROM job WHERE id=?", (job_id,)).fetchone()
    if stored is None or dedup.title_key(stored["title"] or "") == dedup.title_key(title):
        return False
    return any(
        r[0] in fetched_ids
        for r in conn.execute(
            "SELECT source_job_id FROM job_source WHERE job_id=? AND source=?"
            " AND source_job_id IS NOT ?",
            (job_id, p.source, p.source_job_id),
        )
    )


def _add_places(conn: sqlite3.Connection, job_id: int, p: Posting) -> None:
    """Record every place this sighting names against the job (HIR-289). Only adds: a
    place an earlier sighting named stays. `job.city` reaches the table by trigger
    (migration 022), so a new job's first place is already there. A place a repair took off
    this job (`job_place_removed`, HIR-589) is not added back, whichever sighting names it."""
    removed = {
        r[0] for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id=?", (job_id,))
    }
    conn.executemany(
        "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
        [
            (job_id, place)
            for place in places_of(p.location_raw, p.title, p.description_text, p.url)
            if place not in removed
        ],
    )


def ingest(
    conn: sqlite3.Connection,
    postings: list[Posting],
    when: str | None = None,
    require_city: bool = True,
) -> Report:
    """Ingest one feed's fetch. `postings` must be the whole fetch: repost detection reads
    which ids it contains, in any order."""
    r = Report()
    fetched_ids = frozenset(p.source_job_id for p in postings if p.source_job_id)
    jobs = StoredJobs(conn)  # read once for the whole fetch, not once per posting (HIR-861)
    for p in postings:
        r.seen += 1
        res = ingest_one(
            conn, p, when, require_city, fetched_ids=fetched_ids, skip_dropped=True, jobs=jobs
        )
        if res.is_new:
            r.new += 1
            r.new_job_ids.append(res.job_id)
        elif res.kind == REPOST:
            r.reposts += 1
            r.merged += 1
        else:
            setattr(r, res.kind, getattr(r, res.kind) + 1)
    return r


def _insert_screenshot(conn: sqlite3.Connection, job_id: int, s: Screenshot) -> None:
    """The write itself, with no transaction of its own, so it can join one."""
    conn.execute(
        "INSERT OR REPLACE INTO screenshot (job_id, sha256, media_type, bytes) VALUES (?,?,?,?)",
        (job_id, s.sha256, s.media_type, s.data),
    )


def store_screenshot(
    conn: sqlite3.Connection, job_id: int, data: bytes, sha256: str, media_type: str
) -> None:
    """Keep the image so stage 1 can be re-run; one per job, replaced if re-added.

    For a job that already exists. A job being created stores its image in the same
    transaction — pass `screenshot=` to `ingest_one` instead.
    """
    with conn:
        _insert_screenshot(conn, job_id, Screenshot(data, sha256, media_type))


def job_id_for_screenshot(conn: sqlite3.Connection, sha256: str) -> int | None:
    row = conn.execute("SELECT job_id FROM screenshot WHERE sha256=?", (sha256,)).fetchone()
    return row["job_id"] if row else None
