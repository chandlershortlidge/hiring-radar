"""Given a careers-page URL, say whether that posting is already in the database — and if
not, why the feeds could not have stored it. This is how feed coverage gets audited by hand.

Does:
  - recognize hosted ATS job URLs (Greenhouse, Lever, Ashby, JOIN) and turn them into
    (source, board token, job id); a Greenhouse embed URL (`?gh_jid=`) names the job but
    not the board, so the board token is instead read off the embed widget script on the
    fetched page, when the page has one;
  - look the job up by exact (source, source_job_id), then by company + text containment
    against stored jobs (the page may have been stored via another source, e.g. arbeitnow);
  - for a page that is not a known ATS, read the posting out of JSON-LD `JobPosting` when
    the page has it, otherwise the stripped page text; a Personio tenant serving no
    JSON-LD still gives up its company and city, out of the payload it embeds; a page
    with neither gives a location when its text has a "Location:" / "Standort:" line;
  - read a Workable job link (apply.workable.com) through Workable's public job API,
    because its page is built in the browser and holds no posting text (HIR-268);
  - read a Workday job link (<company>.wdN.myworkdayjobs.com) through Workday's public job
    API, because its page turns the checker away with "429 Too Many Requests" and the API
    names every location of the job (HIR-329); and wait and retry, twice, when any site
    answers 429 (`fetch_patiently`);
  - diagnose a miss: board not in config/feeds.json; board polled but one of the
    collector's checks would have dropped it; board polled and it would have passed (a feed
    bug, or posted since the last poll); not a feed-reachable page at all. Which checks
    would drop a posting is asked of the collector (`ingest.stops`, `ingest.was_dropped`),
    never re-applied here (HIR-427).

  - log each check (`log_check`) and report coverage over the logged checks
    (`checked_coverage`): of the URLs a person checked, how many a feed already had;
    `reach_breakdown` sorts the misses by whether a feed can reach them *now*;
  - count jobs a feed has seen (`job_coverage`), leaving out the legacy screenshot imports;
  - file each check under one reason from a fixed list (HIR-290) and log it with the
    company, city and careers system, so misses can be counted (app/misses.py). A link
    whose page gives no location is logged with the city the check was run for
    (`assumed_city`, HIR-322). The reason
    comes from what the check worked out, as data (`diagnose_miss` → `filed`, HIR-428);
    the sentence a person reads is written from the same data and is never read back.
    `miss_reason` reads a sentence only for checks logged before reasons were stored.

Does NOT: write anything but the url_check log (the CLI's --add hands the resolved Posting
to app.ingest), call a model, or fetch LinkedIn (its pages are not readable without a login
and the project does not scrape it).

Invariants: `parse_ats_url`, `token_from_embed`, `posting_from_html`, `containment`,
`diagnose`, `diagnose_miss`, `filed`, `board_not_added`, `feed_had_it`, `careers_system`, `assumed_city` and `miss_reason` are pure; `check_url` and `check_posting` read the DB and never write it; `check_url` does network I/O
only through the injected fetchers and `check_posting` does none, so tests never touch the network. Coverage counts only
the first check of each URL: the /check-url skill re-checks after adding a board and
polling, and that re-check must not count as the feed having had the posting.
Text matching here is one-directional containment (how much of the *stored* JD appears on
the page), not ingest's symmetric Jaccard: a careers page carries nav, footer and other
listings, which would sink a symmetric score for the same posting.
"""

import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser

from app import dedup, employer, ingest, scope
from app.db import live_job_clause
from app.geo import ACTIVE_CITIES, CITIES, city_of, place_of
from app.html_text import VOID_ELEMENTS, attrs_hide, html_to_text, looks_like_markup
from app.sources import Posting, fetch_text, registry

CONTAINMENT_THRESHOLD = 0.7  # share of a stored JD's 3-word shingles that must appear on the page
MANUAL_SOURCES = registry.MANUAL_SOURCES  # job_source values a person added; the rest are feeds
# The legacy importer keeps the old project's dates as first_seen, all before the rebuild
# began; a screenshot first seen before this is from the old (hackathon) collection method.
REBUILD_START = "2026-10-16"

_ATS_PATTERNS = (
    # https://boards.greenhouse.io/acme/jobs/4012345  (also job-boards.greenhouse.io, job-boards.eu.greenhouse.io)
    (
        "greenhouse",
        re.compile(r"^(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io$", re.I),
        re.compile(r"^/(?P<token>[^/]+)/jobs/(?P<id>\d+)"),
    ),
    # https://jobs.lever.co/acme/0a1b2c3d-...  (optional /apply)
    (
        "lever",
        re.compile(r"^jobs\.lever\.co$", re.I),
        re.compile(r"^/(?P<token>[^/]+)/(?P<id>[0-9a-f-]{36})"),
    ),
    # https://jobs.ashbyhq.com/acme/0a1b2c3d-...
    (
        "ashby",
        re.compile(r"^jobs\.ashbyhq\.com$", re.I),
        re.compile(r"^/(?P<token>[^/]+)/(?P<id>[0-9a-f-]{36})"),
    ),
    # https://join.com/companies/acme/16814436-ai-engineer-m-f-x  (the id is the leading number)
    (
        "join",
        re.compile(r"^(?:www\.)?join\.com$", re.I),
        re.compile(r"^/companies/(?P<token>[^/]+)/(?P<id>\d+)"),
    ),
)
# A company embedding its Greenhouse board loads this script; its `for=` value is the board
# token (Greenhouse's own embed-code snippet names it exactly this way), independent of which
# greenhouse.io host happens to be serving it (boards. or job-boards., plain or .eu).
_EMBED_TOKEN_RE = re.compile(
    r"greenhouse\.io/embed/job_board(?:/js)?\?(?:[^\"'\s>]*&)?for=(?P<token>[\w-]+)", re.I
)

# One Personio tenant per subdomain, on either of the two hosts Personio serves them from
# (`acto.jobs.personio.com`, `adsquare.jobs.personio.de`). Not an ATS pattern: a Personio
# job URL is read as a page, not resolved to a board — see `_personio_fields`.
_PERSONIO_HOST_RE = re.compile(r"(?:^|\.)jobs\.personio\.(?:com|de)$", re.I)
_PERSONIO_TENANT_RE = re.compile(r"^(?P<tenant>[a-z0-9-]+)\.jobs\.personio\.(?:com|de)$", re.I)


def _personio_tenant(url: str) -> str | None:
    """The tenant subdomain of a Personio URL (`init-ag.jobs.personio.de` -> `'init-ag'`), or None."""
    m = _PERSONIO_TENANT_RE.match((urllib.parse.urlsplit(url.strip()).hostname or "").lower())
    return m["tenant"] if m else None


# Bolt's careers pages (bolt.eu/<lang>/careers/positions/<id>/) are built by Next.js: the
# job description is escaped HTML inside the page's embedded data, not in the visible text,
# which holds only the title, the locations and the site menu (HIR-330) — see
# `_next_payload_html`.
_BOLT_HOST_RE = re.compile(r"(?:^|\.)bolt\.eu$", re.I)
# Only individual Bolt position pages (bolt.eu/<lang>/careers/positions/<id>/) carry a job
# description in Next.js data; the listing page (/careers/positions/) or other bolt.eu pages
# carry only site chrome or error templates (HIR-1182).
_BOLT_POSITION_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?careers/positions/[^/]+/?$", re.I
)
_MIN_PAGE_DATA_TEXT = 200  # characters; shorter than a real posting (matches add.MIN_ADD_TEXT)
_NEXT_ERROR_SNIPPET_RE = re.compile(
    r"(?:^\s*sorry,?\s+something\s+went\s+wrong\b"
    r"|\bsorry,?\s+something\s+went\s+wrong\b.{0,120}\b(?:verif(?:y|ied)|request|try again)\b)",
    re.I | re.S,
)
# The two ways a Next.js page embeds its data: one JSON script (`__NEXT_DATA__`), or
# JavaScript string chunks pushed onto `self.__next_f`, each a JSON string literal.
_NEXT_DATA_RE = re.compile(
    r'<script[^>]*\bid=["\']__NEXT_DATA__["\'][^>]*>(?P<v>.*?)</script>', re.I | re.S
)
_NEXT_F_RE = re.compile(
    r'self\.__next_f\.push\(\[\s*\d+\s*,\s*(?P<v>"(?:[^"\\]|\\.)*")\s*\]\)', re.S
)
_JSON_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"', re.S)
# A long string in those chunks may instead travel as a text row, `<id>:T<hex length>,`
# followed by that many bytes of raw text (React's streaming format).
_TEXT_ROW_RE = re.compile(r"(?:^|\n)[0-9a-f]+:T(?P<n>[0-9a-f]+),")


def _is_bolt_position_url(url: str) -> bool:
    """True for an individual Bolt careers position URL, not a listing or other bolt.eu page."""
    u = urllib.parse.urlsplit(url.strip())
    return bool(_BOLT_HOST_RE.search(u.hostname or "") and _BOLT_POSITION_PATH_RE.match(u.path))


# Workable job links: https://apply.workable.com/<account>/j/<shortcode>/ or
# https://apply.workable.com/<account>/jobs/view/<shortcode> (optional /apply).
# Not an ATS pattern either: there is no Workable source, the posting is stored as a page
# (source=url) — but read through Workable's public job API, see `posting_from_workable`.
_WORKABLE_HOST = "apply.workable.com"
_WORKABLE_PATH_RE = re.compile(
    r"^/(?P<account>[^/]+)/(?:j|jobs/view)/(?P<code>[0-9A-Za-z]+)(?:/|$)"
)

# Workday job links: https://<tenant>.wd501.myworkdayjobs.com/[en-US/]<site>/job/<place>/<Title_ReqId>
# (optional /apply). Like Workable, read through the vendor's public job API rather than
# the page, and stored as a page (source=url) — see `posting_from_workday` (HIR-329).
_WORKDAY_HOST_RE = re.compile(r"^(?P<tenant>[a-z0-9_-]+)\.(?:wd\d+\.)?myworkdayjobs\.com$")
_SMARTRECRUITERS_HOST_RE = re.compile(r"^(?:jobs|careers)\.smartrecruiters\.com$")
_SMARTRECRUITERS_PATH_RE = re.compile(r"^/(?P<company>[^/?#]+)/(?P<id>\d+)(?:-[^/?#]*)?/?$")
_WORKDAY_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}-[A-Z]{2}/)?(?P<site>[^/]+)/job/(?P<job>.+?)(?:/apply(?:/.*)?)?/?$"
)

# "429 Too Many Requests": how long to wait before each further try, in seconds. A site's
# own Retry-After is used instead when it gives one, up to the cap — the checker is run by
# a person waiting for the answer, so it never sleeps for minutes.
RETRY_WAITS = (2, 5)
MAX_RETRY_WAIT = 20

# Platform names that can sit in a page's site name, title tail or hostname without naming
# the employer: the job boards and ATS vendors this project meets. A page declaring one of
# these declares where it is hosted, not who is hiring (HIR-198).
_GENERIC_SITE_NAMES = frozenset(
    {
        "linkedin",
        "indeed",
        "stepstone",
        "glassdoor",
        "xing",
        "personio",
        "workday",
        "myworkdayjobs",
        "greenhouse",
        "lever",
        "ashby",
        "ashbyhq",
        "join",
        # Every source this project polls (app/sources/registry.py), by its site name and by
        # the hostname label its posting links carry. A feed job stored blank whose page has
        # gone must stay blank, not become a job at "Arbeitsagentur" (HIR-211).
        # tests/test_check.py fails when a polled source has no address covered here.
        "arbeitsagentur",
        "bundesagentur für arbeit",
        "arbeitnow",
        "startup",
        "startup jobs",
        "startup.jobs",
        "jsearch",
        "rapidapi",
        "openwebninja",
        # JSearch is a search over other job sites and links to whichever one carried the
        # posting. These are the ones its stored links have named so far that are job sites,
        # not employers.
        "learn4good",
        "trabajo",
        "jobleads",
        "jooble",
        "speedyapply",
        "freelance",
        "devjobs",
        "absolventa",
        "efinancialcareers",
        "nortjobs",
    }
)
# Title tails that name a careers section rather than a company ("AI Engineer | Careers").
_GENERIC_TITLE_TAILS = frozenset(
    {"jobs", "job", "careers", "career", "karriere", "join us", "jobs & careers"}
)
# A page title's last "|", "–"/"—", spaced "-", or " at " splits it into role and company.
# The hyphen needs space on both sides so "Machine-Learning Engineer" never splits.
_TITLE_TAIL_RE = re.compile(r"\s*\|\s*|\s+[–—-]\s+|\s+at\s+")
# acme.co.uk → acme: hostname labels that are a public-suffix part, not the company.
_SECOND_LEVEL_TLDS = frozenset({"co", "com", "org", "net", "ac", "gov"})
# SAP SuccessFactors career sites (jobs.bayer.com) title every posting page
# "<job title> Stellendetails | <company>" ("Job Details" in English): page furniture that
# is not part of the job title (HIR-268). Matched at the end, or just before the "|".
_JOB_DETAILS_SUFFIX_RE = re.compile(r"\s+(?:Stellendetails|Job Details)(?=\s*(?:\||$))", re.I)
# A posting with no structured data that still states its place on a line of its own:
# "Location: Deutschland : Berlin : Berlin" (jobs.bayer.com), "Standort: Berlin".
_LOCATION_LINE_RE = re.compile(
    r"^[ \t]*(?:Location|Standort|Arbeitsort|Einsatzort)[ \t]*:[ \t]*(?P<v>\S[^\n]*)$", re.I | re.M
)
# Zero-width and non-breaking characters a rich-text editor leaves around such a line.
_INVISIBLE_RE = re.compile(
    "[" + "".join(map(chr, (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0xA0))) + "]"
)
_MAX_LOCATION_LINE = 80  # characters; a longer "Location: …" line is a sentence, not a place


def location_from_text(text: str) -> str | None:
    """The value of the first "Location:" / "Standort:" line in a page's text, or None.

    Only a short line counts, so a sentence that happens to start with the label is not
    stored as a place. What the line says is returned as written; whether it names a
    tracked city is `app.geo`'s call, as for every other location."""
    for m in _LOCATION_LINE_RE.finditer(_INVISIBLE_RE.sub(" ", text)):
        value = " ".join(m["v"].split())
        if value and len(value) <= _MAX_LOCATION_LINE:
            return value
    return None


# HIR-1220: Company job pages without JSON-LD often put a site slogan in <title> and the real
# job title in <h1>, with the city either in a labelled HTML field (<span>Location</span>
# <span>Berlin</span>) or in a short place/work-mode badge right under the <h1> ("Berlin / Hybrid").
_MAX_HEADING_TITLE = 160
_MAX_HEADING_META = 12
_LOCATION_LABEL_RE = re.compile(r"^(?:location|standort|arbeitsort|einsatzort)s?\s*:?$", re.I)
_META_LABELS = frozenset(
    {
        "type",
        "team",
        "department",
        "category",
        "employment",
        "contract",
        "salary",
        "posted",
        "apply",
        "role",
        "level",
        "seniority",
        "abteilung",
        "bereich",
        "anstellungsart",
        "vertragsart",
        "eintrittsdatum",
    }
)
_WORK_MODE_WORDS = frozenset(
    {
        "hybrid",
        "remote",
        "on-site",
        "onsite",
        "in-office",
        "office",
        "homeoffice",
        "wfh",
        "flexible",
        "mobil",
        "mobile",
    }
)
_PLACE_BADGE_WORDS = _WORK_MODE_WORDS | frozenset(
    {
        "full-time",
        "fulltime",
        "part-time",
        "parttime",
        "vollzeit",
        "teilzeit",
        "permanent",
        "festanstellung",
        "feste",
        "anstellung",
        "germany",
        "deutschland",
        "de",
        "uk",
        "united",
        "kingdom",
        "england",
        "netherlands",
        "nl",
        "usa",
        "us",
        "ca",
        "california",
        "ny",
        "tx",
        "texas",
        "ma",
        "massachusetts",
        "wa",
        "washington",
        "il",
        "illinois",
        "eu",
        "europe",
        "emea",
        "dach",
        "hq",
        "headquarters",
        "or",
        "oder",
        "and",
        "und",
        "&",
    }
)
_CITY_ALIAS_RE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(alias)
        for alias in sorted(
            (a for aliases in CITIES.values() for a in aliases),
            key=len,
            reverse=True,
        )
    )
    + r")\b",
    re.I,
)
_PLACE_SPLIT_RE = re.compile(r"[\s,/|·•()–—📍]+")
_SKIP_BODY_TAGS = frozenset({"head", "script", "style", "noscript", "svg", "nav", "footer", "form"})
_HEADING_BREAK_TAGS = frozenset({"h2", "h3", "h4", "h5", "h6"})
_BREAK_META_TAGS = _HEADING_BREAK_TAGS | frozenset({"input", "select", "textarea"})
_BREAK_TOKEN_TAGS = _HEADING_BREAK_TAGS | frozenset({"a", "header"})


def _is_place_tokens(text: str) -> bool:
    """True when every word in `text` outside recognized city names is a place/work-mode word."""
    remainder = _CITY_ALIAS_RE.sub(" ", text)
    tokens = [t.strip("-").lower() for t in _PLACE_SPLIT_RE.split(remainder)]
    return all(t in _PLACE_BADGE_WORDS for t in tokens if t)


def _is_place_badge(text: str) -> bool:
    """True when `text` is a short place/work-mode badge (e.g. 'Berlin', 'Berlin / Hybrid',
    'San Francisco, CA'), not a prose sentence that happens to mention a city."""
    if not text or len(text) > _MAX_LOCATION_LINE or city_of(text) is None:
        return False
    return _is_place_tokens(text)


def _is_place_value(text: str) -> bool:
    """True when `text` is a short place or remote-region value (e.g. 'Berlin', 'Remote (EU)'),
    not a prose sentence or nav link paired with a bare 'Location'/'Locations' label."""
    if not text or len(text) > _MAX_LOCATION_LINE or place_of(text) is None:
        return False
    return _is_place_tokens(text)


def _is_work_mode_suffix(text: str) -> bool:
    """True for a standalone work-mode tail like '/ Hybrid' or '/ Remote' after a city span."""
    if not text.startswith("/"):
        return False
    tokens = [t.strip("-").lower() for t in _PLACE_SPLIT_RE.split(text)]
    words = [t for t in tokens if t]
    return bool(words) and all(w in _WORK_MODE_WORDS for w in words)


def _labelled_location(tokens: list[str | None]) -> str | None:
    """First labelled location value in a sequence of visible HTML text tokens, or None.

    Handles both inline 'Location: Berlin' and split-element pairs like
    <span>Location</span><span>Berlin</span> (Freshflow) or <dt>Standort</dt><dd>Berlin</dd>.
    Rejects nav labels and prose sentences via `_is_place_value`."""
    for i, tok in enumerate(tokens):
        if tok is None:
            continue
        m = _LOCATION_LINE_RE.match(tok)
        if m:
            value = " ".join(m["v"].split())
            if _is_place_value(value):
                return value
        if _LOCATION_LABEL_RE.match(tok) and i + 1 < len(tokens):
            val = tokens[i + 1]
            if (
                val
                and not _LOCATION_LABEL_RE.match(val)
                and val.rstrip(":").lower() not in _META_LABELS
                and _is_place_value(val)
            ):
                if (
                    i + 2 < len(tokens)
                    and tokens[i + 2]
                    and _is_work_mode_suffix(tokens[i + 2])
                    and len(val) + 1 + len(tokens[i + 2]) <= _MAX_LOCATION_LINE
                ):
                    return f"{val} {tokens[i + 2]}"
                return val
    return None


def _title_from_headings(page_title: str, headings: list[str]) -> tuple[str, int | None]:
    """Pick a job-like <h1> over <title> when <title> is a generic site headline or carries
    a redundant company tail that the <h1> omits (HIR-1220).

    Returns (chosen_title, heading_index). Generic headings like 'Careers' or 'Join us'
    never overwrite <title> because they fail `ingest.in_scope_title`."""
    if not ingest.in_scope_title(page_title):
        for i, h in enumerate(headings):
            if len(h) <= _MAX_HEADING_TITLE and ingest.in_scope_title(h):
                return h, i
        return page_title, None
    head, tail = split_title_tail(page_title)
    if tail:
        for i, h in enumerate(headings):
            if (
                len(h) <= _MAX_HEADING_TITLE
                and h.casefold() == head.casefold()
                and ingest.in_scope_title(h)
            ):
                return h, i
    for i, h in enumerate(headings):
        if h.casefold() == page_title.casefold():
            return page_title, i
    return page_title, None


def _heading_location(
    parser: "_PageParser", heading_idx: int | None
) -> tuple[str | None, str | None]:
    """Extract a location from labelled HTML fields or short place badges right under <h1>,
    falling back to labelled HTML fields in the main body only if the heading area has none.

    Returns (location, source_label) where source_label is 'location field' or 'heading',
    or (None, None) when nothing usable is found."""
    meta_order: list[list[str]] = []
    if heading_idx is not None and 0 <= heading_idx < len(parser.heading_meta):
        meta_order.append(parser.heading_meta[heading_idx])
    for i, meta in enumerate(parser.heading_meta):
        if i != heading_idx:
            meta_order.append(meta)
    for meta in meta_order:
        if loc := _labelled_location(list(meta)):
            return loc, "location field"
    for meta in meta_order:
        for i, tok in enumerate(meta):
            if _is_place_badge(tok):
                clean = tok.lstrip("/·•| ").strip()
                if (
                    i + 1 < len(meta)
                    and _is_work_mode_suffix(meta[i + 1])
                    and len(clean) + 1 + len(meta[i + 1]) <= _MAX_LOCATION_LINE
                ):
                    return f"{clean} {meta[i + 1]}", "heading"
                return clean, "heading"
    if loc := _labelled_location(parser.body_tokens):
        return loc, "location field"
    return None, None


def split_title_tail(title: str) -> tuple[str, str | None]:
    """ "Senior AI Engineer | Acme" → ("Senior AI Engineer", "Acme"), on the LAST separator
    so "AI Engineer - NLP | Acme" keeps its subtitle. (title, None) when there is none."""
    last = None
    for m in _TITLE_TAIL_RE.finditer(title):
        last = m
    if last is None:
        return title.strip(), None
    return title[: last.start()].strip(), title[last.end() :].strip()


def _usable_company(name: str | None) -> bool:
    """A candidate company name is usable unless it is blank, a single character, truncated
    (an ellipsis means the page or store cut it off mid-name), or a generic platform or
    careers-section name."""
    if not name:
        return False
    low = name.strip().lower()
    return (
        len(low) > 1
        and "…" not in name
        and "..." not in name
        and low not in _GENERIC_SITE_NAMES
        and low not in _GENERIC_TITLE_TAILS
    )


# Career-site headline prefixes that Personio tenants often put in their page title or
# career-site settings instead of the bare company name (HIR-725: "Dein Einstieg bei der ]init[ AG").
_CAREER_SLOGAN_RE = re.compile(
    r"^(?:"
    r"(?:(?:dein|ihr)\s+)?einstieg\s+bei(?:\s+(?:der|dem|den))?"
    r"|(?:karriere|jobs?|arbeiten)\s+bei(?:\s+(?:der|dem|den))?"
    r"|(?:careers?|jobs?|work(?:ing)?|join\s+us)\s+at(?:\s+the)?"
    r")\s+",
    re.I,
)


def _strip_career_slogan(name: str | None) -> str | None:
    """Strip a career-page headline prefix ("Dein Einstieg bei der ]init[ AG" -> "]init[ AG")
    when what remains is still a usable company name; otherwise return `name` stripped."""
    if not name:
        return None
    s = name.strip()
    if not s:
        return None
    cleaned = _CAREER_SLOGAN_RE.sub("", s).strip()
    return cleaned if cleaned and _usable_company(cleaned) else s


def company_from_page(url: str, parser: "_PageParser") -> tuple[str | None, str | None]:
    """(company, rule) read off a page that has no structured job data; (None, None) when
    nothing usable. Rules in order (HIR-198): the site name the page declares, the page
    title's tail, the hostname's registrable label. `rule` names which one answered, for
    the check's notes; "title tail" also tells the caller to strip the tail off the title.
    """
    site = (parser.site_name or parser.application_name).strip()
    if _usable_company(site):
        return site, "site name"
    _, tail = split_title_tail(parser.title.strip())
    if _usable_company(tail):
        return tail, "title tail"
    labels = (urllib.parse.urlsplit(url).hostname or "").lower().split(".")
    labels = [l for l in labels if l and l != "www"]
    if len(labels) >= 2:
        name = labels[-3] if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL_TLDS else labels[-2]
        if _usable_company(name):
            return name.capitalize(), "domain"
    return None, None


@dataclass(frozen=True)
class AtsRef:
    source: str
    token: str | None  # board token; None when the URL names the job but not the board
    job_id: str


def parse_ats_url(url: str) -> AtsRef | None:
    """Hosted ATS job URL → AtsRef. Anything else → None.

    Greenhouse embeds (`https://acme.com/careers?gh_jid=4012345`) give the job id but not the
    board token, so the ref has token=None: exact lookup works, board fetch does not.
    """
    u = urllib.parse.urlsplit(url.strip())
    for source, host_pat, path_pat in _ATS_PATTERNS:
        if host_pat.match(u.hostname or ""):
            m = path_pat.match(u.path)
            if m:
                return AtsRef(source, m["token"], m["id"])
    q = dict(urllib.parse.parse_qsl(u.query))
    if q.get("gh_jid", "").isdigit():
        return AtsRef("greenhouse", None, q["gh_jid"])
    return None


def token_from_embed(markup: str) -> str | None:
    """A `gh_jid` URL's page, when Greenhouse's own job board is embedded on it, carries a
    script tag loading `.../embed/job_board(/js)?for=<token>` — that `for=` value is the
    board token the URL itself doesn't carry. None when no such script is on the page
    (a custom-built careers page, or the embed removed since)."""
    m = _EMBED_TOKEN_RE.search(markup)
    return m["token"] if m else None


class _PageParser(HTMLParser):
    """Collect <title>, the longest meta/og description, the declared site name
    (og:site_name / application-name), every <script type="application/ld+json"> body,
    and visible <h1> headings with their immediately following short metadata tokens."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta_description = ""
        self.site_name = ""
        self.application_name = ""
        self.ld_json: list[str] = []
        self.headings: list[str] = []
        self.heading_meta: list[list[str]] = []
        self.body_tokens: list[str | None] = []
        self._in: str | None = None
        self._skip_stack: list[tuple[str, int]] = []
        self._in_h1 = False
        self._h1_buf: list[str] = []
        self._collecting_meta = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in = "title"
        elif tag == "meta" and (a.get("name") or a.get("property") or "").lower() in (
            "description",
            "og:description",
        ):
            content = (a.get("content") or "").strip()
            if len(content) > len(self.meta_description):
                self.meta_description = content
        elif tag == "meta" and (a.get("property") or "").lower() == "og:site_name":
            self.site_name = (a.get("content") or "").strip()
        elif tag == "meta" and (a.get("name") or "").lower() == "application-name":
            self.application_name = (a.get("content") or "").strip()
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in = "ld"
            self.ld_json.append("")

        if tag in VOID_ELEMENTS:
            if not self._skip_stack and tag in _BREAK_META_TAGS:
                self._collecting_meta = False
                self.body_tokens.append(None)
            return
        if self._skip_stack:
            top_tag, depth = self._skip_stack[-1]
            if tag == top_tag:
                self._skip_stack[-1] = (top_tag, depth + 1)
            return
        if tag in _SKIP_BODY_TAGS or attrs_hide(attrs):
            self._skip_stack.append((tag, 1))
            if tag in ("nav", "footer", "form"):
                self._collecting_meta = False
                self.body_tokens.append(None)
            return
        if tag == "h1" and not self._in_h1:
            self._in_h1 = True
            self._h1_buf = []
            self._collecting_meta = False
            self.body_tokens.append(None)
        elif tag in _BREAK_META_TAGS:
            self._collecting_meta = False
            self.body_tokens.append(None)
        elif tag in _BREAK_TOKEN_TAGS:
            self.body_tokens.append(None)

    def handle_endtag(self, tag):
        if (tag == "title" and self._in == "title") or (tag == "script" and self._in == "ld"):
            self._in = None
        if tag in ("body", "html"):
            self._skip_stack.clear()
        elif self._skip_stack:
            top_tag, depth = self._skip_stack[-1]
            if tag == top_tag:
                if depth > 1:
                    self._skip_stack[-1] = (top_tag, depth - 1)
                else:
                    self._skip_stack.pop()
            return
        if tag == "h1" and self._in_h1:
            self._in_h1 = False
            heading = " ".join(_INVISIBLE_RE.sub(" ", "".join(self._h1_buf)).split())
            self._h1_buf = []
            if heading:
                self.headings.append(heading)
                self.heading_meta.append([])
                self._collecting_meta = True
        elif tag in _BREAK_TOKEN_TAGS:
            self.body_tokens.append(None)

    def handle_data(self, data):
        if self._in == "title":
            self.title += data
        elif self._in == "ld":
            self.ld_json[-1] += data
        if self._skip_stack:
            return
        if self._in_h1:
            self._h1_buf.append(data)
            return
        s = " ".join(_INVISIBLE_RE.sub(" ", data).split())
        if not s:
            return
        self.body_tokens.append(s)
        if self._collecting_meta:
            if len(s) > _MAX_LOCATION_LINE or len(self.heading_meta[-1]) >= _MAX_HEADING_META:
                self._collecting_meta = False
            else:
                self.heading_meta[-1].append(s)


def _job_postings(obj) -> list[dict]:
    """Walk a JSON-LD value and return every JobPosting node (top level, @graph, or arrays)."""
    if isinstance(obj, list):
        return [p for o in obj for p in _job_postings(o)]
    if not isinstance(obj, dict):
        return []
    t = obj.get("@type")
    if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
        return [obj]
    return _job_postings(obj.get("@graph", []))


# schema.org JobPosting fields that some pages fill with the half of the posting their
# "description" leaves out (HIR-1124: Exxeta puts the requirements in "responsibilities").
JOBPOSTING_TEXT_FIELDS = (
    "responsibilities",
    "qualifications",
    "skills",
    "experienceRequirements",
    "educationRequirements",
)


# A field whose every line or comma-separated piece has fewer words than this (words in
# brackets not counted) is a list of tags, not the employer's prose (HIR-1124: get-in-it.de
# fills "skills" with its board's tag cloud, half of it absent from the posting).
PROSE_MIN_WORDS = 4
_PIECE_SPLIT_RE = re.compile(r"[\n,;|•]+")
_BRACKETED_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def _is_prose(text: str) -> bool:
    """True when some line or comma-separated piece of `text` has PROSE_MIN_WORDS words."""
    return any(
        len(_BRACKETED_RE.sub(" ", piece).strip(" -*").split()) >= PROSE_MIN_WORDS
        for piece in _PIECE_SPLIT_RE.split(text)
    )


def _ld_field_text(value) -> str:
    """One JobPosting text field as plain text: a string, a list of them, or a node's
    description or name. Numbers and nodes with neither (monthsOfExperience) give ""."""
    if isinstance(value, str):
        return html_to_text(value)
    if isinstance(value, list):
        return "\n".join(t for v in value if (t := _ld_field_text(v)))
    if isinstance(value, dict):
        for key in ("description", "name"):
            if isinstance(value.get(key), str):
                return html_to_text(value[key])
    return ""


_LIST_MARKER_RE = re.compile(r"^[-•*\s]+")


def _squashed(text: str) -> str:
    """`text` for comparing: one line, single spaces, no case, and no list marker at the
    start of a line (html_to_text writes "- " before an <li>; the same item in a JSON
    list or after a <br> has none)."""
    return " ".join(
        " ".join(_LIST_MARKER_RE.sub("", line).split()) for line in text.splitlines()
    ).casefold()


def _lines_not_in(extra: str, text: str) -> str:
    """The lines of `extra` that `text` does not already hold (`_squashed` on both sides).
    A field that is in `text` as one run comes back empty whatever its line breaks; one
    with no line there comes back unchanged."""
    have = _squashed(text)
    if _squashed(extra) in have:
        return ""
    lines = [line for line in extra.splitlines() if _squashed(line)]
    kept = [line for line in lines if _squashed(line) not in have]
    return extra if len(kept) == len(lines) else "\n".join(kept)


def jobposting_text(jp: dict) -> tuple[str, list[str]]:
    """The posting's text out of a JobPosting node, and the fields added to its description.

    The description comes first, unchanged. Each of JOBPOSTING_TEXT_FIELDS follows it,
    after a blank line, only when it is prose rather than a list of tags (`_is_prose`:
    a board's tags are not the employer's words, and reading them in would invent
    requirements), and only its lines that are not already there (spacing, case and list
    markers aside), so a page that writes the whole posting into "description" reads
    exactly as before, also when a field repeats the description's bullets as a list.
    A node with no description gives "" and no fields: the caller then reads the page.
    """
    text = html_to_text(jp.get("description") or "")
    added: list[str] = []
    if not text:
        return "", added
    for name in JOBPOSTING_TEXT_FIELDS:
        extra = _ld_field_text(jp.get(name))
        if extra and _is_prose(extra) and (extra := _lines_not_in(extra, text)):
            text = f"{text}\n\n{extra}"
            added.append(name)
    return text, added


def _address_text(addr) -> str | None:
    if isinstance(addr, str):
        return addr.strip() or None
    if isinstance(addr, dict):
        parts = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
        return ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip()) or None
    return None


def _place_of(loc) -> str | None:
    """One jobLocation → its address as text. schema.org allows a Place several addresses,
    and get-in-it.de writes even a single one as a list (HIR-268); each is kept."""
    if not isinstance(loc, dict):
        return None
    addr = loc.get("address")
    if isinstance(addr, list):
        return "; ".join(t for t in map(_address_text, addr) if t) or None
    if isinstance(addr, (str, dict)):
        return _address_text(addr)
    return loc.get("name")


def _remote_of(jp: dict) -> str | None:
    """schema.org remote: jobLocationType TELECOMMUTE, with applicantLocationRequirements
    naming where applicants may live → "Remote (Germany, France)" or plain "Remote"."""
    if str(jp.get("jobLocationType") or "").upper() != "TELECOMMUTE":
        return None
    reqs = jp.get("applicantLocationRequirements")
    names = [
        r.get("name") if isinstance(r, dict) else r
        for r in (reqs if isinstance(reqs, list) else [reqs])
    ]
    names = [n.strip() for n in names if isinstance(n, str) and n.strip()]
    return f"Remote ({', '.join(names)})" if names else "Remote"


def _location_of(jp: dict) -> str | None:
    """Every place the posting lists, "; "-joined — as Greenhouse does — so a multi-office
    posting whose first office is untracked still maps to a tracked city. A remote posting
    adds its remote segment."""
    loc = jp.get("jobLocation")
    places = [_place_of(l) for l in (loc if isinstance(loc, list) else [loc])] + [_remote_of(jp)]
    return "; ".join(p for p in places if p) or None


def _personio_field(flat: str, pattern: str) -> str | None:
    """First non-blank string value out of Personio's payload, JSON escapes decoded. None when absent or blank."""
    for m in re.finditer(pattern, flat):
        try:
            value = json.loads(f'"{m["v"]}"')
        except ValueError:
            value = m["v"]
        if value := value.strip():
            return value
    return None


def _personio_fields(markup: str) -> tuple[str | None, str | None]:
    """(company, location) out of the Next.js payload a Personio tenant embeds in its page.

    The tenants that serve no JSON-LD still carry the posting as JSON inside a JavaScript
    string, so its quotes arrive backslash-escaped (`\\"main_office\\":\\"Berlin\\"`);
    dropping that escaping first lets one plain pattern read either form. The payload is
    preferred over the visible location label because the label's CSS class carries a
    build hash that changes between Personio releases.

    `main_office` ("Berlin", "Berlin (Remote)") is the city as the page shows it next to
    the title, and `city_of` reads a tracked city out of either; the first office address
    is the fallback, by its `name` and not its `city`, because a remote posting puts
    "Remote" in `city` and the city in `state`. Company is blank on some tenants — those
    still need `--company`.

    `additional_offices` (a list of office names) follows the main office, "; "-joined as
    every other reader does, so a posting whose main office is untracked still maps to a
    tracked city (HIR-289: Cloover lists Wien first and Berlin second).
    """
    flat = markup.replace('\\"', '"')
    company = _strip_career_slogan(_personio_field(flat, r'"company_name"\s*:\s*"(?P<v>[^"]*)"'))
    if not _usable_company(company):
        company = None
    return company, "; ".join(_personio_offices(flat)) or None


def _personio_offices(flat: str) -> list[str]:
    """The office names of Personio's payload, main office first, blanks and repeats dropped."""
    main = _personio_field(flat, r'"main_office"\s*:\s*"(?P<v>[^"]*)"') or _personio_field(
        flat, r'"office_addresses"\s*:\s*\[\s*\{\s*"name"\s*:\s*"(?P<v>[^"]*)"'
    )
    places = [main] + _personio_list(flat, "additional_offices")
    return list(dict.fromkeys(p for p in places if p))


def _with_personio_offices(location: str | None, markup: str) -> str | None:
    """A Personio JSON-LD location plus every payload office it did not already name (HIR-292).

    Personio writes one JSON-LD place per office, but an office with no street address
    ("Remote (Europe)") arrives with an empty address and is dropped, so
    super-ai.jobs.personio.de/job/1592103 read as Berlin alone. The payload still has
    the office by name. An office is already named when the JSON-LD text contains its
    name or one of its places is the same tracked city ("Berlin (Remote)" next to
    "Berlin, DE"), so a city is not listed twice.
    """
    named = [s.strip() for s in (location or "").split(";") if s.strip()]
    cities = {city_of(s) for s in named} - {None}
    for office in _personio_offices(markup.replace('\\"', '"')):
        if any(office.casefold() in s.casefold() for s in named) or city_of(office) in cities:
            continue
        named.append(office)
    return "; ".join(named) or None


def _personio_list(flat: str, key: str) -> list[str]:
    """A list of strings out of Personio's payload (`"additional_offices":["Berlin"]`).
    Empty when absent, unreadable or not a list of strings."""
    m = re.search(r'"' + key + r'"\s*:\s*(?P<v>\[[^\]]*\])', flat)
    if not m:
        return []
    try:
        values = json.loads(m["v"])
    except ValueError:
        return []
    return (
        [v.strip() for v in values if isinstance(v, str) and v.strip()]
        if isinstance(values, list)
        else []
    )


def _strings_in(value) -> list[str]:
    """Every string inside a parsed JSON value, at any depth."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for v in value for s in _strings_in(v)]
    return []


def _next_payload_html(markup: str) -> str | None:
    """The longest piece of HTML in a Next.js page's embedded data, as plain text; None
    when the page embeds none.

    Reads both forms Next.js uses: the `__NEXT_DATA__` JSON script, and the
    `self.__next_f.push([1, "..."])` chunks, which are joined (one string can span two
    chunks); their text rows are taken whole and the rest is searched for JSON string
    literals. A string counts as HTML only when it
    holds several formatting tags (`looks_like_markup`), so a title or a menu label never
    wins; of those, the one with the most text is the posting.
    """
    candidates: list[str] = []
    for m in _NEXT_DATA_RE.finditer(markup):
        try:
            candidates += _strings_in(json.loads(m["v"]))
        except ValueError:
            continue
    chunks = []
    for m in _NEXT_F_RE.finditer(markup):
        try:
            chunks.append(json.loads(m["v"]))
        except ValueError:
            continue
    stream, rest = "".join(chunks), []
    while m := _TEXT_ROW_RE.search(stream):
        tail = stream[m.end() :].encode("utf-8")
        size = int(m["n"], 16)
        candidates.append(tail[:size].decode("utf-8", errors="ignore"))
        rest.append(stream[: m.start()])
        stream = "\n" + tail[size:].decode("utf-8", errors="ignore")
    rest.append(stream)
    for lit in _JSON_STRING_RE.findall("".join(rest)):
        try:
            candidates.append(json.loads(lit))
        except ValueError:
            continue
    # One candidate is one block of the page, not the page: no whole-page floor (HIR-1181).
    # Drop short menu blocks and Bolt's error/verification template so a page without a job
    # description falls back to the visible page text instead of storing an error banner (HIR-1182).
    texts = [
        t
        for c in candidates
        if isinstance(c, str)
        and looks_like_markup(c)
        and len(t := html_to_text(c, keep_if_all_hidden=False)) >= _MIN_PAGE_DATA_TEXT
        and not _NEXT_ERROR_SNIPPET_RE.search(t)
    ]
    return max(texts, key=len, default=None) or None


_BOLT_LOCATION_INLINE_RE = re.compile(
    r"^[ \t]*locations?[ \t]*(?:/|:)[ \t]*(?P<v>\S[^\n]*)$", re.I | re.M
)
_BOLT_STOP_LABELS = _META_LABELS | frozenset(
    {
        "apply",
        "apply now",
        "share",
        "about",
        "about the role",
        "overview",
        "work mode",
        "office",
        "benefits",
        "requirements",
        "responsibilities",
    }
)


def _looks_like_bolt_place(text: str) -> bool:
    """True when `text` looks like a Bolt location value ('Tallinn, Estonia', 'Berlin, Germany',
    'Berlin', 'Berlin · Tallinn · Bucharest'), not a nav link ('Careers') or prose sentence."""
    if not text or len(text) > _MAX_LOCATION_LINE or text.endswith("."):
        return False
    low = text.rstrip(":").lower()
    if low in _BOLT_STOP_LABELS or _LOCATION_LABEL_RE.match(text):
        return False
    if text.isupper() and len(text) > 3 and "," not in text:
        return False
    if len(text.split()) > 10:
        return False
    return place_of(text) is not None or "," in text or "·" in text


def _bolt_location(parser: "_PageParser") -> str | None:
    """Extract location(s) from a Bolt careers position page (HIR-1182).

    Real Bolt pages show locations as 'LOCATIONS / Tallinn, Estonia', as a 'LOCATIONS'
    label followed by one or more short city/country tokens, or as a short multi-city line
    under <h1> ('Berlin · Tallinn · Bucharest'). Reads from `parser.body_tokens` (which
    already skips nav/footer/form/hidden elements). Returns the raw location string
    ('; '-joined when multiple) or None; whether it names a tracked city is `app.geo`'s call."""
    tokens = parser.body_tokens
    for tok in tokens:
        if not tok:
            continue
        m = _BOLT_LOCATION_INLINE_RE.match(tok)
        if m:
            val = " ".join(m["v"].split())
            if _looks_like_bolt_place(val):
                return val
    for i, tok in enumerate(tokens):
        if not tok or not _LOCATION_LABEL_RE.match(tok):
            continue
        places: list[str] = []
        j = i + 1
        # Allow a single structural break right after a heading/block label (e.g. <h3>LOCATIONS</h3>).
        if j < len(tokens) and tokens[j] is None:
            j += 1
        while j < len(tokens):
            nxt = tokens[j]
            if nxt is None:
                if places:
                    break
                j += 1
                continue
            if not _looks_like_bolt_place(nxt):
                break
            places.append(nxt)
            j += 1
        if places:
            return "; ".join(dict.fromkeys(places))
    for meta in parser.heading_meta:
        for tok in meta:
            if (
                len(tok) <= _MAX_LOCATION_LINE
                and not tok.endswith(".")
                and place_of(tok) is not None
                and ("·" in tok or "," in tok or "/" in tok or _is_place_badge(tok))
                and len(tok.split()) <= 10
            ):
                return tok.lstrip("/·•| ").strip()
    return None


def posting_from_html(
    url: str,
    markup: str,
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
    notes: list[str] | None = None,
) -> tuple[Posting, str]:
    """Build a Posting from a careers page. Returns (posting, how), how ∈ {'json-ld', 'page-text', 'meta-description', 'page-data'}.

    JSON-LD JobPosting wins when present: its description is the posting alone, plus any
    requirements a page keeps in other JobPosting fields (`jobposting_text`). Otherwise
    the whole page's text is the description and the caller's --company/--title fill in
    what the page cannot say for itself. A JavaScript-rendered page (jobs.gem.com) has
    almost no body text; when its meta description is longer, that is the description.
    Explicit flags override JSON-LD fields.

    A Personio tenant that serves no JSON-LD can still give its company and location, out
    of the payload Personio embeds (`_personio_fields`); `--company`/`--location` override
    that too. `how` keeps naming where the *description* came from, which on those pages
    is still the page text. A Personio tenant that does serve JSON-LD keeps its JSON-LD
    location and gains the payload offices it left out (`_with_personio_offices`).

    A Bolt careers position page (`bolt.eu/<lang>/careers/positions/<id>/`) carries its
    description only in its embedded Next.js data (`_next_payload_html`, HIR-330, HIR-1182);
    `how` is then 'page-data'. Non-position Bolt pages and pages whose embedded data holds
    only an error template fall back to the page text. The visible page's `LOCATIONS` block
    or heading city list gives the location (`_bolt_location`).

    Any other page without JSON-LD gives a location only when its text states one on a
    labelled line (`location_from_text`), and its title loses a "Stellendetails" /
    "Job Details" suffix (HIR-268, jobs.bayer.com).
    """
    p = _PageParser()
    p.feed(markup)
    p.close()
    personio = bool(_PERSONIO_HOST_RE.search(urllib.parse.urlparse(url).hostname or ""))
    for raw in p.ld_json:
        try:
            nodes = _job_postings(json.loads(raw))
        except ValueError:
            continue
        if nodes:
            jp = nodes[0]
            org = jp.get("hiringOrganization")
            org_name = (
                org.get("name")
                if isinstance(org, dict)
                else (org if isinstance(org, str) else None)
            )
            text, added = jobposting_text(jp)
            if added and notes is not None:
                notes.append(f"posting text also read from the page's {', '.join(added)}")
            ld_location = _location_of(jp)
            if personio and not location:
                ld_location = _with_personio_offices(ld_location, markup)
            ld_company = (org_name or "").strip() or None
            if personio and not company:
                ld_company = _strip_career_slogan(ld_company)
                if not _usable_company(ld_company):
                    ld_company, _ = _personio_fields(markup)
                    if not ld_company:
                        ld_company, rule = company_from_page(url, p)
                        ld_company = _strip_career_slogan(ld_company)
                        if ld_company and notes is not None:
                            notes.append(f"company read from the page's {rule}: {ld_company!r}")
            return Posting(
                source="url",
                source_job_id="",
                url=url,
                company=company or ld_company,
                title=title or (jp.get("title") or "").strip() or p.title.strip(),
                location_raw=location or ld_location,
                description_text=text
                or html_to_text(markup, keep_if_all_hidden=False)
                or html_to_text(markup),
                posted_at=jp.get("datePosted"),
            ), "json-ld"
    # The whole-page floor (keep everything when all of it looks hidden) comes last, after
    # the meta description and the page data have had their turn: otherwise a page built
    # in the browser stores its hidden block instead of its meta description (HIR-1181).
    body_text = html_to_text(markup, keep_if_all_hidden=False)
    text, how = body_text, "page-text"
    if len(p.meta_description) > len(text):
        text, how = p.meta_description, "meta-description"
    bolt = _is_bolt_position_url(url)
    if bolt:
        payload_text = _next_payload_html(markup)
        if payload_text:
            text, how = payload_text, "page-data"
    if not text:
        text, how = html_to_text(markup), "page-text"
    page_company = page_location = None
    if personio:
        page_company, page_location = _personio_fields(markup)
    if not (location or page_location):
        page_location = location_from_text(body_text)
        if page_location and notes is not None:
            notes.append(f"location read from the page's location line: {page_location!r}")
    if not (location or page_location) and bolt:
        page_location = _bolt_location(p)
        if page_location and notes is not None:
            notes.append(f"location read from the page's location field: {page_location!r}")
    page_title = _JOB_DETAILS_SUFFIX_RE.sub("", p.title.strip())
    if not (company or page_company):
        page_company, rule = company_from_page(url, p)
        if page_company:
            if rule == "title tail":
                page_title, _ = split_title_tail(page_title)
            if personio:
                page_company = _strip_career_slogan(page_company)
            if notes is not None:
                notes.append(f"company read from the page's {rule}: {page_company!r}")
    resolved_title, heading_idx = _title_from_headings(page_title, p.headings)
    if not title and resolved_title != page_title:
        page_title = resolved_title
        if notes is not None:
            notes.append(f"title read from the page's heading: {page_title!r}")
    if not (location or page_location):
        page_location, loc_source = _heading_location(p, heading_idx)
        if page_location and notes is not None:
            notes.append(f"location read from the page's {loc_source}: {page_location!r}")
    return Posting(
        source="url",
        source_job_id="",
        url=url,
        company=company or page_company,
        title=title or page_title,
        location_raw=location or page_location,
        description_text=text,
    ), how


def workable_api_url(url: str) -> str | None:
    """A Workable job link (`apply.workable.com/<account>/j/<shortcode>` or
    `apply.workable.com/<account>/jobs/view/<shortcode>`) → the public API
    address that returns that posting as JSON. Anything else → None."""
    u = urllib.parse.urlsplit(url.strip())
    if (u.hostname or "").lower() != _WORKABLE_HOST:
        return None
    m = _WORKABLE_PATH_RE.match(u.path)
    return (
        f"https://{_WORKABLE_HOST}/api/v2/accounts/{m['account']}/jobs/{m['code']}" if m else None
    )


def _workable_place(loc) -> str | None:
    """{"city": "Berlin", "region": "Berlin", "country": "Germany"} → "Berlin, Germany"."""
    if not isinstance(loc, dict):
        return None
    parts = [
        p.strip()
        for p in (loc.get("city"), loc.get("region"), loc.get("country"))
        if isinstance(p, str) and p.strip()
    ]
    return ", ".join(dict.fromkeys(parts)) or None


def posting_from_workable(
    url: str,
    payload: dict,
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
) -> Posting:
    """Build a Posting from Workable's public job API (HIR-268). Pure.

    Workable builds its job page in the browser, so the fetched page holds only a
    truncated meta description. The API holds the whole posting: the title, every
    location ("; "-joined, plus "Remote" for a remote posting), and the text in the three
    sections the page shows under these same headings. It does not name the company, so
    that is passed in — the caller reads it off the page. `title`/`location` override.

    Raises ValueError when the payload has no title or no text, so the caller can fall
    back to the page.
    """
    sections = [payload.get("description") or ""]
    sections += [
        f"<h3>{heading}</h3>{payload[key]}"
        for heading, key in (("Requirements", "requirements"), ("Benefits", "benefits"))
        if payload.get(key)
    ]
    text = html_to_text("".join(sections))
    api_title = (payload.get("title") or "").strip()
    if not text or not (title or api_title):
        raise ValueError("Workable API returned no title or no text")
    places = [_workable_place(loc) for loc in payload.get("locations") or [payload.get("location")]]
    places.append("Remote" if payload.get("remote") is True else None)
    return Posting(
        source="url",
        source_job_id="",
        url=url,
        company=company,
        title=title or api_title,
        location_raw=location or "; ".join(dict.fromkeys(p for p in places if p)) or None,
        description_text=text,
        posted_at=payload.get("published"),
    )


def smartrecruiters_api_url(url: str) -> str | None:
    """A SmartRecruiters job link (`jobs.smartrecruiters.com/<company>/<id>-...`) →
    the public posting API URL that returns full metadata and location as JSON.
    Anything else → None (HIR-1302)."""
    u = urllib.parse.urlsplit(url.strip())
    if not _SMARTRECRUITERS_HOST_RE.match((u.hostname or "").lower()):
        return None
    m = _SMARTRECRUITERS_PATH_RE.match(u.path)
    if not m:
        return None
    return f"https://api.smartrecruiters.com/v1/companies/{m['company']}/postings/{m['id']}"


def posting_from_smartrecruiters(
    url: str,
    payload: dict,
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
) -> Posting:
    """Build a Posting from SmartRecruiters' public posting API (HIR-1302). Pure.

    SmartRecruiters pages often omit structured location from extracted page text,
    leaving `app check` to read `location=None` and flag valid Berlin/Munich roles as
    dropped. Raises ValueError when the payload has no title or no text so the caller
    falls back to the page.
    """
    sections_dict = (payload.get("jobAd") or {}).get("sections") or {}
    parts = [
        sections_dict[k].get("text") or ""
        for k in (
            "companyDescription",
            "jobDescription",
            "qualifications",
            "additionalInformation",
        )
        if isinstance(sections_dict.get(k), dict) and sections_dict[k].get("text")
    ]
    text = html_to_text("".join(parts))
    api_title = (payload.get("name") or "").strip()
    if not text or not (title or api_title):
        raise ValueError("SmartRecruiters API returned no title or no text")
    loc = payload.get("location") if isinstance(payload.get("location"), dict) else {}
    full_loc = (loc.get("fullLocation") or "").strip()
    if not full_loc:
        city = (loc.get("city") or "").strip()
        country = (loc.get("country") or "").strip().upper()
        full_loc = ", ".join(p for p in (city, country) if p)
    places = [p for p in (full_loc, "Remote" if loc.get("remote") is True else None) if p]
    api_company = ((payload.get("company") or {}).get("name") or "").strip() or None
    return Posting(
        source="url",
        source_job_id="",
        url=url,
        company=company or api_company,
        title=title or api_title,
        location_raw=location or "; ".join(dict.fromkeys(places)) or None,
        description_text=text,
        posted_at=payload.get("releasedDate"),
    )


def workday_api_url(url: str) -> str | None:
    """A Workday job link (`<tenant>.wdN.myworkdayjobs.com/<site>/job/...`) → the public API
    address that returns that posting as JSON. Anything else → None."""
    u = urllib.parse.urlsplit(url.strip())
    host = (u.hostname or "").lower()
    h, m = _WORKDAY_HOST_RE.match(host), _WORKDAY_PATH_RE.match(u.path)
    return f"https://{host}/wday/cxs/{h['tenant']}/{m['site']}/job/{m['job']}" if h and m else None


def posting_from_workday(
    url: str,
    payload: dict,
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
) -> Posting:
    """Build a Posting from Workday's public job API (HIR-329). Pure.

    The API holds the title, the posting text and every location the job is posted for:
    one `location` plus `additionalLocations`, joined with "; " so a job in New York and
    Berlin counts under both. The company is the hiring organization the API names, else
    the tenant in the address (`digitalturbine`). `company`/`title`/`location` override.

    Raises ValueError when the payload has no title or no text, so the caller can fall
    back to the page.
    """
    info = payload.get("jobPostingInfo") if isinstance(payload, dict) else None
    if not isinstance(info, dict):
        raise ValueError("Workday API returned no job")
    text = html_to_text(info.get("jobDescription") or "")
    api_title = (info.get("title") or "").strip()
    if not text or not (title or api_title):
        raise ValueError("Workday API returned no title or no text")
    places = [info.get("location"), *(info.get("additionalLocations") or [])]
    places = [p.strip() for p in places if isinstance(p, str) and p.strip()]
    org = payload.get("hiringOrganization")
    org_name = (org.get("name") or "").strip() if isinstance(org, dict) else ""
    tenant = _WORKDAY_HOST_RE.match((urllib.parse.urlsplit(url.strip()).hostname or "").lower())
    return Posting(
        source="url",
        source_job_id="",
        url=url,
        company=company or org_name or (tenant["tenant"] if tenant else None),
        title=title or api_title,
        location_raw=location or "; ".join(dict.fromkeys(places)) or None,
        description_text=text,
        posted_at=info.get("startDate"),
    )


def fetch_patiently(url: str, fetch=fetch_text, sleep=time.sleep, waits=RETRY_WAITS) -> str:
    """`fetch(url)`, tried again after a wait each time the site answers 429 Too Many
    Requests (HIR-329); the last 429 is raised. Any other error is raised at once."""
    for wait in waits:
        try:
            return fetch(url)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            asked = (e.headers.get("Retry-After") or "").strip() if e.headers else ""
            sleep(min(int(asked), MAX_RETRY_WAIT) if asked.isdigit() else wait)
    return fetch(url)


def containment(stored: str, page: str) -> float:
    """Share of `stored`'s shingles present in `page`. 1.0 = the whole stored JD is on the page."""
    a = dedup.shingles(stored)
    if not a:
        return 0.0
    return len(a & dedup.shingles(page)) / len(a)


@dataclass(frozen=True)
class TextMatch:
    job_id: int
    title: str
    score: float


def best_text_match(
    conn: sqlite3.Connection,
    company: str | None,
    page_text: str,
    threshold: float = CONTAINMENT_THRESHOLD,
    url: str | None = None,
) -> TextMatch | None:
    # Stored jobs carry the employer name `ingest_one` resolved through `employer.employer_of`
    # ("via Jobot" for an unnamed-client recruiter, "KPMG" for a recruiter whose posting names
    # its client, HIR-602). Match against the resolved name, and also keep the raw key so a
    # stored job not yet renamed still matches.
    resolved = employer.employer_of(company, page_text, url)
    keys = {k for name in (resolved, company) if (k := dedup.company_key(name))}
    if not keys:
        return None
    best = None
    # A copy retired into another job (HIR-591) has no page any more; never answer with it.
    for r in conn.execute(
        "SELECT id, company, title, description_text FROM job"
        " WHERE company IS NOT NULL AND duplicate_of IS NULL"
    ):
        if dedup.company_key(r["company"]) not in keys:
            continue
        s = containment(r["description_text"], page_text)
        if s >= threshold and (best is None or s > best.score):
            best = TextMatch(r["id"], r["title"], s)
    return best


def sources_of(conn: sqlite3.Connection, job_id: int) -> list[str]:
    return [
        r["source"]
        for r in conn.execute(
            "SELECT source FROM job_source WHERE job_id=? ORDER BY first_seen", (job_id,)
        )
    ]


def polled_boards(feeds: list[dict]) -> set[tuple[str, str]]:
    """Every board in config/feeds.json as (source, token), the token lowercased: a link's
    spelling ("Clera") and the list's ("clera") name one board, as discover and
    boards_to_add already compare them (HIR-989)."""
    return {(f["type"], f["token"].lower()) for f in feeds if f.get("token")}


def is_polled(ref: AtsRef, feeds: list[dict]) -> bool:
    """Pure: whether the board a link names is in config/feeds.json, ignoring capitals."""
    return ref.token is not None and (ref.source, ref.token.lower()) in polled_boards(feeds)


DROPPED_UNREADABLE = (
    "the posting was already dropped as unreadable (its text read blank twice), "
    "so the collector passes over the feed's copy"
)


def _why_stopped(stop: str, posting: Posting) -> str:
    """One clause for one of the collector's checks (a name from `ingest.stops`). Pure.
    Wording only: a miss is filed by the check's name (`Stop.name`), never by this text."""
    if stop == ingest.SKIPPED_TITLE:
        return (
            f"title {posting.title!r} fails the title filter (needs an AI/ML term and a role term)"
        )
    if stop == ingest.SKIPPED_CITY:
        city = city_of(posting.location_raw)
        return (
            f"location {posting.location_raw!r} maps to {city}, which is tracked but not active "
            f"(active: {', '.join(ACTIVE_CITIES)})"
            if city
            else f"location {posting.location_raw!r} is neither a tracked city nor EU-remote "
            f"(remote tied to a non-EU country, or no remote signal)"
        )
    if stop == ingest.SKIPPED_COMPANY:
        return (
            f"company {posting.company!r} is blank or not a usable name "
            f"(a posting is never stored without a company)"
        )
    if stop == ingest.SKIPPED_AGENCY:
        return (
            f"company {posting.company!r} reads as a recruitment agency or job portal "
            f"({ingest.agency_name_word(posting.company)!r}), which the country-wide sources screen out"
        )
    if stop == ingest.SKIPPED_UNREADABLE:
        return DROPPED_UNREADABLE
    if stop == ingest.SKIPPED_BLOCKED:
        if site := ingest.blocked_site(posting.url, posting.description_text):
            return f"it links to {site}, a site known to publish fake postings"
        if site := ingest.dropped_snippet_site(posting.url):
            return f"it links to {site}, a snippet-only aggregator we no longer collect (HIR-667)"
        return (
            f"it hires a stand-in for someone's job interview "
            f"({ingest.interview_stand_in(posting.company, posting.description_text)}), not a job"
        )
    if stop == ingest.SKIPPED_TRACK_PLACE:
        track = ingest.family_of(posting.title)
        return (
            f"title {posting.title!r} is the {track} track, which is collected only in "
            f"{', '.join(scope.track_places(track) or ())}"
        )
    if stop == ingest.SKIPPED_SALES:
        return "its text says the role carries a sales quota: a sales job, outside what the charts measure"
    # A check added to the collector since: reported under its own name until it gets a
    # sentence here, never passed over in silence (HIR-427).
    return f"the collector's check {stop!r} stops it"


# What a check that found nothing in the database worked out, as data (HIR-428). Every
# such check ends in exactly one of these; the reason it is filed under (`filed`) and the
# sentence a person reads (`_sentence`) are both written from it, so neither is read back
# out of the other.
OFF_BOARD, EMBED, BOARD_NOT_COLLECTED, BOARD_DROPPED_IT, WOULD_BE_DROPPED, NOTHING_STOPS_IT = (
    "off_board",  # not a page on a careers system we read: no feed can reach it
    "embed",  # a Greenhouse job embedded on a company page that names no board
    "board_not_collected",  # the board is not one we collect
    "board_dropped_it",  # the board is collected and no longer lists the job
    "would_be_dropped",  # the board is collected and the collector would drop the job
    "nothing_stops_it",
)  # the board is collected and nothing stops the job
OUTCOMES = (
    OFF_BOARD,
    EMBED,
    BOARD_NOT_COLLECTED,
    BOARD_DROPPED_IT,
    WOULD_BE_DROPPED,
    NOTHING_STOPS_IT,
)


@dataclass(frozen=True)
class Stop:
    name: str  # the collector's name for the check (ingest.SKIPPED_*); "" when unknown
    clause: str  # the same check in words, for a person


@dataclass(frozen=True)
class Diagnosis:
    outcome: str  # one of OUTCOMES
    board: str = ""  # "source:token", when the link names its board
    stops: tuple[Stop, ...] = ()  # the collector's checks that would drop the posting
    sentence: str = ""  # for a person; nothing reads it back

    @property
    def clauses(self) -> list[str]:
        return [s.clause for s in self.stops]


def _sentence(outcome: str, ref: AtsRef | None, posting: Posting, clauses: list[str]) -> str:
    """The one sentence a person reads for a miss, phrased as what to do about it. Pure.
    Free to reword: the reason a miss is filed under does not depend on it."""
    why = "; ".join(clauses)
    if outcome == OFF_BOARD:
        base = "not a hosted ATS page — no feed can reach it; --add stores it as source=url"
        return base + ("; it would also be dropped: " + why if clauses else "")
    if outcome == EMBED:
        return (
            f"{ref.source} job {ref.job_id} via an embed URL — board token unknown "
            f"(the page carries no Greenhouse embed script); re-run with the "
            f"boards.greenhouse.io link to check the board"
        )
    board = f"board {ref.source}:{ref.token}"
    if outcome == BOARD_NOT_COLLECTED:
        hint = json.dumps(
            {
                "type": ref.source,
                "enabled": True,
                "token": ref.token,
                "company": posting.company or "",
            }
        )
        # Say the drop here too (HIR-325): adding the board alone would not bring this
        # posting in, and a first check that only says "add the board" hides that.
        dropped = (
            ", and the posting would be dropped even with the board collected: " + why
            if clauses
            else ""
        )
        return f"{board} is not in config/feeds.json{dropped} — add {hint}"
    if outcome == BOARD_DROPPED_IT:
        return f"{board} is polled but no longer lists job {ref.job_id} (closed or re-posted under a new id)"
    if outcome == WOULD_BE_DROPPED:
        return f"{board} is polled; ingest would drop it: " + why
    return (
        f"{board} is polled and the posting passes both filters — "
        f"either posted since the last poll (run `poll`) or a feed bug; job id {ref.job_id}"
    )


def diagnose_miss(
    posting: Posting,
    ref: AtsRef | None,
    feeds: list[dict],
    board_had_it: bool | None,
    dropped: bool = False,
) -> Diagnosis:
    """Why no feed stored this posting, as data plus the sentence written from it. Pure.

    Which checks would stop it is the collector's own answer (`ingest.stops`), never a copy
    kept here. `dropped` is the one check that reads the database (`ingest.was_dropped`),
    looked up by the caller."""
    # A board need not name the company on each posting (Lever and Ashby never do): the
    # collector gets the name from the board's entry in config/feeds.json. So for a link
    # that names its board, a company the collector could not use is filled from the board
    # token, as `check_url` does for a posting it read off the board.
    asked = posting
    if ref is not None and ref.token and not dedup.company_key(posting.company):
        asked = replace(posting, company=ref.token)
    names = list(ingest.stops(asked)) + ([ingest.SKIPPED_UNREADABLE] if dropped else [])
    stops = tuple(Stop(name, _why_stopped(name, asked)) for name in names)
    board = f"{ref.source}:{ref.token}" if ref is not None and ref.token is not None else ""
    if ref is None:
        outcome = OFF_BOARD
    elif ref.token is None:
        outcome, stops = EMBED, ()
    elif not is_polled(ref, feeds):
        outcome = BOARD_NOT_COLLECTED
    elif board_had_it is False:
        outcome, stops = BOARD_DROPPED_IT, ()
    else:
        outcome = WOULD_BE_DROPPED if stops else NOTHING_STOPS_IT
    return Diagnosis(
        outcome, board, stops, _sentence(outcome, ref, posting, [s.clause for s in stops])
    )


def diagnose(
    posting: Posting,
    ref: AtsRef | None,
    feeds: list[dict],
    board_had_it: bool | None,
    dropped: bool = False,
) -> str:
    """`diagnose_miss`'s sentence alone: why no feed stored this posting. Pure."""
    return diagnose_miss(posting, ref, feeds, board_had_it, dropped).sentence


def board_not_added(ref: AtsRef | None, feeds: list[dict]) -> tuple[str, str] | None:
    """Pure: the board `diagnose` reports as "not in config/feeds.json", as (source, token),
    or None. The structured form of that sentence, so nothing has to read the board back
    out of prose (HIR-324)."""
    if ref is None or ref.token is None or is_polled(ref, feeds):
        return None
    return ref.source, ref.token


@dataclass
class CheckResult:
    url: str
    verdict: str  # 'found' | 'not_found'
    how: str  # 'ats id' | 'text 0.93' | 'url' | ''
    job_id: int | None = None
    job_title: str | None = None
    sources: list[str] = field(default_factory=list)
    diagnosis: str = ""
    posting: Posting | None = None  # resolved posting, for --add
    notes: list[str] = field(default_factory=list)
    missing_board: tuple[str, str] | None = (
        None  # (source, token) when the miss is "board not in feeds.json"
    )
    miss: Diagnosis | None = None  # what a not-found check worked out; `diagnosis` is its sentence
    can_refresh: bool = False  # True when a URL match has fuller text on the page than stored
    placeless_job_id: int | None = None  # matched job with 0 job_place rows (HIR-1303)

    def line(self) -> str:
        if self.verdict == "found":
            via = ", ".join(self.sources) or "?"
            return f"found: job {self.job_id} {self.job_title!r} ({self.how}; via {via})"
        return f"not found: {self.diagnosis}"


def _job_by_url(
    conn: sqlite3.Connection,
    url: str,
    company: str | None = None,
    title: str | None = None,
) -> sqlite3.Row | None:
    """Find an active (non-retired) job already stored with this URL (ignoring a trailing
    slash difference) whose company and title agree with the posting when known (HIR-1182)."""
    u = url.strip()
    if not u:
        return None
    alt = u.rstrip("/") if u.endswith("/") else u + "/"
    ck = dedup.company_key(company)
    tk = dedup.title_key(title or "")
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, j.description_text FROM job_source s"
        " JOIN job j ON j.id = s.job_id"
        f" WHERE s.url IN (?, ?) AND {live_job_clause('j')}"
        " ORDER BY s.id",
        (u, alt),
    ).fetchall()
    for r in rows:
        if ck and dedup.company_key(r["company"]) != ck:
            continue
        if tk and dedup.title_key(r["title"] or "") != tk:
            continue
        return r
    return None


def _fetch_board_posting(ref: AtsRef, fetch_board) -> Posting | None:
    for p in fetch_board(ref.source, ref.token):
        if p.source_job_id == ref.job_id:
            return p
    return None


def default_fetch_board(source: str, token: str) -> list[Posting]:
    """Fetch a company board by its token, through the source registry. Only a board can be
    reached from a token alone, so anything else is a KeyError, as it always was."""
    if source not in registry.BOARD_SOURCES:
        raise KeyError(source)
    return registry.fetch({"type": source, "token": token})


def check_url(
    conn: sqlite3.Connection,
    url: str,
    feeds: list[dict],
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
    fetch_page=fetch_patiently,
    fetch_board=default_fetch_board,
) -> CheckResult:
    """The whole check. Reads the DB, never writes it."""
    ref = parse_ats_url(url)
    result = CheckResult(url=url, verdict="not_found", how="")

    # 1. Exact: the feed's own id for this job.
    if ref is not None:
        row = conn.execute(
            "SELECT job_id FROM job_source WHERE source=? AND source_job_id=?",
            (ref.source, ref.job_id),
        ).fetchone()
        if row:
            return _found(conn, result, row["job_id"], "ats id")

    # 1b. An embed URL names the job but not the board; the page it points at may carry
    # Greenhouse's own embed script, which does. Fetch it once and reuse it below either way.
    markup: str | None = None
    if ref is not None and ref.token is None:
        markup = fetch_page(url)
        resolved = token_from_embed(markup)
        if resolved:
            ref = AtsRef(ref.source, resolved, ref.job_id)
            result.notes.append(f"board token {resolved!r} read from the embed script")
        else:
            result.notes.append(
                "page carries no Greenhouse embed script — board token still unknown"
            )

    # 2. Resolve the posting text: from the board API when we know the board, else the page.
    posting: Posting | None = None
    board_had_it: bool | None = None
    if ref is not None and ref.token is not None:
        try:
            posting = _fetch_board_posting(ref, fetch_board)
            board_had_it = posting is not None
        except Exception as e:  # board unreachable → fall back to the page itself
            result.notes.append(f"board fetch failed: {type(e).__name__}: {str(e)[:120]}")
    # A Workday page answers the checker with 429; Workday's own API answers and names
    # every location, so it is asked first and the page only if it fails (HIR-329).
    workday_api = workday_api_url(url) if posting is None else None
    if workday_api:
        try:
            posting = posting_from_workday(
                url, json.loads(fetch_page(workday_api)), company, title, location
            )
            result.notes.append("read posting from the Workday API")
        except Exception as e:  # API unreachable or empty → read the page instead
            result.notes.append(f"Workday API read failed: {type(e).__name__}: {str(e)[:120]}")
    # SmartRecruiters pages often omit structured location from extracted text; read the
    # public posting API first and fall back to the page on error (HIR-1302).
    sr_api = smartrecruiters_api_url(url) if posting is None else None
    if sr_api:
        try:
            posting = posting_from_smartrecruiters(
                url, json.loads(fetch_page(sr_api)), company, title, location
            )
            result.notes.append("read posting from the SmartRecruiters API")
        except Exception as e:  # API unreachable or empty → read the page instead
            result.notes.append(
                f"SmartRecruiters API read failed: {type(e).__name__}: {str(e)[:120]}"
            )
    if posting is not None and ref is None:
        pass  # read from the Workday or SmartRecruiters API, nothing to add
    elif posting is None:
        posting, how = posting_from_html(
            url,
            markup if markup is not None else fetch_page(url),
            company,
            title,
            location,
            notes=result.notes,
        )
        # A Workable page is built in the browser, so the page gave the company (its title
        # tail) and little else; the title, location and text come from Workable's API.
        api_url = workable_api_url(url)
        if api_url:
            try:
                posting = posting_from_workable(
                    url, json.loads(fetch_page(api_url)), posting.company, title, location
                )
                how = "the Workable API"
            except Exception as e:  # API unreachable or empty → keep what the page gave
                result.notes.append(f"Workable API read failed: {type(e).__name__}: {str(e)[:120]}")
        result.notes.append(f"read posting from {how}")
    else:
        # Lever and Ashby boards don't name the company; the board token is its slug
        # ("almedia" ↔ "Almedia GmbH" under company_key), so use it unless told otherwise.
        fallback = company or posting.company or ref.token
        if fallback != posting.company or title or location:
            posting = Posting(
                posting.source,
                posting.source_job_id,
                posting.url,
                fallback,
                title or posting.title,
                location or posting.location_raw,
                posting.description_text,
                posting.posted_at,
            )
            if not company and fallback == ref.token:
                result.notes.append(f"company taken from board token: {ref.token!r}")
    result.posting = posting

    # 3. Same company, stored under another source?
    m = best_text_match(conn, posting.company, posting.description_text, url=posting.url or url)
    if not m and not company and posting.company and (tenant := _personio_tenant(url)):
        # A Personio page whose company/headline is an arbitrary slogan may still match a
        # stored job via its tenant subdomain ("init-ag" <-> "]init[ AG") when the stored
        # posting text appears on the page (HIR-725).
        m = best_text_match(conn, tenant, posting.description_text, url=posting.url or url)
    if m:
        return _found(conn, result, m.job_id, f"text {m.score:.2f}")
    # 3b. Same URL already stored (e.g. a Bolt job stored earlier with menu text before
    # page-data reading, so containment against the new full description is low, HIR-1182).
    if row := _job_by_url(conn, url, posting.company, posting.title):
        result.can_refresh = len(posting.description_text) > len(row["description_text"] or "")
        return _found(conn, result, row["id"], "url")
    if not dedup.company_key(posting.company):
        result.notes.append("company unknown — pass --company to enable the text match")

    result.miss = diagnose_miss(posting, ref, feeds, board_had_it, _dropped(conn, ref))
    result.diagnosis = result.miss.sentence
    result.missing_board = board_not_added(ref, feeds)
    return result


def check_posting(
    conn: sqlite3.Connection, url: str, posting: Posting, feeds: list[dict]
) -> CheckResult:
    """The check for a posting a person supplied the text of (pasted, or read off a
    screenshot) together with its link (HIR-324): the same lookup and the same diagnosis as
    `check_url`, with nothing fetched. The text is already here, and the link is often one
    no fetch can read, which is why it was pasted. Reads the DB, never writes it."""
    ref = parse_ats_url(url)
    result = CheckResult(url=url, verdict="not_found", how="", posting=posting)
    if ref is not None:
        row = conn.execute(
            "SELECT job_id FROM job_source WHERE source=? AND source_job_id=?",
            (ref.source, ref.job_id),
        ).fetchone()
        if row:
            return _found(conn, result, row["job_id"], "ats id")
    m = best_text_match(conn, posting.company, posting.description_text, url=posting.url or url)
    if m:
        return _found(conn, result, m.job_id, f"text {m.score:.2f}")
    result.miss = diagnose_miss(posting, ref, feeds, None, _dropped(conn, ref))
    result.diagnosis = result.miss.sentence
    result.missing_board = board_not_added(ref, feeds)
    return result


def _dropped(conn: sqlite3.Connection, ref: AtsRef | None) -> bool:
    """Was the job this link names dropped as unreadable? Asked only after the lookup by
    the feed's own id found nothing, which is the order the collector asks in."""
    return ref is not None and ingest.was_dropped(conn, ref.source, ref.job_id)


def _found(conn, result: CheckResult, job_id: int, how: str) -> CheckResult:
    title = conn.execute("SELECT title FROM job WHERE id=?", (job_id,)).fetchone()["title"]
    sources = sources_of(conn, job_id)
    has_place = (
        conn.execute("SELECT 1 FROM job_place WHERE job_id=? LIMIT 1", (job_id,)).fetchone()
        is not None
    )
    if not has_place:
        # HIR-1303: a job with no job_place row is hidden from the dashboard and MCP.
        # Keep job_id=None so url_check stays invariant-clean (check_contradicts_itself),
        # preserve placeless_job_id so check --add won't duplicate it, and set result.miss
        # so miss_fields() records a clean reason_detail instead of "unrecognised".
        via = ", ".join(sources) or "?"
        msg = (
            f"stored as job {job_id} {title!r} ({how}; via {via}),"
            " but has no place — invisible on the dashboard"
        )
        result.verdict = "not_found"
        result.how = how
        result.job_id = None
        result.placeless_job_id = job_id
        result.job_title = title
        result.sources = sources
        result.diagnosis = msg
        result.miss = Diagnosis("stored_placeless", sentence=msg)
        return result
    result.verdict, result.how, result.job_id = "found", how, job_id
    result.job_title = title
    result.sources = sources
    return result


def feed_had_it(result: CheckResult) -> bool:
    """Pure: the check found the posting and at least one feed had stored it."""
    return result.verdict == "found" and any(s not in MANUAL_SOURCES for s in result.sources)


# --- why a checked posting was missed (HIR-290) -------------------------------------------
#
# Every check is filed under one reason from this fixed list, by rule, from what the check
# already worked out — never written freely. Order is the order reports print them in.
(
    NOT_IN_SOURCES,
    TITLE_FILTER,
    LOCATION_FILTER,
    UNREADABLE_SYSTEM,
    LINKEDIN_ONLY,
    ALREADY_HAD,
    OTHER,
) = (
    "not_in_sources",
    "title_filter",
    "location_filter",
    "unreadable_system",
    "linkedin_only",
    "already_had",
    "other",
)
MISS_REASONS = (
    NOT_IN_SOURCES,
    TITLE_FILTER,
    LOCATION_FILTER,
    UNREADABLE_SYSTEM,
    LINKEDIN_ONLY,
    ALREADY_HAD,
    OTHER,
)
REASON_TEXT = {
    NOT_IN_SOURCES: "company was not in our sources",
    TITLE_FILTER: "company was in our sources, but the title filter dropped the job",
    LOCATION_FILTER: "company was in our sources, but the location was read wrong or not at all",
    UNREADABLE_SYSTEM: "the careers system is one we cannot read yet",
    LINKEDIN_ONLY: "the job only exists on LinkedIn",
    ALREADY_HAD: "the job was already in the poll (not a miss)",
    OTHER: "other",
}

# Careers systems a company hosts its jobs on that no adapter polls yet, by hostname.
# A system that gets a reader leaves this list: tests/test_sources_registry.py fails if a
# name or a domain here is also a board in the registry.
_UNREAD_SYSTEMS = (
    ("personio", re.compile(r"(?:^|\.)jobs\.personio\.(?:com|de)$")),
    ("workable", re.compile(r"(?:^|\.)workable\.com$")),
    ("recruitee", re.compile(r"(?:^|\.)recruitee\.com$")),
    ("smartrecruiters", re.compile(r"(?:^|\.)smartrecruiters\.com$")),
    ("workday", re.compile(r"(?:^|\.)myworkdayjobs\.com$")),
    ("peopleforce", re.compile(r"(?:^|\.)peopleforce\.io$")),
    ("kenjo", re.compile(r"(?:^|\.)kenjo\.io$")),
    ("gem", re.compile(r"(?:^|\.)gem\.com$")),
    ("teamtailor", re.compile(r"(?:^|\.)teamtailor\.com$")),
    ("softgarden", re.compile(r"(?:^|\.)softgarden\.(?:io|de)$")),
)
# Job boards and recruiters: the posting is someone else's copy, not the employer's page.
_JOB_BOARD_HOST_RE = re.compile(
    r"(?:^|\.)(?:get-in-it\.de|arbeitnow\.[a-z.]+|all-european-careers\.com|michaelpage\.[a-z.]+"
    r"|thryvetalent\.com|stepstone\.[a-z.]+|indeed\.[a-z.]+|glassdoor\.[a-z.]+|xing\.com"
    r"|jobgether\.com|joinrs\.com)$"
)
# The systems an adapter reads, with the domain each lives on: the registry's boards, so a
# new board system counts as "one we read" the moment it is added there (HIR-313).
_SUPPORTED_HOSTS = tuple(registry.BOARD_DOMAINS.items())
JOB_BOARD, OWN_SITE = "job board", "own site"


def careers_system(url: str) -> str:
    """Pure: which careers system a checked URL is on — an adapter's name (greenhouse, …),
    a system we don't read yet (personio, workday, …), "linkedin", "job board", or
    "own site" for a company's own careers pages."""
    ref = parse_ats_url(url)
    if ref is not None:
        return ref.source
    host = (urllib.parse.urlsplit(url.strip()).hostname or "").lower()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "linkedin"
    for name, pat in _UNREAD_SYSTEMS:
        if pat.search(host):
            return name
    for name, domain in _SUPPORTED_HOSTS:
        if host == domain or host.endswith("." + domain):
            return name
    return JOB_BOARD if _JOB_BOARD_HOST_RE.search(host) else OWN_SITE


def filed(url: str, d: Diagnosis) -> tuple[str, str]:
    """Pure: (reason, detail) for one check that found nothing, from what it worked out.
    The one copy of the rules: a new check comes here with `diagnose_miss`'s data, an old
    log entry with what `_read_sentence` recovered from its sentence.

    The detail names what a fix ticket needs: the board for a missing source, the filter
    and the field it read for a dropped job, the system or host for one we cannot read."""
    also = "; ".join(d.clauses)
    if d.outcome == BOARD_NOT_COLLECTED:
        return NOT_IN_SOURCES, f"board {d.board}" + (
            f"; would also be dropped: {also}" if also else ""
        )
    if d.outcome == BOARD_DROPPED_IT:
        return OTHER, f"closed or re-posted under a new id on board {d.board}"
    if d.outcome == WOULD_BE_DROPPED:
        title = [s.clause for s in d.stops if s.name == ingest.SKIPPED_TITLE]
        if title:
            return TITLE_FILTER, "; ".join(
                title + [s.clause for s in d.stops if s.name != ingest.SKIPPED_TITLE]
            )
        if any(s.name == ingest.SKIPPED_CITY for s in d.stops):
            return LOCATION_FILTER, also
        # Stopped by a check that is neither the title nor the location (no usable company,
        # an agency, dropped as unreadable). Before HIR-427 the link checker did not know
        # these checks and such a miss read "passes both filters", which is filed as OTHER;
        # it stays there, with what really stopped it.
        return (
            OTHER,
            f"board {d.board} is polled and the collector drops the job on purpose: {also}",
        )
    if d.outcome == NOTHING_STOPS_IT:
        return (
            OTHER,
            f"board {d.board} is polled and the job passes both filters: posted since the last poll, or a feed bug",
        )
    if d.outcome == EMBED:
        return OTHER, "a Greenhouse link embedded on a company page that does not name the board"
    if d.outcome == "stored_placeless":
        return OTHER, d.sentence
    system = careers_system(url)
    host = urllib.parse.urlsplit(url.strip()).hostname or ""
    if system == "linkedin":
        return LINKEDIN_ONLY, ""
    if system == JOB_BOARD:
        return OTHER, f"posted on a job board or recruiter site ({host})"
    if system in dict(_SUPPORTED_HOSTS):
        # A link on a system we poll, in a form the checker could not read as one job
        # (a company page, or a link format it did not know when it was checked).
        return UNREADABLE_SYSTEM, f"a {system} link the checker could not read as one job ({host})"
    where = host if system == OWN_SITE else system
    return UNREADABLE_SYSTEM, where + (f"; would also be dropped: {also}" if also else "")


# --- checks logged before reasons were stored: all they hold is their sentence -----------
#
# The only place a sentence is read back. It reads the wording the sentences had when those
# checks were logged, which is frozen in the log: rewording `_sentence` today changes
# nothing here, and must not be followed by an edit here.
_BOARD_RE = re.compile(r"^board (?P<board>\S+) ")
_ALSO_DROPPED = re.compile(r"would be dropped even with the board collected: (.*) — add \{")


def _old_stops(clauses: str) -> tuple[Stop, ...]:
    """The clauses of an old sentence, each under the check its first word names."""
    names = {"title": ingest.SKIPPED_TITLE, "location": ingest.SKIPPED_CITY}
    return tuple(Stop(names.get(c.split(" ", 1)[0], ""), c) for c in clauses.split("; "))


def _read_sentence(d: str) -> Diagnosis | None:
    """Pure: what an old check's sentence says it worked out, or None when it is not one
    of the sentences the checker wrote."""
    m = _BOARD_RE.match(d)
    board = m["board"] if m else ""
    if board and "is not in config/feeds.json" in d:
        dropped = _ALSO_DROPPED.search(d)
        return Diagnosis(BOARD_NOT_COLLECTED, board, _old_stops(dropped[1]) if dropped else ())
    if board and "no longer lists job" in d:
        return Diagnosis(BOARD_DROPPED_IT, board)
    if board and "ingest would drop it: " in d:
        return Diagnosis(
            WOULD_BE_DROPPED, board, _old_stops(d.split("ingest would drop it: ", 1)[1])
        )
    if board and "passes both filters" in d:
        return Diagnosis(NOTHING_STOPS_IT, board)
    if "via an embed URL" in d:
        return Diagnosis(EMBED)
    if d.startswith("not a hosted ATS page"):
        dropped = (
            d.split("it would also be dropped: ", 1)[1] if "would also be dropped" in d else ""
        )
        return Diagnosis(OFF_BOARD, "", _old_stops(dropped) if dropped else ())
    return None


def miss_reason(url: str, verdict: str, had_it: bool, diagnosis: str | None) -> tuple[str, str]:
    """Pure: (reason, detail) for one check from what an old log entry holds: its verdict
    and `diagnosis`, the sentence it printed. A check made today is filed from its data
    (`miss_fields`), not through here, unless it found the job."""
    if verdict == "found":
        if had_it:
            return ALREADY_HAD, ""
        # Added by hand before this check and no feed has it since: still a miss, filed by
        # where the link points, as a first check of it would have been.
        ref = parse_ats_url(url)
        if ref is not None and ref.token:
            return (
                NOT_IN_SOURCES,
                f"board {ref.source}:{ref.token} (job was added by hand before this check)",
            )
        return filed(url, Diagnosis(OFF_BOARD))
    read = _read_sentence(diagnosis or "")
    if read is None:
        return OTHER, f"unrecognised check result: {(diagnosis or '')[:120]}"
    return filed(url, read)


def assumed_city(result: CheckResult, run_for: str | None) -> str | None:
    """Pure: `run_for`, the city the check was run for, when the check has no city of its
    own to record, else None (HIR-322). It has none when no stored job was found and the
    page gave no location at all (a company's own site, LinkedIn, a recruiter page) and
    its title and text name no tracked place either. A location that was read and names no
    tracked place ("Paris") is not that case: the posting says where it is, and it is
    not the city the check was run for."""
    if result.job_id is not None:
        return None
    p = result.posting
    if p is None:
        return run_for
    if (p.location_raw or "").strip() or place_of(None, p.title, p.description_text):
        return None
    return run_for


def miss_fields(conn: sqlite3.Connection, result: CheckResult, run_for: str | None = None) -> dict:
    """The miss record for one check: company, city, careers system, reason and its detail.
    The company and city come from the stored job when the check found one, else from the
    posting the check read. When neither gives one, the city is `run_for`, the city the check
    was run for (`assumed_city`, HIR-322): such a link is almost always a miss, and stored with no city it was left out of its
    city's share, which then read too high. `run_for` never reaches the posting, so it
    changes neither the verdict nor the reason. The reason comes from what the check
    worked out (`result.miss`), never from its sentence; only a result that carries no
    such data is read by sentence."""
    if result.verdict != "found" and result.miss is not None:
        reason, detail = filed(result.url, result.miss)
    else:
        reason, detail = miss_reason(
            result.url, result.verdict, feed_had_it(result), result.diagnosis
        )
    company = city = None
    if result.job_id is not None:
        row = conn.execute("SELECT company, city FROM job WHERE id=?", (result.job_id,)).fetchone()
        if row:
            company, city = row["company"], row["city"]
    elif result.posting is not None:
        p = result.posting
        company = p.company
        city = place_of(p.location_raw, p.title, p.description_text, p.url)
    city = city or assumed_city(result, run_for)
    return {
        "company": company,
        "city": city,
        "careers_system": careers_system(result.url),
        "reason": reason,
        "reason_detail": detail or None,
    }


def log_check(
    conn: sqlite3.Connection,
    result: CheckResult,
    found_via: str | None,
    now: str,
    run_for: str | None = None,
    source: str = "manual",
) -> None:
    """`source` is who checked the link: 'manual' (Chandler) or 'inbox' (the agent that
    reads his job-alert emails), so the weekly hit rate can be split by it (HIR-505)."""
    m = miss_fields(conn, result, run_for)
    conn.execute(
        "INSERT INTO url_check (url, checked_at, found_via, verdict, job_id, feed_had_it, diagnosis,"
        " company, city, careers_system, reason, reason_detail, check_source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            result.url,
            now,
            found_via,
            result.verdict,
            result.job_id,
            int(feed_had_it(result)),
            result.diagnosis or None,
            m["company"],
            m["city"],
            m["careers_system"],
            m["reason"],
            m["reason_detail"],
            source,
        ),
    )
    conn.commit()


def checked_coverage(conn: sqlite3.Connection) -> tuple[int, int]:
    """(URLs whose first check found the posting already in a feed, distinct URLs checked)."""
    row = conn.execute("""
        SELECT count(*) total, coalesce(sum(c.feed_had_it), 0) covered
        FROM url_check c
        WHERE c.id = (SELECT min(id) FROM url_check WHERE url = c.url)
    """).fetchone()
    return row["covered"], row["total"]


FEED_HAD_IT, BOARD_ADDED, BOARD_NOT_ADDED, NO_FEED = (
    "feed had it",
    "board added since",
    "board not added",
    "no feed can reach it",
)


def reach_of(url: str, had_it: bool, feeds: list[dict]) -> str:
    """Pure: one checked URL's coverage, judged by today's parser and feeds. A miss on a
    board that has since been added is now covered; a page no adapter recognizes (careers
    sites, recruiters, Gem) can only ever be added by hand."""
    if had_it:
        return FEED_HAD_IT
    ref = parse_ats_url(url)
    if ref is None or ref.token is None:
        return NO_FEED
    return BOARD_ADDED if is_polled(ref, feeds) else BOARD_NOT_ADDED


def reach_breakdown(conn: sqlite3.Connection, feeds: list[dict]) -> dict[str, int]:
    """{reach_of kind: count} over the first check of each URL, in a fixed order."""
    rows = conn.execute("""
        SELECT c.url, c.feed_had_it FROM url_check c
        WHERE c.id = (SELECT min(id) FROM url_check WHERE url = c.url)
    """).fetchall()
    out = dict.fromkeys((FEED_HAD_IT, BOARD_ADDED, BOARD_NOT_ADDED, NO_FEED), 0)
    for r in rows:
        out[reach_of(r["url"], bool(r["feed_had_it"]), feeds)] += 1
    return out


def job_coverage(conn: sqlite3.Connection) -> tuple[int, int, int]:
    """(jobs a feed has seen, jobs counted, legacy imports left out). A legacy import is a job
    with a screenshot first seen before REBUILD_START: collected by the old method, so it
    says nothing about what today's feeds miss."""
    legacy = (
        "EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id"
        " AND s.source = 'screenshot' AND s.first_seen < :start)"
    )
    feed = f"EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id AND s.source NOT IN {MANUAL_SOURCES})"
    row = conn.execute(
        f"""
        SELECT coalesce(sum(CASE WHEN {legacy} THEN 0 ELSE 1 END), 0) counted,
               coalesce(sum(CASE WHEN {legacy} THEN 0 WHEN {feed} THEN 1 ELSE 0 END), 0) seen,
               coalesce(sum(CASE WHEN {legacy} THEN 1 ELSE 0 END), 0) legacy
        FROM job j
    """,
        {"start": REBUILD_START},
    ).fetchone()
    return row["seen"], row["counted"], row["legacy"]
