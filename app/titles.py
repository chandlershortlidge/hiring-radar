"""Tidy a scraped job title before it is stored (HIR-540).

Does: take the title a feed or a page handed us and remove what is not the job title:
invisible characters and doubled spaces; learn4good's damage ("Junior) Machine Learning
Engineer; m/w/d" becomes "(Junior) Machine Learning Engineer (m/w/d)"); an aggregator's
"arbeitnow <Company>" wedge; a leading "#15056"; and trailing pieces after "·", "|", " - ",
"–" or "—" (or in a closing bracket) that are only a place, a work mode, a salary, a board's
own words ("View role", "Jobs at", "6 hours ago") or a requisition id. A salary anywhere in
the title ends it: "AI Engineer Adobe $120.7k - $228.6k/year - San Jose" keeps
"AI Engineer Adobe". An unclosed "(" at the end is closed.

`stored_title` is what ingest stores. It never changes where a job is placed: the place
rules read the title as well as the location (a title tying a remote job to the US keeps it
out of Remote (EU), HIR-455; a posting with no location line is placed by its title). When
dropping a place or work-mode piece would change what those rules read, that piece stays;
when even the salary or board words matter to them (pay in pounds, HIR-534), only the
invisible characters and spacing are tidied.

Does NOT: drop a piece it cannot name ("AI Engineer - NLP" keeps its subtitle), touch the
first piece of a title, drop a leading work mode ("Hybrid Senior ML Engineer": "Hybrid
Cloud Engineer" is a real title), split a company name off the end ("Machine Learning
Engineer IMC Trading" stays), or call a model.

Invariants: pure; idempotent (cleaning a clean title changes nothing); never returns an
empty title for a non-empty one.
"""

import re

from app import geo

_INVISIBLE = re.compile("[​‌‍⁠﻿­]")
_ODD_SPACE = re.compile("[    　]")

# The gender marker German postings carry: m/w/d, w/m/d, m/f/d, m/f/x, d/f/m, …
_GENDER = r"(?:[mwfdx]\s*/\s*[mwfdx](?:\s*/\s*[mwfdx])?|all genders?)"
# learn4good writes it after ";" and loses the "(" of a leading "(Junior)"; what follows the
# marker in that shape is the board's category list or a work mode, never the title.
_SEMI_GENDER = re.compile(r"\s*;\s*\(?(" + _GENDER + r")\)?(?![\w/]).*$", re.I)
_LOST_OPEN = re.compile(r"^([^()]{1,40})\)")

_ARBEITNOW = re.compile(r"\s+arbeitnow\b.*$", re.I)
_LEADING_NUMBER = re.compile(r"^#\d+\s+")
_JOB_ID = re.compile(r"\s*[-|·,]?\s*\b(?:job|req(?:uisition)?|ref(?:erence)?)\s*(?:id|no\.?|number|#)\s*[:#]?\s*\S+.*$", re.I)
_TRAILING_ID = re.compile(r"\s+[A-Z]{0,4}-?\d{5,}$")

_MONEY = re.compile(
    r"(?:\bup\s+to\s+)?(?:[$€£]\s?\d|\b\d[\d.,]*\s?k?\s?(?:€|eur|usd|gbp|chf)\b|\b(?:eur|usd|gbp|chf)\s?\d)",
    re.I)

# Where a title's trailing pieces start. Spaced hyphens only: "AI-Engineer" is one word.
_SEPARATOR = re.compile(r"\s+(?:·|\||-{1,2}|–|—)\s*|\s*(?:·|\|)\s*|\s+(?:–|—)")

_BOARD = re.compile(
    r"^(?:view role|view job|apply now|apply|jobs? at\b.*|careers?(?: at\b.*)?|hiring now|new|"
    r"linkedin|indeed|stepstone|glassdoor|learn4good|xing|join|welcome to the jungle)$"
    r"|\b\d+\+?\s+(?:minutes?|hours?|days?|weeks?|months?)\s+ago\b",
    re.I)
_REQ_ID = re.compile(r"^(?:#|id\s*:?\s*)?[A-Z]{0,4}-?\d{4,}$", re.I)

# Words that say how or where, never what: a piece made only of these and place names is
# not part of the title.
_MODE_WORDS = re.compile(
    r"\b(?:remote|remotely|hybrid|on-?site|in-?office|office|home ?office|wfh|fully|first|friendly|"
    r"flexible|based|only|with|equity|w2|c2c|or|and|in|within|from|anywhere|worldwide|global|"
    r"possible|days?|week|\d+%?)\b",
    re.I)
_EU_PLACES = (
    "Europe", "European Union", "EU", "EMEA", "DACH", "Germany", "Deutschland", "Austria",
    "Österreich", "Netherlands", "Nederland", "Belgium", "France", "Spain", "Portugal", "Italy",
    "Ireland", "Poland", "Sweden", "Denmark", "Finland", "Czechia", "Czech Republic", "Greece",
    "Romania", "Hungary", "Luxembourg", "Estonia", "Latvia", "Lithuania", "Croatia", "Bulgaria",
    "Slovakia", "Slovenia", "Cyprus", "Malta", "Paris", "Madrid", "Barcelona", "Lisbon",
    "Dublin", "Vienna", "Wien", "Zurich", "Zürich", "Cologne", "Köln", "Düsseldorf",
    "Stuttgart", "Leipzig", "Dresden", "Hannover", "Nuremberg", "Nürnberg", "Rotterdam",
    "Utrecht", "Eindhoven", "The Hague", "Brussels", "Copenhagen", "Stockholm", "Warsaw",
    "Prague", "Milan", "Rome", "Athens", "Helsinki", "Oslo", "Edinburgh", "Manchester",
    "Cambridge", "Oxford", "Toronto", "Montreal", "Vancouver", "Bangalore", "Bengaluru",
    "Tel Aviv", "Sydney", "Melbourne", "Tokyo", "Singapore", "Remote US", "Bay Area",
    "Silicon Valley", "Palo Alto", "Menlo Park", "Redwood City", "Denver", "Atlanta",
    "Washington", "Washington DC", "Pittsburgh", "Philadelphia", "Miami", "Dallas", "Houston",
    "San Diego", "Portland", "Raleigh", "Salt Lake City", "Phoenix", "Minneapolis",
)
_PLACE_NAMES = re.compile(
    r"(?<![\w.])(?:" + "|".join(
        re.escape(n) for n in sorted({a for aliases in geo.CITIES.values() for a in aliases}
                                     | set(_EU_PLACES) | {"SF", "NY", "LA"}, key=len, reverse=True))
    + r")(?!\w)", re.I)
# US state codes, in capitals only; the ones that are also a word ("IN", "OR", "ME") are left out.
_STATE_CODES = re.compile(
    r"(?<![\w.])(?-i:CA|NY|WA|MA|TX|IL|CO|NJ|GA|NC|VA|PA|FL|UT|AZ|MN|MI|OH|DC|MD|CT)(?!\w)")


def _tidy_spaces(title: str) -> str:
    return " ".join(_ODD_SPACE.sub(" ", _INVISIBLE.sub("", title)).split())


def _is_place_or_mode(piece: str) -> bool:
    rest = _PLACE_NAMES.sub(" ", piece)
    rest = geo._TITLE_NON_EU_COUNTRY.sub(" ", rest)
    rest = _STATE_CODES.sub(" ", rest)
    rest = _MODE_WORDS.sub(" ", rest)
    return not re.search(r"[^\W\d_]", rest)


def _is_junk(piece: str, keep_places: bool) -> bool:
    piece = piece.strip(" ,;:/&+()[]")
    if not piece:
        return True
    if _BOARD.search(piece) or _REQ_ID.match(piece) or _MONEY.search(piece):
        return True
    return not keep_places and _is_place_or_mode(piece)


def _strip_tail(title: str, keep_places: bool) -> str:
    while True:
        paren = re.search(r"\s*\(([^()]*)\)\s*$", title)
        if paren and paren.start() > 0 and not re.fullmatch(_GENDER, paren[1].strip(), re.I) \
                and _is_junk(paren[1], keep_places):
            title = title[:paren.start()].rstrip()
            continue
        last = None
        for m in _SEPARATOR.finditer(title):
            if m.start() > 0:
                last = m
        if last is not None and _is_junk(title[last.end():], keep_places):
            title = title[:last.start()].rstrip()
            continue
        return title


def clean_title(title: str | None, keep_places: bool = False) -> str | None:
    """The job title without the scraped junk around it. Pure; see the module docstring.

    keep_places keeps trailing places and work modes; everything else is still removed.
    One pass can uncover more junk (a closed bracket that turns out empty), so the passes
    repeat until nothing changes."""
    if not title:
        return title
    t = _tidy_spaces(title)
    for _ in range(5):
        once = _clean_once(t, keep_places)
        if once == t:
            break
        t = once
    return t


def _clean_once(original: str, keep_places: bool) -> str:
    t = original
    m = _SEMI_GENDER.search(t)
    if m:
        t = t[:m.start()] + f" ({re.sub(r'\s+', '', m[1]) if '/' in m[1] else m[1]})"
        t = _LOST_OPEN.sub(r"(\1)", t)
    t = _ARBEITNOW.sub("", t)
    t = _LEADING_NUMBER.sub("", t)
    t = _JOB_ID.sub("", t)
    money = _MONEY.search(t)
    if money and money.start() > 0:
        t = t[:money.start()]
    t = t.strip(" -–—|·,;:/")
    t = _strip_tail(t, keep_places)
    t = _TRAILING_ID.sub("", t)
    t = t.strip(" -–—|·,;:/")
    if t.count("(") > t.count(")"):
        t += ")"
    t = " ".join(t.split())
    return t if len(t) >= 3 else original


def _placed(location_raw: str | None, title: str | None, text: str | None) -> tuple:
    """Everything the place rules read from a title, for one posting."""
    return (geo.places_of(location_raw, title, text), geo.is_remote_eu(location_raw, title, text),
            geo.title_restricts_to_non_eu(title), geo.text_ties_to_non_eu(title, text))


def stored_title(location_raw: str | None, title: str | None, text: str | None) -> str | None:
    """The title to store for a posting: `clean_title`, unless that would change where the
    place rules put the posting; then the least tidying that does not."""
    if not title:
        return title
    before = _placed(location_raw, title, text)
    for candidate in (clean_title(title), clean_title(title, keep_places=True)):
        if candidate == title or _placed(location_raw, candidate, text) == before:
            return candidate
    return _tidy_spaces(title)
