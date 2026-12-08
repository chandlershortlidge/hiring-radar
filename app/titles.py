"""Tidy a scraped job title before it is stored (HIR-540).

Does: take the title a feed or a page handed us and remove what is not the job title:
invisible characters and doubled spaces; learn4good's damage ("Junior) Machine Learning
Engineer; m/w/d" becomes "(Junior) Machine Learning Engineer (m/w/d)"); an aggregator's
"arbeitnow <Company>" wedge; a leading "#15056"; and trailing pieces after "·", "|", " - ",
"–" or "—" (or in a closing bracket) that are only a place, a work mode, a salary, a board's
own words ("View role", "Jobs at", "6 hours ago"), a requisition id (even one glued to a work
mode, "HybridJob ID: 5566") or the stored employer's own name ("- CADFEM Germany GmbH"). A
trailing ", <place>" goes when it names a place ("AI/ML Engineer, Berlin"), and so does a
closing "at <Company> <City>, <State>" (HIR-592). A salary anywhere in
the title ends it: "AI Engineer Adobe $120.7k - $228.6k/year - San Jose" keeps
"AI Engineer Adobe". An unclosed "(" at the end is closed. HIR-702 adds: a slogan after a
separator (three or more words opening like a sentence: "| Build AI That Ships", "— Power
the Future of Travel", "| jij bouwt …"); a board's count of openings ("| 5 vacatures"); a
contract length ("6+ Months", "ASAP"); a leading "<the stored employer>:"; a stray "*";
and a last "; Clinical AI" that learn4good wrote for "(Clinical AI)".

`stored_title` is what ingest stores. It never changes where a job is placed: the place
rules read the title as well as the location (a title tying a remote job to the US keeps it
out of Remote (EU), HIR-455; a posting with no location line is placed by its title). When
dropping a place or work-mode piece would change what those rules read, that piece stays;
when even the salary or board words matter to them (pay in pounds, HIR-534), only the
invisible characters and spacing are tidied.

Does NOT: drop a piece it cannot name ("AI Engineer - NLP" keeps its subtitle), touch the
first piece of a title, drop a leading work mode ("Hybrid Senior ML Engineer": "Hybrid
Cloud Engineer" is a real title), split a company name off the end with no separator
("Machine Learning Engineer IMC Trading" stays), drop a comma subtitle that is not a place
("Research Scientist, Post-Training"), or call a model.

Invariants: pure; idempotent (cleaning a clean title changes nothing); never returns an
empty title for a non-empty one.
"""

import re

from app import geo

_INVISIBLE = re.compile("[​‌‍⁠﻿­]")
_ODD_SPACE = re.compile("[    　]")

# The gender marker German postings carry: m/w/d, w/m/d, m/f/d, m/f/x, d/f/m, …
# "div" and "gn" (geschlechtsneutral) are spellings learn4good passes on too (HIR-592).
_G = r"(?:div|[mwfdx])"
_GENDER = r"(?:" + _G + r"\s*/\s*" + _G + r"(?:\s*/\s*" + _G + r")?|all genders?|gn)"
# learn4good writes it after ";" and loses the "(" of a leading "(Junior)"; what follows the
# marker in that shape is the board's category list or a work mode, never the title.
_SEMI_GENDER = re.compile(r"\s*;\s*\(?(" + _GENDER + r")\)?(?![\w/])(.*)$", re.I)
_LOST_OPEN = re.compile(r"^([^()]{1,40})\)")
# A level in front whose ")" was lost: "(Senior/Junior AI Engineer" (HIR-702, job 669).
_LEVEL = r"(?:senior|junior|lead|staff|principal|mid|medior|sr\.?|jr\.?)"
_OPEN_LEVEL = re.compile(r"^\((" + _LEVEL + r"(?:\s*/\s*" + _LEVEL + r")*)\s+(?=\w)", re.I)


def _restore_lost_open(t: str) -> str:
    """Put back a "(" learn4good wrote as ";" before an unmatched ")" (HIR-702, jobs 291 and
    327): "AI Products; LLM & RAG)" is "AI Products (LLM & RAG)". With no ";" to turn back,
    a short leading "Junior)" gets its "(" in front (HIR-540)."""
    depth = 0
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth:
                depth -= 1
                continue
            semi = t.rfind(";", 0, i)
            if semi != -1 and "(" not in t[semi:i] and ")" not in t[semi:i]:
                return _restore_lost_open(
                    t[:semi].rstrip() + " (" + t[semi + 1 : i].strip() + t[i:]
                )
            return _LOST_OPEN.sub(r"(\1)", t)
    return t


_ARBEITNOW = re.compile(r"\s+arbeitnow\b.*$", re.I)
_LEADING_NUMBER = re.compile(r"^#\d+\s+")
# A requisition id, and everything after it. The board's label row can glue a work mode to it
# ("HybridJob ID: 5566", HIR-592): that mode goes with the id.
_JOB_ID = re.compile(
    r"\s*[-|·,]?\s*(?:\b(?:remote|hybrid|on-?site)(?=(?:job|req|ref))|\b)"
    r"(?:job|req(?:uisition)?|ref(?:erence)?)\s*(?:id|no\.?|number|#)\s*[:#]?\s*\S+.*$",
    re.I,
)
_TRAILING_ID = re.compile(r"\s+#?[A-Z]{0,4}-?\d{5,}$")
# A link label the page scraper kept ("; opens tab", "(opens in a new window)", HIR-580).
_OPENS_TAB = re.compile(
    r"\s*[;,|·-]?\s*\(?opens\s+(?:in\s+)?(?:a\s+)?(?:new\s+)?(?:tab|window)\b.*$", re.I
)
# The whole title in one pair of quotes, with no quote inside (HIR-580).
_QUOTED = re.compile(r'^["“„]([^"“”„]+)["”“]$')

# A "c", "ca." or "Est." before the figure means "about" and goes with it ("c£95K", HIR-702).
_MONEY = re.compile(
    r"(?:\bup\s+to\s+|\b(?:c|ca|circa|est|estimated)\.?\s?|~\s?)?(?:[$€£]\s?\d|\b\d[\d.,]*\s?k?\s?(?:€|eur|usd|gbp|chf)\b|\b(?:eur|usd|gbp|chf)\s?\d)",
    re.I,
)

# Where a title's trailing pieces start. Spaced hyphens only: "AI-Engineer" is one word.
_SEPARATOR = re.compile(r"\s+(?:·|\||-{1,2}|–|—)\s*|\s*(?:·|\|)\s*|\s+(?:–|—)")

_BOARD = re.compile(
    r"^(?:view role|view job|apply now|apply|jobs? at\b.*|careers?(?: at\b.*)?|hiring now|new|"
    r"linkedin|indeed|stepstone|glassdoor|learn4good|xing|join|welcome to the jungle|neu)$"
    # a board's count of openings: "5 vacatures", "3 positions" (HIR-702)
    r"|^\d+\s+(?:vacatures?|vacancies|vacancy|positions?|openings?|stellen)$"
    r"|\b\d+\+?\s+(?:minutes?|hours?|days?|weeks?|months?)\s+ago\b",
    re.I,
)
_REQ_ID = re.compile(r"^(?:#|id\s*:?\s*)?[A-Z]{0,4}-?\d{4,}$", re.I)

# Words that say how or where, never what: a piece made only of these and place names is
# not part of the title.
_MODE_WORDS = re.compile(
    r"\b(?:remote|remotely|hybrid|on-?site|in-?office|office|home ?office|wfh|fully|first|friendly|"
    r"flexible|based|only|with|equity|w2|c2c|or|oder|and|und|in|within|from|anywhere|worldwide|global|"
    r"possible|days?|week|months?|asap|\d+%?)\b",
    re.I,
)
_EU_PLACES = (
    "Europe",
    "European Union",
    "EU",
    "EMEA",
    "DACH",
    "Germany",
    "Deutschland",
    "Austria",
    "Österreich",
    "Netherlands",
    "Nederland",
    "Belgium",
    "France",
    "Spain",
    "Portugal",
    "Italy",
    "Ireland",
    "Poland",
    "Sweden",
    "Denmark",
    "Finland",
    "Czechia",
    "Czech Republic",
    "Greece",
    "Romania",
    "Hungary",
    "Luxembourg",
    "Estonia",
    "Latvia",
    "Lithuania",
    "Croatia",
    "Bulgaria",
    "Slovakia",
    "Slovenia",
    "Cyprus",
    "Malta",
    "Paris",
    "Madrid",
    "Barcelona",
    "Lisbon",
    "Dublin",
    "Vienna",
    "Wien",
    "Zurich",
    "Zürich",
    "Cologne",
    "Köln",
    "Düsseldorf",
    "Stuttgart",
    "Leipzig",
    "Dresden",
    "Hannover",
    "Nuremberg",
    "Nürnberg",
    "Rotterdam",
    "Utrecht",
    "Eindhoven",
    "The Hague",
    "Brussels",
    "Copenhagen",
    "Stockholm",
    "Warsaw",
    "Prague",
    "Milan",
    "Rome",
    "Athens",
    "Helsinki",
    "Oslo",
    "Edinburgh",
    "Manchester",
    "Cambridge",
    "Oxford",
    "Toronto",
    "Montreal",
    "Vancouver",
    "Bangalore",
    "Bengaluru",
    "Tel Aviv",
    "Sydney",
    "Melbourne",
    "Tokyo",
    "Singapore",
    "Remote US",
    "Bay Area",
    "Silicon Valley",
    "Palo Alto",
    "Menlo Park",
    "Redwood City",
    "Denver",
    "Atlanta",
    "Washington",
    "Washington DC",
    "Pittsburgh",
    "Philadelphia",
    "Miami",
    "Dallas",
    "Houston",
    "San Diego",
    "Portland",
    "Raleigh",
    "Salt Lake City",
    "Phoenix",
    "Minneapolis",
)
_PLACE_NAMES = re.compile(
    r"(?<![\w.])(?:"
    + "|".join(
        re.escape(n)
        for n in sorted(
            {a for aliases in geo.CITIES.values() for a in aliases}
            | set(_EU_PLACES)
            | {"SF", "NY", "LA"},
            key=len,
            reverse=True,
        )
    )
    + r")(?!\w)",
    re.I,
)
# US state codes, in capitals only; the ones that are also a word ("IN", "OR", "ME") are left out.
_STATE_CODES = re.compile(
    r"(?<![\w.])(?-i:CA|NY|WA|MA|TX|IL|CO|NJ|GA|NC|VA|PA|FL|UT|AZ|MN|MI|OH|DC|MD|CT)(?!\w)"
)


# Legal-form endings a company name may or may not carry: "CADFEM Germany GmbH" and
# "CADFEM" name the same employer.
_LEGAL = re.compile(
    r"\b(?:gmbh|ag|se|kg|ug|mbh|co|llc|inc|ltd|limited|plc|bv|b\.v|nv|sa|sas|sarl|srl|spa|ab|as|oy|"
    r"corp|corporation|company|group|holding|holdings)\b\.?",
    re.I,
)


def _company_words(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", _LEGAL.sub(" ", name)).lower().split())


def _is_company(piece: str, company: str | None) -> bool:
    """The piece is the stored employer's name, give or take its legal form and a place
    ("CADFEM Germany GmbH" for CADFEM, HIR-592)."""
    if not company:
        return False
    want, got = _company_words(company), _company_words(piece)
    if not want or not got:
        return False
    if got == want:
        return True
    return got.startswith(want + " ") and _is_place_or_mode(got[len(want) :])


# "at <Company> <City>, <State>" at the end (HIR-592): what follows the last " at " is an
# employer and its place, never the job. Only when it ends in "<Place>, <State or place>",
# so "Head of AI at Scale" keeps its words.
_AT_PLACE = re.compile(r"\s+at\s+((?:(?!\sat\s).)+?)\s*,\s*([^,]+)$")
# "in <City>, <State>" or "in <City>" at the end (HIR-580): a board's place tail. Only when
# all of it is a named place, so "Data Scientist in Machine Learning" keeps its words.
_IN_PLACE = re.compile(r"\s+in\s+([^,]+(?:,\s*[^,]+)?)$")
# "at <the stored employer>" at the end (HIR-580): left once the place after it has gone.
_AT_TAIL = re.compile(r"\s+at\s+((?:(?!\sat\s).)+)$")


# A slogan after the title (HIR-702): "| Build AI That Ships", "— Power the Future of Travel",
# "| jij bouwt de AI in onze toepassingen". A piece of three or more words that opens like a
# sentence: a call to action, or a "you"/"we". A role's subtitle ("| NLP", "— Recommendations",
# "- Design Systems") is shorter or opens with a noun, and stays.
_SLOGAN = re.compile(
    r"^(?:build(?!\s+(?:systems?|tools?|tooling|infra\w*|release|&|and)\b)|power\s+(?:the|our|your)|"
    r"shape|join|help|make|create|transform|redefine|reinvent|solve|empower|accelerate|"
    r"revolutioni[sz]e|you|you'll|your|we|we're|our|jij|je|wij|du|wir|ihr|vous|nous)"
    r"\b\S*\s+\S+\s+\S+",
    re.I,
)
# learn4good writes "(" as ";" (HIR-702): "Machine Learning Engineer; Clinical AI" is
# "Machine Learning Engineer (Clinical AI)". Only one short last piece with no bracket in it.
_SEMI_PAREN = re.compile(r"^([^;]+?)\s*;\s*([^;()]{1,40})$")
# "<Employer>: <title>" at the start (HIR-702); only when it is the stored employer.
_COMPANY_PREFIX = re.compile(r"^([^:]{2,60}):\s+(.+)$")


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
    if _SLOGAN.match(piece):
        return True
    return not keep_places and _is_place_or_mode(piece)


# A piece opening with one of these says where or at what kind of employer, never what the job
# is: "in B2B SaaS AI Startup", "bei Acme", "for a fintech".
_PREPOSITION = re.compile(r"^(?:in|im|at|bei|für|fuer|for|with|mit|an|am|zu)\b", re.I)


def _is_subtitle(rest: str) -> bool:
    """What follows learn4good's gender marker is kept only when it reads as the role's own
    subtitle ("ML Engineering & MLOps", HIR-702 job 138): one piece, no comma (a comma list is
    the board's category list), not a place, work mode, salary or board badge in any wording
    ("Dresden oder remote", "Neu"), and not a "where / at what" phrase ("in B2B SaaS AI
    Startup"). Judged as if places were dropped, so a place never survives here even when the
    place rules read the title."""
    return bool(
        rest
        and "," not in rest
        and ";" not in rest
        and not _PREPOSITION.match(rest)
        and not _is_junk(rest, keep_places=False)
    )


def _ends_in_place(piece: str) -> bool:
    """A comma piece that is a place and nothing else: it names one, and the rest is work
    mode words. "Post-Training" and "Machine Learning" are not."""
    named = (
        _PLACE_NAMES.search(piece)
        or _STATE_CODES.search(piece)
        or geo._TITLE_NON_EU_COUNTRY.search(piece)
    )
    return bool(named) and _is_place_or_mode(piece)


def _strip_tail(title: str, keep_places: bool, company: str | None = None) -> str:
    while True:
        at = _AT_PLACE.search(title)
        # The word before the comma is the city, the piece after it a state or country:
        # "at Services LLC Seattle, WA".
        if (
            at
            and at.start() > 0
            and not keep_places
            and _ends_in_place(at[2])
            and any(_ends_in_place(" ".join(at[1].split()[-k:])) for k in (1, 2, 3))
        ):
            title = title[: at.start()].rstrip()
            continue
        inp = _IN_PLACE.search(title)
        if inp and inp.start() > 0 and not keep_places and _ends_in_place(inp[1]):
            title = title[: inp.start()].rstrip()
            continue
        at_tail = _AT_TAIL.search(title)
        if at_tail and at_tail.start() > 0 and _is_company(at_tail[1], company):
            title = title[: at_tail.start()].rstrip()
            continue
        paren = re.search(r"\s*\(([^()]*)\)\s*$", title)
        if (
            paren
            and paren.start() > 0
            and not re.fullmatch(_GENDER, paren[1].strip(), re.I)
            and _is_junk(paren[1], keep_places)
        ):
            title = title[: paren.start()].rstrip()
            continue
        last = None
        for m in _SEPARATOR.finditer(title):
            if m.start() > 0:
                last = m
        if last is not None and (
            _is_junk(title[last.end() :], keep_places) or _is_company(title[last.end() :], company)
        ):
            title = title[: last.start()].rstrip()
            continue
        # A trailing ", <place>" (HIR-592). Commas also start real subtitles
        # ("Research Scientist, Post-Training"), so only a named place goes.
        comma = re.search(r",\s*([^,]+)$", title)
        if comma and comma.start() > 0 and not keep_places and _ends_in_place(comma[1]):
            title = title[: comma.start()].rstrip()
            continue
        return title


def clean_title(
    title: str | None, keep_places: bool = False, company: str | None = None
) -> str | None:
    """The job title without the scraped junk around it. Pure; see the module docstring.

    keep_places keeps trailing places and work modes; everything else is still removed.
    One pass can uncover more junk (a closed bracket that turns out empty), so the passes
    repeat until nothing changes. company, the stored employer, lets a trailing " - <that
    company>" go."""
    if not title:
        return title
    t = _tidy_spaces(title)
    for _ in range(5):
        once = _clean_once(t, keep_places, company)
        if once == t:
            break
        t = once
    return t


def _clean_once(original: str, keep_places: bool, company: str | None = None) -> str:
    t = original
    quoted = _QUOTED.match(t)
    if quoted:
        t = quoted[1].strip()
    t = _OPENS_TAB.sub("", t)
    m = _SEMI_GENDER.search(t)
    if m:
        # What follows the marker is the board's category list ("; System Engineering/Admin,
        # Anwendungsentwicklung, …") unless it is one piece with no comma: then it is the
        # role's own subtitle ("; ML Engineering & MLOps", HIR-702 job 138) and stays.
        rest = m[2].strip(" ;")
        t = t[: m.start()] + f" ({re.sub(r'\s+', '', m[1]) if '/' in m[1] else m[1]})"
        if _is_subtitle(rest):
            t += f" - {rest}"
        t = _restore_lost_open(t)
    else:
        semi = _SEMI_PAREN.match(t)
        if semi and len(semi[2].split()) <= 4:
            t = f"{semi[1]} ({semi[2].strip()})"
    t = _ARBEITNOW.sub("", t)
    t = _LEADING_NUMBER.sub("", t)
    prefix = _COMPANY_PREFIX.match(t)
    if prefix and _is_company(prefix[1], company):
        t = prefix[2]
    t = _JOB_ID.sub("", t)
    money = _MONEY.search(t)
    if money and money.start() > 0:
        t = _drop_glued_company(t[: money.start()], company)
    t = t.strip(" -–—|·,;:/*")
    t = _strip_tail(t, keep_places, company)
    t = _TRAILING_ID.sub("", t)
    t = t.strip(" -–—|·,;:/*")
    if t.count("(") > t.count(")"):
        t = _OPEN_LEVEL.sub(r"(\1) ", t, count=1) if _OPEN_LEVEL.match(t) else t + ")"
    t = " ".join(t.split())
    return t if len(t) >= 3 else original


def _drop_glued_company(t: str, company: str | None) -> str:
    """Before a salary, a board writes the employer straight after the title with no separator
    ("Machine Learning Engineer Flohealth Est. £125,000", HIR-702 job 2737). Only there, and
    only the stored employer's name (spaces and case aside), goes; elsewhere a company glued to
    the end stays (see the module docstring)."""
    want = _company_words(company or "").replace(" ", "")
    words = t.split()
    if not want:
        return t
    for k in (1, 2, 3):
        if k < len(words) and re.sub(r"\W", "", "".join(words[-k:]).lower()) == want:
            return " ".join(words[:-k])
    return t


def _placed(location_raw: str | None, title: str | None, text: str | None) -> tuple:
    """Everything the place rules read from a title, for one posting."""
    return (
        geo.places_of(location_raw, title, text),
        geo.is_remote_eu(location_raw, title, text),
        geo.title_restricts_to_non_eu(title),
        geo.text_ties_to_non_eu(title, text),
    )


def stored_title(
    location_raw: str | None, title: str | None, text: str | None, company: str | None = None
) -> str | None:
    """The title to store for a posting: `clean_title`, unless that would change where the
    place rules put the posting; then the least tidying that does not."""
    if not title:
        return title
    before = _placed(location_raw, title, text)
    for candidate in (
        clean_title(title, company=company),
        clean_title(title, keep_places=True, company=company),
    ):
        if candidate == title or _placed(location_raw, candidate, text) == before:
            return candidate
    return _tidy_spaces(title)
