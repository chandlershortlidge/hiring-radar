"""Give a job stored with only a job board's short summary its full posting text (HIR-667).

JobLeads, talents.vaia, trabajo and a few other boards hand us two short paragraphs they
wrote themselves instead of the posting. Such a job is read into 0-2 skills. The employer's
full text usually exists under another publisher, and Google for Jobs (app/sources/jsearch.py)
returns it as text, so no web page is opened.

Does:
  - `thin_jobs`: the open jobs whose text is under THIN_CHARS and that hold at most
    THIN_SKILLS skills (or are short summaries with no required skills, HIR-1062),
    newest first. A job not read yet counts as holding none.
  - `queries`: at most two searches per job. First the employer, the role the summary's
    opening names and the city, not the board's rewritten title, which finds the board's own
    summary again. When that finds no full text of this employer, once more with the other
    wording: the team the summary names, else the board's title without its slogan. Both
    leave out the publishers known to carry summaries (SUMMARY_PUBLISHERS, and those
    `summary_publishers` sees in the answers kept so far).
  - `judge`: is this search result the same job? All of these must hold:
      employer   the stored company or the employer the summary's opening names
                 (app/employer.py); the stored one can be wrong (URise for Anthropic);
      length     at least FULL_CHARS and GROWTH times the summary, and not cut off;
      place      one of the job's places, or a place the summary itself names, or a
                 remote job's ad whose own location says remote for the job's region;
      title      the same rank (senior, staff, ...), shared role words, and no level number
                 ("Level 4", "II") the summary does not state;
      date       not posted over MAX_OLDER_DAYS before we first saw the job: an older ad;
      pay        every pay figure of the summary is in the text, when the text states pay;
      details    COVERAGE of the summary's telling words are in the text, weighed by how
                 rare each is among the stored postings, with MIN_DETAILS rare ones, and at
                 most one product or team name missing.
  - `choose`: the one result that passes. None when two different jobs pass, or when another
    posting of that employer fits nearly as well (MARGIN).
  - `find`: the decision for one job, with its reason in words. A result we already store
    as another job is reported as a duplicate, never copied.
  - `store`: the new text in place of the summary, the summary and the source kept in
    `full_text`, the reading stamp cleared so the job is read again. `restore` undoes it.

Does NOT: fetch a web page, call a model, delete or merge a job, or change a job's title,
company or place. A wrong full text is far worse than a blank one, so every doubt is a "no".

Requests: at most two per job. Each answer is kept as a file in `cache_dir()` for CACHE_DAYS, so a
dry run, the trial on a copy and the live run of one repair share them, and each
request is written to a ledger there. The ledger cannot live in the database: a dry run
works on a copy that is thrown away, and its requests were spent all the same.
`app.poll.jsearch_requests` adds the ledger to the polls' own count, so both share
`jsearch.MONTHLY_CAP`, and `allowance` keeps a month of daily polls free for the polls.
"""

import json
import math
import os
import re
import sqlite3
import threading
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import dedup, employer, geo
from app.html_text import clean_posting_text
from app.sources import Posting, jsearch

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "full_text.json"

THIN_CHARS = 1500
THIN_SKILLS = 2
FULL_CHARS = 1500  # a shorter result is a summary too
GROWTH = 2.0  # and the result must be at least this many times the summary
COVERAGE = 0.75
CLOSE = 0.85  # this much shared needs fewer rare details: a plain summary has few to share
MARGIN = 0.08
MIN_DETAILS = 3
MIN_DETAILS_CLOSE = 2
RARE = 2.5  # ln(postings / postings with the word): in fewer than about 8% of them
TELLING = 1.0  # a word in more than about 37% of postings says nothing about which job
WEIGHT_CAP = 5.0
MAX_OLDER_DAYS = 60
CACHE_DAYS = 30
WORKERS = 4  # searches at once: each takes about 3.5 s, and the plan allows 5 a second
MAX_FAILURES = 3  # stop asking after this many failed requests in a row


# --- what the summary says about itself ----------------------------------------------

_WORD = re.compile(r"[^\W_][\w+#&]*")
_HIRES = (
    r"(?:is|are)\s+(?:currently\s+|now\s+|actively\s+)?(?:seeking|hiring|looking|recruiting|searching|expanding)"
    r"|seeks|invites|sucht|zoekt"
)
_OPENING = re.compile(
    r"^\s*(?:At\s+)?(?P<name>[A-Z0-9][\w.&'’+ -]{1,60}?)(?:,?\s+(?:Inc|LLC|LLP|Corp|Ltd|GmbH|AG|N\.A)\b\.?)?"
    r"(?:,?\s+(?:based\s+)?in\s+(?:the\s+)?[A-Z][\w., /-]{2,40}?)?,?\s+(?:" + _HIRES + r")\b"
)
_ROLE = re.compile(
    r"\b(?:seeking|hiring|seeks|looking for|searching for|recruiting|applications for|sucht|zoekt)\s+"
    r"(?:to\s+hire\s+)?(?:(?:an?|the|its|eine?n?|een)\s+)?(?P<role>[^.;\n(]{3,140}?)"
    r"(?=\s+(?:to|for|in|who|with|on|at|that|within|based|focused|responsible|role|position|from"
    r"|für|im|voor|om|bij)\b|\s*[.;(\n]|$)",
    re.I,
)
_ROLE_NOUN = re.compile(
    r"\b(?:engineer|scientist|developer|researcher|architect|manager|analyst|lead|intern|"
    r"consultant|specialist|associate|entwickler|ingenieur)(?:s|in)?\b",
    re.I,
)
_SLOGAN = re.compile(r"\s+[—–|-]\s+|:\s+|\s*\(|\s—|\s–")
_BOARD_TAIL = re.compile(r"#?J-18808-Ljbffr.*\Z", re.S)
_CUT_OFF = re.compile(r"(?:\.\.\.|…|\[\+\d+ chars\])\s*\Z")


_NO_NAMES = {"we", "our client", "our team", "the company", "this role", "this team", "you"}


def opening_employer(text: str) -> str | None:
    """The employer the summary's first sentence names ("Anthropic is seeking a ...")."""
    m = _OPENING.match(text)
    if m:
        name = m.group("name").strip(" ,")
        # Every word of a name is capitalized; "I'm working with a trading firm that" is none.
        rest = [w for w in name.split() if not w[0].isupper() and not w[0].isdigit()]
        # Nor a description: "A Stealth Startup is hiring", "Our AI Team is seeking" (HIR-1081).
        described = employer.is_description(name)
        if (
            name.lower() not in _NO_NAMES
            and not described
            and not set(rest) - {"&", "+", "and", "of", "for", "the"}
        ):
            return name
    return employer.employer_in_text(text)


def opening_role(text: str) -> str | None:
    """The role the summary's opening names ("a Principal Data Scientist, Machine Learning to
    ..."), which is nearer the employer's own title than the board's headline."""
    m = _ROLE.search(re.sub(r"\b([SJ]r)\.", r"\1", text[:400]))
    if not m:
        return None
    words = m.group("role").strip(" ,").split()
    # "an experienced, product-oriented Senior ML Engineer": the role starts at a capital.
    first = next((i for i, w in enumerate(words) if w[0].isupper()), 0)
    role = " ".join(words[first:])
    return role if _ROLE_NOUN.search(role) else None


def plain_title(title: str) -> str:
    """The board's title without its slogan ("ML Engineer — Power AI at Scale")."""
    for part in _SLOGAN.split(title):
        if _ROLE_NOUN.search(part or ""):
            return part.strip(" ,")
    return title.strip()


# --- titles --------------------------------------------------------------------------

_RANKS = {
    "intern": r"intern(?:ship)?|extern|praktikum|praktikant\w*|werkstudent\w*|working student",
    "junior": r"junior|jr|graduate|entry level|early career",
    "associate": r"associate",
    "senior": r"senior|sr",
    "staff": r"staff",
    "principal": r"principal",
    "lead": r"lead|leader",
    "founding": r"founding",
    "manager": r"manager|mgr",
    "director": r"director",
    "head": r"head|chief|vp|vice president",
    "distinguished": r"distinguished|fellow",
}
_RANK_RE = {k: re.compile(rf"\b(?:{v})\b") for k, v in _RANKS.items()}
_LEVEL = re.compile(r"\b(?:level |lvl |l|e|ic|p|g|t)?([1-9])\b|\b(i{1,3}|iv|v)\b")
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
_LONG_FORMS = (
    (re.compile(r"\bml\b"), "machine learning"),
    (re.compile(r"\bmle\b"), "machine learning engineer"),
    (re.compile(r"\bgen ?ai\b"), "generative ai"),
    (re.compile(r"\bllms\b"), "llm"),
    (re.compile(r"\bfde\b"), "forward deployed engineer"),
    (re.compile(r"\bswe\b"), "software engineer"),
)
# Words of a title that do not tell two roles of one employer apart.
_TITLE_FILLER = frozenset(
    "the a an and or of for in at to with remote hybrid onsite eligible us usa uk eu ai team new"
    " engineer engineering developer scientist experienced mid level".split()
)


def _title(s: str | None) -> str:
    s = dedup.title_key(s or "")
    for pattern, long_form in _LONG_FORMS:
        s = pattern.sub(long_form, s)
    return s


def ranks(title: str | None) -> frozenset[str]:
    t = _title(title)
    return frozenset(k for k, r in _RANK_RE.items() if r.search(t))


def levels(title: str | None) -> frozenset[str]:
    return frozenset(a or _ROMAN[b] for a, b in _LEVEL.findall(_title(title)))


def _role_words(title: str | None) -> set[str]:
    t = _title(title)
    for r in _RANK_RE.values():
        t = r.sub(" ", t)
    return {_stem(w) for w in _LEVEL.sub(" ", t).split() if len(w) > 1 and w not in _TITLE_FILLER}


def _initials(text: str) -> set[str]:
    """ "anti money laundering" gives "am", "aml" and "ml": a title's "AML" is told by it."""
    first = [w[0] for w in dedup.title_key(text).split()]
    return {"".join(first[i : i + n]) for n in (2, 3, 4) for i in range(len(first) - n + 1)}


def title_problem(
    stored: str, role: str | None, found: str, summary: str = "", skip: Iterable[str] = ()
) -> str | None:
    """Why `found` cannot be the title of this job, or None. `stored` is the board's title,
    `role` the one the summary's opening names; agreeing with either is enough for the rank,
    because the board adds "Senior" to some and drops "Staff" from others. What `found` says
    beyond them ("- Healthcare", ", Access Programs") must mostly be told by the summary: one
    employer has many "Senior Software Engineer, <team>". `skip`: words of places and names."""
    named = [t for t in (stored, role) if t]
    new = levels(found) - frozenset().union(*(levels(t) for t in named))
    if new:
        return f"its title states level {'/'.join(sorted(new))}, the summary does not"
    if ranks(found) not in [ranks(t) for t in named]:
        return "another rank"
    theirs = _role_words(found) - set(skip)
    mine = [m for m in (_role_words(t) - set(skip) for t in named) if m]
    agree = any(len(theirs & m) / min(len(theirs), len(m)) >= 0.5 for m in mine if theirs)
    if theirs and mine and not agree and (role or not theirs <= _told_first(summary)):
        return "another role"
    beyond = theirs.difference(*mine) - {"softwar", "product"}
    extra = beyond - set(words(_title(summary))) - _initials(summary)
    if len(extra) * 2 > len(beyond):
        return "its title names " + ", ".join(sorted(extra)) + ", the summary does not"
    return None


def _told_first(summary: str) -> set[str]:
    """The stems of the summary's first sentence, which names the role and the team."""
    return set(words(_title(re.split(r"(?<=[a-z)])\.\s", summary, maxsplit=1)[0])))


# --- the words two texts share -------------------------------------------------------

_ENDINGS = "ations ation ingly ings ing ments ment ers er ors or ies ied ely ed es ly s e y".split()


def _stem(w: str) -> str:
    """A crude stem, enough for "deploying" to meet "deployment": the summary rewords."""
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[: -len(end)]
    return w


def words(text: str) -> dict[str, str]:
    """stem -> the word as first written."""
    out: dict[str, str] = {}
    for m in _WORD.finditer(text):
        w = m.group()
        if len(w) > 1 and not w.isdigit():
            out.setdefault(_stem(w.lower()), w)
    return out


# Rare in postings, but of every job of one employer or town: never a detail.
_NO_DETAIL = frozenset("inc llc llp ltd corp gmbh ca wa ma ny tx il usa".split())


class Rarity:
    """How telling a word is: ln(postings / postings that use it), over the full texts."""

    def __init__(self, texts: Iterable[str]):
        self.n = 0
        self.df: Counter[str] = Counter()
        for t in texts:
            self.n += 1
            self.df.update(words(t).keys())

    def weight(self, stem: str) -> float:
        return min(WEIGHT_CAP, math.log((self.n + 1) / (self.df[stem] + 1)))


_MONEY = re.compile(r"[$€£]\s?(\d[\d,.]*)\s?([kK]\b)?|\b(\d{2,3}[,.]\d{3})\b")


def pay_figures(text: str) -> set[int]:
    """The yearly or hourly pay figures written in a text, as whole numbers. Amounts with
    "million"/"billion" after them, and bare numbers without a currency sign under five
    digits, are not pay."""
    out = set()
    for m in _MONEY.finditer(text):
        if re.match(
            r"\s*(?:\+\s*)?(?:m|mm|bn|b|million|billion|trillion)\b", text[m.end() :], re.I
        ):
            continue
        raw = (m.group(1) or m.group(3)).rstrip(".,")
        raw = re.sub(r"[.,]\d{1,2}\Z", "", raw)
        digits = re.sub(r"\D", "", raw)
        if digits:
            n = int(digits) * (1000 if m.group(2) else 1)
            if 15 <= n <= 2_000_000:
                out.add(n)
    return out


SUMMARY_TOO = "only a summary too"


# --- one result against one job ------------------------------------------------------


@dataclass(frozen=True)
class Thin:
    id: int
    company: str | None
    title: str
    text: str
    places: tuple[str, ...]
    url: str | None = None
    country: str = "us"
    first_seen: str | None = None

    @property
    def summary(self) -> str:
        return _BOARD_TAIL.sub("", self.text).strip()


@dataclass(frozen=True)
class Verdict:
    posting: Posting
    reason: str | None  # None: it is the same job
    coverage: float = 0.0
    details: tuple[str, ...] = ()
    same_employer: bool = False
    near: bool = False  # failed only on how much is shared, not on what it says it is

    @property
    def ok(self) -> bool:
        return self.reason is None


def _same_name(a: str | None, b: str | None) -> bool:
    """The same employer, or one name continuing the other by whole words ("Sia" and "Sia
    Partners", "United" and "United Airlines"). A board's mark ("via X") is no employer."""
    if not a or not b or employer.is_via(a) or employer.is_via(b):
        return False
    ka, kb = employer.name_key(a), employer.name_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    wa, wb = dedup.title_key(a).split(), dedup.title_key(b).split()
    short, long_ = sorted((wa, wb), key=len)
    return len("".join(short)) >= 3 and long_[: len(short)] == short


def employers(job: Thin) -> list[str]:
    """The names this job's employer may go by: the one the summary's opening names first."""
    names = [opening_employer(job.summary), job.company]
    return [n for i, n in enumerate(names) if n and n not in names[:i] and not employer.is_via(n)]


# Google's "Anywhere" on a German search (the recorded Berlin search writes a remote ad
# with no region "Beliebiger Ort   •  über XING"): no town, like "Anywhere" (HIR-1183).
# A location with no town in it, beyond geo's English filler words: Google's German search
# writes "Anywhere" as "Beliebiger Ort", Europe as "Europa" and worldwide as "Weltweit".
# Not geo's region list for titles: that one also names India or the US (HIR-1183).
_NO_TOWN = frozenset(
    {"anywhere", "beliebiger ort", "europa", "europaweit", "europäische union", "weltweit"}
)


def _town_outside_europe(raw: str) -> bool:
    """Does the location name a town we cannot place in Europe ("Bengaluru; Remote",
    "Dallas, TX; Remote")? Remote words, an EU region or country, and a tracked European
    city are no such town. With no gazetteer, an untracked European town ("Lisbon") counts
    as one too: a wrong full text is worse than keeping the summary (HIR-1183)."""
    for part in re.split(r"[,;|/()]", raw):
        words = [w for w in re.findall(r"[a-zäöüß0-9]+", part.lower()) if w not in geo._FILLER]
        if not words or " ".join(words) in _NO_TOWN:
            continue
        if geo.names_eu_region(part) or any(w in geo._EU_COUNTRIES for w in words):
            continue
        cities = geo._cities_in(part)
        if cities and all(geo.REGION_OF.get(c) == geo.EUROPE for c in cities):
            continue
        return True
    return False


def _place_fits(job: Thin, p: Posting) -> bool:
    found = set(geo.places_of(p.location_raw, p.title, p.description_text, p.url))
    raw = re.sub(r"\s*•.*", "", p.location_raw or "")
    shared = found & set(job.places)
    # Remote (EU) is what a remote ad naming no country reads as, whatever town it names
    # (HIR-1183): it is a match only when the ad's own text opens it to Europe or its
    # location names no town outside Europe. Else the checks below decide, as for any
    # other remote ad.
    if shared - {geo.REMOTE_EU} or (
        shared and (geo.remote_open_to_europe(p.description_text) or not _town_outside_europe(raw))
    ):
        return True
    # A place the summary itself names ("based in Tokyo", "Scottsdale; Boston").
    # The word "remote" is no place: "Remote, India" does not fit a summary saying "Remote."
    # Nor is "Anywhere" or "Worldwide" (HIR-1087): "Work from Anywhere in the US" in the
    # summary must not let a remote ad that names no country stand in for a US job.
    remote = re.compile(r"\bremote\b", re.I)
    nowhere = re.compile(r"\b(?:remote|anywhere|worldwide)\b", re.I)
    for part in re.split(r"[,;|/()]", raw):
        part = part.strip()
        if (
            len(part) > 3
            and not nowhere.search(part)
            and re.search(rf"\b{re.escape(part)}\b", job.summary)
        ):
            return True
    # Elsewhere, only the ad's own location saying remote for our job's region will do
    # (HIR-898): "remote" in its text was enough before, even in "This role is not remote",
    # and let a Bangalore or Toronto ad of the same employer stand in for an Austin job.
    if not remote.search(raw):
        return False
    regions = {geo.REGION_OF.get(c) for c in job.places}
    if geo.US in regions:
        # Boards file a role open to the whole US under one city (Upstart's under Austin).
        return bool(re.search(r"\b(?:US|USA|United States)\b", raw))
    # Europe: an EU-wide region or Germany ("Remote (Germany)"), or the job's own country
    # as JSearch writes it ("Remote (GB)" for a London job); never another country's. The
    # country we searched is a guess for a Remote (EU) job and can be "us" when its text
    # names the US (HIR-1087): that never makes a "Remote (US)" ad European.
    own = job.country.lower() != "us" and re.search(rf"\b{re.escape(job.country.upper())}\b", raw)
    return bool(
        remote.search(job.summary + " " + job.title)
        and geo.EUROPE in regions
        and (geo.names_eu_region(raw) or own)
    )


def _days_older(first_seen: str | None, posted_at: str | None) -> int:
    """How many days before we first saw the job this copy was posted, when that is more than
    MAX_OLDER_DAYS: an employer's ad of last spring with the same title. Else 0."""
    try:
        seen = datetime.fromisoformat((first_seen or "")[:10])
        days = (seen - datetime.fromisoformat((posted_at or "")[:10])).days
    except ValueError:
        return 0
    return days if days > MAX_OLDER_DAYS else 0


def _names(summary: str) -> set[str]:
    """Stems of the product, team and tool names in a summary: words written with a capital
    or a digit inside a sentence ("Xynthetica", "DSX", "Draft One")."""
    out = set()
    for m in re.finditer(r"(?<=[\w,;(] )[(\"“]?([A-Z][\w+#]+|\w*\d\w*[A-Za-z]\w*)", summary):
        out.add(_stem(m.group(1).lower()))
    return out


def judge(job: Thin, p: Posting, rarity: Rarity) -> Verdict:
    """Is `p` the full posting of `job`? The module docstring lists the tests. Pure."""
    text = clean_posting_text(p.description_text)
    theirs = employer.employer_of(p.company, text, p.url)
    ours = employers(job)
    if not any(_same_name(theirs, n) for n in ours):
        return Verdict(p, "another employer")
    summary = job.summary
    role = opening_role(summary)
    skip = _NO_DETAIL | {
        _stem(w) for n in (*ours, *job.places, theirs or "") for w in _title(n).split()
    }
    asked = {
        s: w
        for s, w in words(f"{role or job.title} {summary}").items()
        if s not in skip and rarity.weight(s) >= TELLING
    }
    have = words(f"{p.title} {text}")
    total = sum(rarity.weight(s) for s in asked)
    shared = [s for s in asked if s in have]
    coverage = sum(rarity.weight(s) for s in shared) / total if total else 0.0
    rare = sorted((s for s in shared if rarity.weight(s) >= RARE), key=lambda s: -rarity.weight(s))
    details = tuple(asked[s] for s in rare)

    def no(reason: str) -> Verdict:
        return Verdict(p, reason, coverage, details, same_employer=True)

    def near(reason: str) -> Verdict:
        return Verdict(p, reason, coverage, details, same_employer=True, near=True)

    if len(text) < FULL_CHARS or len(text) < GROWTH * len(summary) or _CUT_OFF.search(text):
        return no(SUMMARY_TOO)
    if problem := title_problem(job.title, role, p.title, summary, skip):
        return no(problem)
    if not _place_fits(job, p):
        return no("another place")
    if days := _days_older(job.first_seen, p.posted_at):
        return no(f"an older ad, posted {days} days before")
    pay, their_pay = pay_figures(summary), pay_figures(text)
    if pay and their_pay and not pay <= their_pay:
        return no("other pay")
    if coverage < COVERAGE:
        return near(f"only {coverage:.0%} of the details shared")
    named = _role_words(p.title) - skip
    title_told = len(named) >= 3 and named <= _told_first(f"{role or ''} {summary}")
    few = MIN_DETAILS_CLOSE if title_told or coverage >= CLOSE else MIN_DETAILS
    if len(rare) < few:
        return near(f"only {len(rare)} telling details shared")
    missing = [s for s in _names(summary) if s in asked and s not in have and s in asked]
    if len([s for s in missing if rarity.weight(s) >= RARE]) > 1:
        return near("names missing: " + ", ".join(asked[s] for s in missing))
    return Verdict(p, None, coverage, details, same_employer=True)


def same_posting(a: Posting, b: Posting) -> bool:
    """Two copies of one posting. Unlike dedup, a different rank, level or role in the title
    makes two jobs however alike the text: Level 4 and Level 5 share all but a line."""
    if levels(a.title) != levels(b.title) or ranks(a.title) != ranks(b.title):
        return False
    if pay_figures(a.description_text) and pay_figures(b.description_text):
        if not pay_figures(a.description_text) & pay_figures(b.description_text):
            return False
    if dedup.containment(a.description_text, b.description_text) < 0.8:
        return False
    return dedup.titles_agree(_title(a.title), _title(b.title))


def choose(verdicts: list[Verdict]) -> tuple[Verdict | None, str]:
    """The one result that is this job, or None and why not. Pure."""
    passed = sorted(
        (v for v in verdicts if v.ok), key=lambda v: (-v.coverage, -len(v.posting.description_text))
    )
    if not passed:
        near = [v for v in verdicts if v.same_employer]
        if not near:
            return None, f"none of {len(verdicts)} results is from this employer"
        # The closest full text says more than another copy of the summary, always 100% alike.
        best = max(near, key=lambda v: (v.reason != SUMMARY_TOO, v.coverage))
        return None, f"closest, {best.posting.title!r}: {best.reason} ({best.coverage:.0%})"
    best = passed[0]
    for v in verdicts:
        if v is best or not (v.ok or v.near):
            continue
        if same_posting(best.posting, v.posting):
            continue
        if v.ok or v.coverage > best.coverage - MARGIN:
            return None, (
                f"two different jobs fit: {best.posting.title!r} ({best.coverage:.0%})"
                f" and {v.posting.title!r} ({v.coverage:.0%})"
            )
    return best, "match"


# --- the search ----------------------------------------------------------------------

_US_TEXT = re.compile(r"\b(?:United States|U\.S\.|USA?)\b")
_COUNTRY = {"London": "gb", "Amsterdam": "nl"}
_COUNTRY_HOST = {"uk": "gb", "nl": "nl", "de": "de", "us": "us"}


def country_of(places: Iterable[str], url: str | None, text: str) -> str:
    """The country to search in, as JSearch writes it: the job's city's, else (a remote job)
    the one its board's link or its summary names, else Germany, as our remote search."""
    for place in places:
        if geo.REGION_OF.get(place) == geo.US:
            return "us"
        if place in _COUNTRY:
            return _COUNTRY[place]
        if place != geo.REMOTE_EU:
            return "de"
    if geo.link_us(url) or _US_TEXT.search(text):
        return "us"
    host = (urllib.parse.urlsplit(url or "").hostname or "").split(".")
    return next((_COUNTRY_HOST[p] for p in (host[0], host[-1]) if p in _COUNTRY_HOST), "de")


_TEAM = re.compile(
    r"\b(?:for|join|joining|on|in|of)\s+(?:its|our|the)\s+"
    r"((?:[A-Z][\w&+/-]*\s+){1,5})(?:[Tt]eam|[Oo]rganization|[Gg]roup)\b"
)
_ML = re.compile(r"(?<!/)\bML\b(?!/)")  # not the one in "AI/ML"
_PRAISE = re.compile(r"^(?:(?:experienced|seasoned|hands-on|motivated|skilled|talented)\s+)+", re.I)


def queries(job: Thin) -> tuple[str, str]:
    """The search for this job, and the other wording for when the first finds no full text.
    Plain words: the employer, the role, the city."""
    names = employers(job)
    name = employer.without_legal_form(names[0]) if names else ""
    city = next((p for p in job.places if p != geo.REMOTE_EU), "remote")
    title = _ML.sub("Machine Learning", plain_title(job.title))
    found = _TEAM.search(job.summary)
    team = found.group(1).strip() if found else ""
    role = _PRAISE.sub("", opening_role(job.summary) or "")
    if ")" in role or " " not in role:
        role = title.split(",")[0]  # "an engineer" says less than the title
    role = _ML.sub("Machine Learning", role)
    if role == role.lower() and team:
        role, team = f"{role} {team}", ""  # "a software engineer" for a team it names
    first = f"{name} {role} {city}"
    for other in (f"{name} {role} {team}" if team else "", f"{name} {title}"):
        if other and not set(_title(other).split()) <= set(_title(first).split()):
            return first, f"{other} {city}"
    return first, f"{name} {role}"  # nothing else to say: the same without the city


def cache_dir() -> Path:
    """Where answers and the request ledger are kept: under the app user's home, which the
    polls and the repair workflow share, outside the checkout a deploy replaces."""
    d = os.environ.get("HIRING_RADAR_FULL_TEXT_DIR")
    return Path(d) if d else Path.home() / ".cache" / "hiring-radar" / "full-text"


def _ledger(month: str) -> Path:
    return cache_dir() / f"requests-{month}.txt"


def requests_made(period: str) -> int:
    """Full-text requests in a month ("2026-12") or on a day ("2026-12-15"), UTC, failed ones
    included: a failed call may still have been billed."""
    path = _ledger(period[:7])
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text().splitlines() if line.startswith(period))


def allowance(polls_used: int, poll_feeds: int, month: str) -> int:
    """How many full-text requests this month still allows. The daily polls come first: a
    whole month of them stays reserved, whatever the date."""
    reserved = max(polls_used, poll_feeds * 31)
    return max(0, jsearch.MONTHLY_CAP - reserved - requests_made(month))


# What `jsearch.parse` reads of a result; the rest (logos, highlights) is not kept.
_KEPT_FIELDS = (
    "job_id job_title employer_name job_description job_apply_link job_google_link job_city"
    " job_location job_country job_is_remote job_posted_at_datetime_utc job_publisher"
).split()


def _answer_path(job: Thin, n: int) -> Path:
    return cache_dir() / f"{job.id}-{n + 1}.json"


def cached(job: Thin, n: int, now: datetime) -> dict | None:
    """The kept answer to this job's search `n` (0 or 1), or None when there is none, or it is
    older than CACHE_DAYS, or the search is worded differently today."""
    try:
        kept = json.loads(_answer_path(job, n).read_text())
        age = now - datetime.fromisoformat(kept["asked_at"])
    except (OSError, ValueError, KeyError):
        return None
    same = (kept.get("query"), kept.get("country")) == (queries(job)[n], job.country)
    return kept if same and age < timedelta(days=CACHE_DAYS) else None


# Publishers whose copies are the board's own summary, by the name Google for Jobs gives them
# (tests/fixtures/feeds). A board not listed here is found by `summary_publishers`.
SUMMARY_PUBLISHERS = ("JobLeads", "Trabajo.org", "learn4good")
MIN_SEEN, SHORT_SHARE, MAX_EXCLUDED = 5, 0.8, 20


def summary_publishers() -> tuple[str, ...]:
    """SUMMARY_PUBLISHERS, and every publisher that sent at least MIN_SEEN different postings in the
    answers kept so far, SHORT_SHARE of them too short to be a full text. Read from the
    answers because the boards' names there are not their web addresses."""
    short: Counter[str] = Counter()
    seen: Counter[str] = Counter()
    counted: set[tuple[str, str]] = set()
    for path in sorted(cache_dir().glob("*.json")):
        try:
            items = json.loads(path.read_text())["payload"]["data"]
        except (OSError, ValueError, KeyError):
            continue
        for i in items:
            name = (i.get("job_publisher") or "").strip()
            # Each posting once (HIR-898): one short ad that comes back for five searches
            # is one posting, not five, and must not put an employer's own site on the list.
            # By its stable part: `job_id` carries a token that changes per request (HIR-1087).
            raw_id = i.get("job_id")
            key = (
                name,
                jsearch.stable_id(str(raw_id)) if raw_id else i.get("job_description") or "",
            )
            if name and "," not in name and key not in counted:  # the list is comma-separated
                counted.add(key)
                seen[name] += 1
                short[name] += len(i.get("job_description") or "") < FULL_CHARS
    learned = [
        name
        for name, n in seen.most_common()
        if n >= MIN_SEEN and short[name] >= SHORT_SHARE * n and name not in SUMMARY_PUBLISHERS
    ]
    return (*SUMMARY_PUBLISHERS, *learned)[:MAX_EXCLUDED]


Fetch = Callable[[str, str, tuple[str, ...]], dict]


def search(query: str, country: str, exclude: tuple[str, ...] = ()) -> dict:
    """One JSearch request, any posting date, without the publishers in `exclude`."""
    return jsearch.fetch_raw(
        query, country=country, date_posted="all", num_pages=1, exclude_publishers=exclude
    )


_ledger_lock = threading.Lock()


def ask(job: Thin, n: int, now: datetime, fetch: Fetch, exclude: tuple[str, ...] = ()) -> dict:
    """Send this job's search `n` and keep the answer. Written to the ledger before it is
    sent, so a run that is stopped half-way has still counted it."""
    cache_dir().mkdir(parents=True, exist_ok=True)
    with _ledger_lock, _ledger(now.strftime("%Y-%m")).open("a") as f:
        f.write(f"{now:%Y-%m-%dT%H:%M:%SZ} job {job.id}\n")
    query = queries(job)[n]
    payload = fetch(query, job.country, exclude)
    items = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(items, dict):  # RapidAPI's shape, see jsearch.parse
        items = items.get("jobs")
    kept = {
        "asked_at": now.isoformat(),
        "query": query,
        "country": job.country,
        "payload": {"data": [{k: i.get(k) for k in _KEPT_FIELDS} for i in items or []]},
    }
    path = _answer_path(job, n)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(kept))
    tmp.replace(path)
    return kept


# --- one job -------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    job: Thin
    kind: str  # "match", "duplicate" (of a stored job), "none", "unasked", "failed"
    reason: str
    verdict: Verdict | None = None
    publisher: str = ""
    duplicate_of: int | None = None

    def line(self) -> str:
        head = f"{self.job.id} {self.job.company} | {self.job.title}"
        if self.kind == "match" and self.verdict:
            p = self.verdict.posting
            return (
                f"MATCH {head} -> {p.title!r} from {self.publisher or 'unknown'}:"
                f" {len(self.job.text)} -> {len(p.description_text)} characters,"
                f" {self.verdict.coverage:.0%} shared ({', '.join(self.verdict.details[:8])}) {p.url}"
            )
        if self.kind == "duplicate":
            return f"DUPLICATE {head}: {self.reason}"
        return f"{self.kind} {head}: {self.reason}"


class Stored:
    """The postings already stored in full, by the first word of the employer's name."""

    def __init__(self, postings: Iterable[Posting]):
        self._by_word: dict[str, list[Posting]] = {}
        for p in postings:
            self.add(p)

    @staticmethod
    def _word(name: str | None) -> str:
        return (dedup.title_key(name or "").split() or [""])[0]

    def add(self, p: Posting) -> None:
        self._by_word.setdefault(self._word(p.company), []).append(p)

    def of(self, names: Iterable[str | None], but: int) -> list[Posting]:
        out = {}
        for name in names:
            for p in self._by_word.get(self._word(name), []):
                if p.source_job_id != str(but) and _same_name(p.company, name):
                    out[p.source_job_id] = p
        return list(out.values())


def stored_match(job: Thin, stored: Stored, rarity: Rarity) -> Decision | None:
    """This job is another stored one that has its full text: nothing to search for."""
    best, _ = choose([judge(job, p, rarity) for p in stored.of(employers(job), job.id)])
    return _duplicate(job, best.posting, best) if best else None


def _duplicate(job: Thin, p: Posting, v: Verdict) -> Decision:
    return Decision(
        job,
        "duplicate",
        f"is stored job {p.source_job_id}, {p.title!r} ({v.coverage:.0%} shared); nothing copied",
        v,
        duplicate_of=int(p.source_job_id),
    )


def verdicts_on(job: Thin, payloads: Iterable[dict], rarity: Rarity) -> list[Verdict]:
    """Every result of the job's searches judged, one found by both only once. Read without
    the searched country (HIR-1087): a remote ad that states none would otherwise read
    "Remote (US)" on a US search, and a Bengaluru ad would stand in for an Austin job."""
    found = {p.source_job_id: p for a in payloads for p in jsearch.parse(a, None)}
    return [judge(job, p, rarity) for p in found.values()]


def needs_second(job: Thin, payload: dict, rarity: Rarity) -> bool:
    """The first search found no full text of this employer: only summaries, or nothing."""
    found = verdicts_on(job, [payload], rarity)
    return not any(v.same_employer and v.reason != SUMMARY_TOO for v in found)


def find(job: Thin, payloads: list[dict], stored: Stored, rarity: Rarity) -> Decision:
    """The decision for one job from the answers to its searches. Pure."""
    verdicts = verdicts_on(job, payloads, rarity)
    best, why = choose(verdicts)
    if best is None:
        return Decision(job, "none", why)
    p = best.posting
    text = clean_posting_text(p.description_text)
    for s in stored.of([*employers(job), p.company], job.id):
        if same_posting(p, s) or dedup.similarity(text, s.description_text) >= dedup.THRESHOLD:
            return _duplicate(job, s, best)
    publisher = next(
        (
            i.get("job_publisher") or ""
            for a in payloads
            for i in a["data"]
            if jsearch.stable_id(str(i.get("job_id"))) == p.source_job_id
        ),
        "",
    )
    return Decision(job, "match", why, best, publisher)


# --- the database --------------------------------------------------------------------


def _places(conn: sqlite3.Connection) -> dict[int, tuple[str, ...]]:
    out: dict[int, tuple[str, ...]] = {}
    for r in conn.execute("SELECT job_id, place FROM job_place ORDER BY job_id, place"):
        out[r["job_id"]] = (*out.get(r["job_id"], ()), r["place"])
    return out


def thin_jobs(conn: sqlite3.Connection, now: str) -> list[Thin]:
    """The open jobs to look up, newest first. Never one whose text was replaced before, or
    put back by a person (`restore`). Keeps short summaries with no required skills even if
    the summary read (HIR-920) added 3+ nice-to-have skills (HIR-1062)."""
    from app.extract import extraction_input, is_summary
    from app.queries import open_clause  # here: queries imports ingest, which reads our table

    oc, params = open_clause(now)
    rows = conn.execute(
        f"SELECT j.id, j.company, j.title, j.description_text, j.first_seen,"
        " (SELECT s.url FROM job_source s WHERE s.job_id = j.id AND s.url IS NOT NULL"
        "  ORDER BY s.id LIMIT 1) AS url,"
        " (SELECT count(*) FROM skill_mention m WHERE m.job_id = j.id) AS total_skills,"
        " (SELECT count(*) FROM skill_mention m WHERE m.job_id = j.id"
        "  AND m.requirement = 'required') AS req_skills"
        f" FROM job j WHERE {oc} AND j.company IS NOT NULL"
        " AND length(j.description_text) BETWEEN 1 AND ?"
        " AND j.extracted_version IS NOT 'legacy'"
        " AND NOT EXISTS (SELECT 1 FROM full_text f WHERE f.job_id = j.id)"
        " ORDER BY j.first_seen DESC, j.id DESC",
        [*params, THIN_CHARS - 1],
    ).fetchall()
    places = _places(conn)
    out = []
    for r in rows:
        text = r["description_text"]
        if r["total_skills"] > THIN_SKILLS and not (
            r["req_skills"] == 0 and is_summary(extraction_input(r["title"], text))
        ):
            continue
        where = places.get(r["id"], ())
        country = country_of(where, r["url"], f"{r['title']} {text}")
        out.append(
            Thin(r["id"], r["company"], r["title"], text, where, r["url"], country, r["first_seen"])
        )
    return out


def stored_postings(conn: sqlite3.Connection) -> list[Posting]:
    """Every stored job with a full text, open or closed, as ingest's dedup sees them."""
    places = _places(conn)
    return [
        Posting(
            "stored",
            str(r["id"]),
            "",
            r["company"],
            r["title"] or "",
            "; ".join(places.get(r["id"], ())) or None,
            clean_posting_text(r["description_text"]),
        )
        for r in conn.execute(
            "SELECT id, company, title, description_text FROM job WHERE duplicate_of IS NULL"
            " AND company IS NOT NULL AND length(description_text) >= ?",
            (FULL_CHARS,),
        )
    ]


# No facts reading has this version, so the job's plain facts (pay, work mode, summary) are
# read again from the new text; until then the old ones stay on the page.
STALE_FACTS = "text-replaced"


def _set_text(conn: sqlite3.Connection, job_id: int, old: str, new: str) -> bool:
    """Swap the stored text and have the job read again. The blank readings counted so far
    were of the other text, and a second one would drop the job, so they start at 0."""
    changed = conn.execute(
        "UPDATE job SET description_text = ?, extracted_version = NULL, blank_extractions = 0,"
        " unreadable_version = NULL WHERE id = ? AND description_text = ?",
        (new, job_id, old),
    ).rowcount
    if changed:
        conn.execute(
            "UPDATE job_facts SET facts_version = ? WHERE job_id = ?", (STALE_FACTS, job_id)
        )
    return bool(changed)


def store(conn: sqlite3.Connection, d: Decision, now: str) -> bool:
    """Write one match, in one transaction. False when the job's text changed meanwhile."""
    if d.kind != "match" or d.verdict is None:
        raise ValueError(f"job {d.job.id}: only a match can be stored, not {d.kind!r}")
    p, v = d.verdict.posting, d.verdict
    with conn:
        if not _set_text(conn, d.job.id, d.job.text, clean_posting_text(p.description_text)):
            return False
        conn.execute(
            "INSERT INTO full_text (job_id, summary, source, source_job_id, publisher, url, company,"
            " title, evidence, replaced_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                d.job.id,
                d.job.text,
                p.source,
                p.source_job_id,
                d.publisher or None,
                p.url or None,
                p.company,
                p.title,
                json.dumps({"coverage": round(v.coverage, 3), "details": v.details}),
                now,
            ),
        )
    return True


def restore(conn: sqlite3.Connection, job_id: int, now: str) -> bool:
    """Put a job's summary back and have it read again. The row stays, marked undone, so the
    job is not looked up a second time. False when there is nothing to undo."""
    with conn:
        row = conn.execute(
            "SELECT f.summary, j.description_text FROM full_text f JOIN job j ON j.id = f.job_id"
            " WHERE f.job_id = ? AND f.undone_at IS NULL",
            (job_id,),
        ).fetchone()
        if row is None:
            return False
        _set_text(conn, job_id, row["description_text"], row["summary"])
        conn.execute("UPDATE full_text SET undone_at = ? WHERE job_id = ?", (now, job_id))
    return True


# --- a run ---------------------------------------------------------------------------


_TALLY = (
    (SUMMARY_TOO, "only summaries found"),
    ("none of 0 results", "no results at all"),
    ("is from this employer", "nothing from this employer"),
    ("names an employer", "no employer named"),
    ("two different jobs fit", "two different jobs fit"),
    ("another rank", "another rank"),
    ("its title", "the title names another level or team"),
    ("another role", "another role"),
    ("another place", "another place"),
    ("other pay", "other pay"),
    ("an older ad", "an older ad"),
    ("shared", "too few details shared"),
    ("names missing", "too few details shared"),
)


@dataclass
class Run:
    decisions: list[Decision] = field(default_factory=list)
    requests: int = 0
    stored: int = 0
    stopped: str = ""
    excluded: tuple[str, ...] = ()
    summaries_from: Counter[str] = field(default_factory=Counter)

    def count(self, kind: str) -> int:
        return sum(d.kind == kind for d in self.decisions)

    def reasons(self) -> str:
        """Why the jobs without a match have none, counted, the most common first."""
        tally: Counter[str] = Counter()
        for d in self.decisions:
            if d.kind == "none":
                # After the result's title, which may hold any of these words itself.
                why = d.reason.rsplit("': ", 1)[-1].rsplit('": ', 1)[-1]
                tally[next((name for text, name in _TALLY if text in why), "other")] += 1
        return ", ".join(f"{name} {n}" for name, n in tally.most_common()) or "none"

    def line(self) -> str:
        matches, duplicates = self.count("match"), self.count("duplicate")
        answered = matches + duplicates + self.count("none")
        rate = f"{matches / answered:.0%}" if answered else "n/a"
        return (
            f"{len(self.decisions)} thin jobs: {matches} with a full text found ({rate} of the"
            f" {answered} looked up), {duplicates} already stored in full as another job,"
            f" {self.count('none')} without a safe match, {self.count('failed')} failed requests,"
            f" {self.count('unasked')} not looked up yet; {self.requests} requests sent,"
            f" {self.stored} texts replaced" + (f"; {self.stopped}" if self.stopped else "")
        )


class _Asking:
    """The searches of one run, several at a time, inside its limits."""

    def __init__(self, out, max_requests, minutes, now, fetch, clock, rarity):
        self.out, self.left, self.minutes = out, max_requests, minutes
        self.now, self.fetch, self.clock, self.rarity = now, fetch, clock, rarity
        self.end = clock() + minutes * 60
        self.failures = 0
        self.failed: dict[int, str] = {}
        self.lock = threading.Lock()

    def _may_ask(self) -> bool:
        with self.lock:
            if self.left <= 0 or self.out.stopped:
                return False
            if self.clock() >= self.end:
                self.out.stopped = (
                    f"stopped asking after {self.minutes:g} minutes, run again for the rest"
                )
                return False
            self.left -= 1
            self.out.requests += 1
            return True

    def job(self, job: Thin) -> None:
        """Send what this job still needs: the first search, and the second when that one
        found no full text of its employer."""
        for n in (0, 1):
            kept = cached(job, n, self.now)
            if kept is None:
                if not self._may_ask():
                    return
                try:
                    kept = ask(job, n, self.now, self.fetch, self.out.excluded)
                except Exception as e:  # one failed search must not end the run
                    with self.lock:
                        self.failed[job.id] = f"{type(e).__name__}: {str(e)[:120]}"
                        self.failures += 1
                        if self.failures >= MAX_FAILURES and not self.out.stopped:
                            self.out.stopped = (
                                f"stopped asking after {self.failures} failed requests in a row"
                            )
                    return
                with self.lock:
                    self.failures = 0
            if not needs_second(job, kept["payload"], self.rarity):
                return


def _decide(job: Thin, asking: _Asking, stored: Stored, rarity: Rarity) -> Decision:
    """The decision from the answers kept for this job."""
    if job.id in asking.failed:
        return Decision(job, "failed", asking.failed[job.id])
    first = cached(job, 0, asking.now)
    if first is None:
        return Decision(job, "unasked", "no search sent yet")
    payloads = [first["payload"]]
    if needs_second(job, payloads[0], rarity):
        second = cached(job, 1, asking.now)
        if second is None:
            return Decision(job, "unasked", "no full text in the first search, second not sent yet")
        payloads.append(second["payload"])
    for a in payloads:
        for i in a["data"]:
            if len(i.get("job_description") or "") < FULL_CHARS:
                asking.out.summaries_from[i.get("job_publisher") or "unknown"] += 1
    return find(job, payloads, stored, rarity)


def run(
    conn: sqlite3.Connection,
    *,
    max_requests: int,
    write: bool,
    minutes: float = 9,
    log: Callable[[str], None] = print,
    fetch: Fetch = search,
    now: datetime | None = None,
    clock: Callable[[], float] = time.monotonic,
    workers: int = WORKERS,
) -> Run:
    """Look up the thin jobs, newest first, and with `write` store each match.

    At most `max_requests` new requests (0: only answers already kept), for at most `minutes`,
    and none after MAX_FAILURES failures in a row. A job with an answer still missing is
    "unasked". The searches run first, `workers` at a time; then every job is decided in order,
    so the decisions do not depend on which answer came first."""
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    postings = stored_postings(conn)
    rarity, stored = Rarity(p.description_text for p in postings), Stored(postings)
    jobs = thin_jobs(conn, stamp)
    known = {job.id: stored_match(job, stored, rarity) for job in jobs}
    out = Run(excluded=summary_publishers() if max_requests > 0 else ())
    asking = _Asking(out, max_requests, minutes, now, fetch, clock, rarity)
    if max_requests > 0:
        todo = [job for job in jobs if known[job.id] is None and employers(job)]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(asking.job, todo))
    added = Stored([])  # texts found in this run: the next thin copy of the same job sees them
    for job in jobs:
        d = known[job.id] or stored_match(job, added, rarity)
        if d is None and not employers(job):
            d = Decision(job, "none", "neither the job nor its summary names an employer")
        if d is None:
            d = _decide(job, asking, stored, rarity)
        if d.kind == "match" and d.verdict:
            p = d.verdict.posting
            text = clean_posting_text(p.description_text)
            where = "; ".join(job.places) or p.location_raw
            names = [job.company]
            if employer.name_key(p.company) != employer.name_key(job.company):
                names.append(p.company)
            for name in names:
                for index in (stored, added):
                    index.add(Posting("stored", str(job.id), "", name, p.title, where, text))
            if write:
                out.stored += store(conn, d, stamp)
        out.decisions.append(d)
        log(d.line())
    return out


def prune(now: datetime) -> None:
    """Remove kept answers past CACHE_DAYS. The ledgers stay: a few lines a day."""
    for path in cache_dir().glob("*.json"):
        if now.timestamp() - path.stat().st_mtime > CACHE_DAYS * 86400:
            path.unlink(missing_ok=True)


def config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text())


def daily(
    conn: sqlite3.Connection,
    allowed: int,
    log: Callable[[str], None] = print,
    settings: dict | None = None,
    fetch: Fetch = search,
    now: datetime | None = None,
) -> Run | None:
    """The poll's step for new thin jobs, before they are read. Off unless config/full_text.json
    has `"daily": true`; at most `daily_requests` a day over both polls."""
    settings = settings or config()
    if settings.get("daily") is not True:
        return None
    now = now or datetime.now(timezone.utc)
    prune(now)
    left = max(0, int(settings["daily_requests"]) - requests_made(now.strftime("%Y-%m-%d")))
    out = run(
        conn,
        max_requests=min(left, allowed),
        write=True,
        log=lambda line: log(line) if line.startswith("MATCH") else None,
        fetch=fetch,
        now=now,
    )
    log(f"full texts: {out.line()}")
    return out
