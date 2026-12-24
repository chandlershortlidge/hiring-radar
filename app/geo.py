"""Map a source's free-text location to one of the places we track: a city, or EU-remote.

Does: recognize the tracked cities (and their common spellings) inside a location string;
recognize remote postings a Berlin resident can take ("Remote (EU)"); say which places
are active. A posting can name several tracked cities ("Berlin; Munich"): `places_of`
returns all of them, `place_of` the first, which is what `job.city` holds (HIR-289).

A city can be tracked without being active. `city_of` recognizes every tracked city (manual
adds keep their real city). Only ACTIVE_CITIES pass the ingest and discover-boards filters
(`active_place`). Active means collected: the list is app/scope.py's, and it holds the
live places and the incubating ones alike (HIR-395). Nothing in this module tells the two
apart, because collection does not; what the public may see is app/queries.py's business.
The scope is Germany, EU-remote, and the cities Chandler has turned on:
San Francisco became active on 2026-11-03 once the held-out eval passed (DECISIONS
2026-11-03, HIR-12), and New York on 2026-11-03 as the first city launched end to end
without a human step (DECISIONS 2026-11-03, HIR-132). Hamburg, Frankfurt and Munich became
active on 2026-11-08, the three cities Chandler named in HIR-165, each launched by that same
automated path. Austin, Boston, London and Amsterdam became active on 2026-11-19, the four
Chandler named in HIR-252; Seattle, Los Angeles, Chicago and San Jose on 2026-11-19 too,
the four named in HIR-302. Turning on a city Chandler has not named is still on the AGENTS.md stop list.

EU-remote (DECISIONS 2026-10-26): a remote posting counts when its location names an
EU-wide region or Germany ("Remote (EMEA)", "Leipzig, Germany (remote)"), or names no
region at all ("Remote", "Anywhere") and the description does not restrict it to a non-EU
country. Both phrasings of that restriction count — imperative ("candidates must be
located in the US") and declarative, the shape a LOCATION section writes ("Remote within
the United States.") — always anchored on a named non-EU country (HIR-109).
A remote posting tied to one other country ("Remote – Spain", "Remote, US") does
not count: it usually needs residence or an employer entity there, and so does the same
location written in parts ("Remote; United States", "Canada | Remote"; HIR-511). A city match wins:
"Berlin or remote" is Berlin. When the location is empty (a careers page without
JSON-LD), the title and strong phrases in the description ("fully remote", "remote-first")
stand in for it.

The title outranks the location for one thing (HIR-455): a title that ties the remote job
to a country or region outside the EU ("... - Remote - USA", "(Brazil only)", "Remote,
Switzerland", "Remote - APAC"; HIR-510 widened the list from six) is never
EU-remote, whatever the location says. An aggregator's location is not the employer's:
JobLeads' German site files a US-only posting under a German town, and the remote flag
beside it then read as "remote, Germany". A title that also names an EU-wide region
("Remote, US or Europe") is left to the location as before.

The posting's own text outranks the location too, for the statements only a job tied to
one non-EU country makes (HIR-534): a UK office to attend, the right to work in the UK, a
US security clearance, arbeitnow's "Find Jobs in United Kingdom" footer; and pay in pounds
or Swiss francs when nothing in the posting names Europe. These jobs had been stored under
a location an adapter filled in ("Remote (Germany)"), which is why the location could not
decide them. The residence sentence above ("candidates must be based in United Kingdom")
is read the same way, whatever the location says, when the sentence names no EU-wide region
(HIR-589: an Ashby "Remote, Europe" had kept a UK-only job in Remote (EU)). A remote posting
that names its own office in a tracked city ("our office in
Berlin Schöneberg") counts under that city.

Does NOT: geocode, handle cities we don't track (returns None), or read time-zone overlap
requirements ("5h overlap with PST" still counts as remote). Work done in a US time zone
("remote work in the PST zone") and US citizen status ("requires USC status") are read as
non-EU evidence (HIR-700).

A posting that requires set office time ("40% Mindest-Präsenz im Büro", "2 days per week in
the office") is hybrid, not EU-remote, and a 401(k) or pay in pounds ties a posting to the US
or UK unless Europe is named as a place for the hire, not as the company's footprint or in
arbeitnow's footer (HIR-743).

HIR-769: Monster's and CareerBuilder's .com sites are US-only like JobLeads' /us/ site;
"authorization to work in the USA" and a pay range "across all U.S. locations" tie a posting
to the US; remote work offered only as a benefit ("100% remote work option during
pregnancy") does not make a job remote; "Hamburg or remote" in the text is Hamburg; and
Amazon's per-city pay lines ("Boston, MA, USA - 129,000.00 USD Annually") add their cities.

HIR-779: office time written "in-office 3–4 days a week" is set office time, and a metro
area the hire must live in ("based in the NYC metro area") is the job's city; a city posting
whose text says "fully remote … candidates based in the UK or Europe" is Remote (EU) too.

HIR-498 (Chandler, 2026-12-14): a remote job open only to people living in Germany ("remote
within Germany", "100 % remote innerhalb von Deutschland", "residency in Germany") is listed
under Berlin, Hamburg, Frankfurt and Munich, and not under Remote (EU). A sentence that names
another country or a wider region beside Germany ("Germany or the UK", "remote (DACH)") is not
Germany-only and is read as before.

HIR-820: more wordings of a remote US job ("Remote, United States", "this remote US role"),
whose Vaia or Jooble town is the search's; a New York in a list of US states is the state; a
role "based at our headquarters in McLean, Virginia" is there, whatever town the board gives;
and "based in one of several offices including …" lists the cities of the job.

HIR-939: a town we do not track at the end of an Arbeitnow link, or "hybrid work from
Leipzig" in the text, outranks a city the posting never names; us.trabajo.org is a US-only
site; a "📍 Hamburg" or "Standort(e): Berlin, …" line names a remote posting's own cities; and
"based in or near San Francisco, New York, or …" lists the cities of the job.

HIR-1000: a city posting whose text says the role is "fully remote within the European time
zone" or "remote in any location of choice in Europe" is Remote (EU) too.

HIR-1131: "an einem unserer deutschen Standorte in …" and Amazon's "USA, NY, New York - …"
pay lines list the cities of the job; "a Remote full-time role" is a remote job; and a role
"available in Carlsbad, California; Lafayette, Indiana; …" is there, not in the board's city.

HIR-655: a city list in the title after the role ("… - Hybrid, Berlin/Frankfurt"), a multi-city
run in a StepStone link ("…-Berlin-Dresden-…-Frankfurt-Hamburg-…-Muenchen-u-a-…"), and a
"Location: EU\\n(Remote)" or "Remote-First … work from anywhere in the EU" posting beside a city
all add their places; a bare city-only footer at the end of a posting is ignored.

A city a job board gave that the posting itself never names (`unnamed_cities`, HIR-700) is
taken off by the JSearch adapter before this module sees the location; `places_of` itself
still trusts a location that comes from the employer's own board.

Invariant: pure; matching is case-insensitive on whole words.
"""

import re
import urllib.parse

from app import scope

# "new york" already covers "New York City" and "New York, NY" (whole-word match inside a
# longer string), so only the spellings it does not cover are listed. Bare "ny" is
# deliberately absent: it would tag the whole state, so "Rochester, NY" would read as NYC.
CITIES: dict[str, tuple[str, ...]] = {
    "Berlin": ("berlin",),
    "San Francisco": ("san francisco", "sf bay area", "bay area", "south san francisco"),
    "New York": ("new york", "nyc", "manhattan", "brooklyn"),
    "Hamburg": ("hamburg",),
    "Frankfurt": ("frankfurt",),
    "Munich": ("munich", "münchen", "muenchen"),
    "Austin": ("austin",),
    "Boston": ("boston", "cambridge, ma", "cambridge, massachusetts"),
    "London": ("london",),
    "Amsterdam": ("amsterdam",),
    # HIR-302. Bellevue and Redmond only with their state: both names exist elsewhere in
    # the US. Never a bare "LA": "LA" alone is also Louisiana's code and a word in Spanish
    # and French. San Jose holds the South Bay towns; "Bay Area" alone stays San Francisco.
    "Seattle": (
        "seattle",
        "bellevue, wa",
        "bellevue, washington",
        "redmond, wa",
        "redmond, washington",
    ),
    "Los Angeles": ("los angeles", "la, ca", "santa monica"),
    "Chicago": ("chicago",),
    "San Jose": ("san jose", "santa clara", "sunnyvale", "mountain view", "palo alto", "cupertino"),
}

REMOTE_EU = "Remote (EU)"

# Every collected place, live or incubating (HIR-395). The list and each place's state are
# app/scope.py's; a city is switched on, in either state, there.
ACTIVE_CITIES: tuple[str, ...] = scope.places()

# The day each active place started being collected (HIR-232). A place's first weeks hold
# every posting that was already open on that day, all "first seen" at once, so nothing
# that compares two periods may use a period that starts before this date. A newly launched
# city gets its launch day here; tests/test_geo.py fails while an active place has none.
COLLECTING_SINCE: dict[str, str] = {
    "Berlin": "2026-10-18",  # the first live polls
    REMOTE_EU: "2026-10-26",  # DECISIONS 2026-10-26
    "San Francisco": "2026-11-03",  # HIR-12
    "New York": "2026-11-03",  # HIR-132
    "Hamburg": "2026-11-08",  # HIR-165
    "Frankfurt": "2026-11-08",
    "Munich": "2026-11-08",
    "Austin": "2026-11-19",  # HIR-252
    "Boston": "2026-11-19",
    "London": "2026-11-19",
    "Amsterdam": "2026-11-19",
    "Seattle": "2026-11-19",  # HIR-302
    "Los Angeles": "2026-11-19",
    "Chicago": "2026-11-19",
    "San Jose": "2026-11-19",
}

# The region whose daily collection covers each active place (HIR-369): Europe's runs at
# 07:00 Berlin, the US's at 07:00 New York. A newly launched city gets its region here;
# tests/test_geo.py fails while an active place has none.
EUROPE, US = "europe", "us"
REGIONS: tuple[str, ...] = (EUROPE, US)
REGION_OF: dict[str, str] = {
    "Berlin": EUROPE,
    REMOTE_EU: EUROPE,
    "Hamburg": EUROPE,
    "Frankfurt": EUROPE,
    "Munich": EUROPE,
    "London": EUROPE,
    "Amsterdam": EUROPE,
    "San Francisco": US,
    "New York": US,
    "Austin": US,
    "Boston": US,
    "Seattle": US,
    "Los Angeles": US,
    "Chicago": US,
    "San Jose": US,
}


def region_places(region: str) -> list[str]:
    """The active places a region's collection covers, in ACTIVE_CITIES order."""
    return [p for p in ACTIVE_CITIES if REGION_OF.get(p) == region]


# Places that share a tracked city's name (HIR-252). Each is a lookbehind and lookahead
# wrapped around the city's match: "London, Ontario", "London, ON" and "New London, CT" are
# not London. The province code is matched in capitals only, so "London, on-site" stays
# London. A bare "London, Canada" is excluded too; listing offices as "London, Canada, US"
# would lose London, which is rarer than the Ontario city.
_NOT_THIS_CITY: dict[str, tuple[str, str]] = {
    "London": (r"(?<!new )", r"(?!,?\s*(?:(?-i:ON)\b|ontario\b|canada\b))"),
    # HIR-302: San José in Costa Rica (a tech hub of its own) and in the Philippines, the
    # towns called "San Jose del ...", and Santa Clara in Cuba are not San Jose; Costa
    # Rica's code is matched in capitals only. Los Ángeles in Chile is not Los Angeles.
    "San Jose": ("", r"(?!\s+del\b)(?!,?\s*(?:(?-i:CR)\b|costa rica\b|philippines\b|cuba\b))"),
    "Los Angeles": ("", r"(?!,?\s*chile\b)"),
}

# "San Jose, CA (Bay Area)" is San Jose, not San Francisco too (HIR-302): when a posting
# names San Jose, San Francisco counts only if the posting still names it once its Bay
# Area wording ("Bay Area", "SF Bay Area", "San Francisco Bay Area") is set aside.
_BAY_AREA = re.compile(r"\b(?:san francisco |sf )?bay area\b", re.I)

_PATTERNS = {
    city: re.compile(
        _NOT_THIS_CITY.get(city, ("", ""))[0]
        + r"\b("
        + "|".join(re.escape(a) for a in aliases)
        + r")\b"
        + _NOT_THIS_CITY.get(city, ("", ""))[1],
        re.I,
    )
    for city, aliases in CITIES.items()
}

_REMOTE = re.compile(
    r"\b(remote|remotely|home ?office|work from home|wfh|telecommute|anywhere|worldwide)\b", re.I
)

# Regions a Berlin resident can work remotely from. DACH and Germany are subsets of that.
_EU_WIDE = re.compile(
    r"\b(europe|european|eu|eea|emea|dach|cet|cest|germany|deutschland|deutschlandweit|bundesweit)\b",
    re.I,
)

# Words that carry no region: what is left of "Fully remote / work from anywhere" after
# removing them is nothing, so that is a no-region remote posting.
_FILLER = frozenset(
    """
remote remotely fully full 100 first friendly only based position role job work working from home office
homeoffice wfh telecommute anywhere worldwide global globally international distributed or and in
within the any location locations ok possible hybrid flexible timezone timezones time zone zones
""".split()
)

# Countries a residence sentence can name to put a posting out of reach. No EU region is
# on this list: matching it only ever makes a posting drop out.
_NON_EU_COUNTRY = (
    r"(?:US|U\.S\.|USA|U\.S\.A\.|United States|Canada|North America"
    r"|Latin America|LATAM|India|UK|United Kingdom)(?!\w)"
)

# A description restricting a no-region remote posting to a non-EU country, in either of
# the shapes postings write it (HIR-109): imperative ("candidates must be located in the
# US") and declarative, which is what a LOCATION section uses ("Remote within the United
# States.", "This role is based in Canada"). Every branch is anchored on a named country,
# so "remote within your timezone" never trips it.
# Kept narrow, because none of these says where you live: "US-based company"; a bare
# company fact ("Acme is based in the United States" — the declarative branches need a
# remote/job/person subject, or a LOCATION line of its own); a USD salary band; "visa
# sponsorship is not available"; "overlap with PST".
_NON_EU_ONLY = re.compile(
    r"\b(?:must|need to|needs to|required to|should)\s+(?:be\s+)?"
    r"(?:located|based|resid\w*|living|live)\s+in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    + r"|\bremote\s+(?:with)?in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    + r"|\bremote\s+from\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    + r"|(?:^|(?<=[.\n]))\s*(?:based|located)\s+in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    + r"|\b(?:roles?|position|job|candidates?|applicants?|hires?|you)\b[^.;\n]{0,30}?"
    r"\b(?:based|located|residing)\s+in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    # HIR-769: "permanent authorization to work in the USA" (LRS, job 3878).
    + r"|\bauthori[sz](?:ed|ation) to work in the (?:USA|US|U\.S\.A?\.?|United States)(?!\w)"
    + r"|\b(?-i:US|U\.S\.|USA)[- ]only\b"
    + r"|\b(?-i:US|U\.S\.) (?:citizens?|residents?|persons?)\b",
    re.I,
)

# Countries and regions outside the EU a title can tie a remote job to (HIR-455, widened in
# HIR-510: the first list was only the six the description rule names, so "Remote -
# Australia" kept its tag). The countries remote postings tie themselves to, plus the
# regions. Names that are also a first name or a word ("Chad", "Jordan") are left out;
# "Georgia" stays, because the US state is outside the EU too. Europe outside the EU
# counts: a Switzerland- or Norway-only job is not one a Berlin resident can take.
_TITLE_NON_EU_NAMES = (
    # Europe outside the EU
    "United Kingdom",
    "Great Britain",
    "England",
    "Scotland",
    "Wales",
    "Northern Ireland",
    "Switzerland",
    "Norway",
    "Iceland",
    "Liechtenstein",
    "Ukraine",
    "Serbia",
    "Albania",
    "Bosnia",
    "Montenegro",
    "North Macedonia",
    "Macedonia",
    "Kosovo",
    "Moldova",
    "Belarus",
    "Russia",
    "Turkey",
    "Türkiye",
    "Turkiye",
    "Georgia",
    "Armenia",
    "Azerbaijan",
    # The Americas
    "United States",
    "North America",
    "Latin America",
    "South America",
    "Central America",
    "Americas",
    "Canada",
    "Mexico",
    "Brazil",
    "Argentina",
    "Chile",
    "Colombia",
    "Peru",
    "Uruguay",
    "Paraguay",
    "Bolivia",
    "Ecuador",
    "Venezuela",
    "Costa Rica",
    "Panama",
    "Guatemala",
    "Honduras",
    "El Salvador",
    "Nicaragua",
    "Cuba",
    "Dominican Republic",
    "Puerto Rico",
    "Jamaica",
    "Trinidad",
    # Asia and the Pacific
    "Asia",
    "Asia Pacific",
    "Asia-Pacific",
    "Oceania",
    "Australia",
    "New Zealand",
    "India",
    "Pakistan",
    "Bangladesh",
    "Sri Lanka",
    "Nepal",
    "China",
    "Hong Kong",
    "Taiwan",
    "Japan",
    "South Korea",
    "Korea",
    "Singapore",
    "Malaysia",
    "Indonesia",
    "Philippines",
    "Thailand",
    "Vietnam",
    "Viet Nam",
    "Cambodia",
    "Kazakhstan",
    "Uzbekistan",
    # The Middle East and Africa
    "Middle East",
    "Israel",
    "United Arab Emirates",
    "Dubai",
    "Saudi Arabia",
    "Qatar",
    "Bahrain",
    "Kuwait",
    "Oman",
    "Lebanon",
    "Egypt",
    "Africa",
    "South Africa",
    "Nigeria",
    "Kenya",
    "Ghana",
    "Morocco",
    "Tunisia",
    "Algeria",
    "Ethiopia",
    "Rwanda",
    "Uganda",
    "Tanzania",
)
# Short forms count in capitals only: a title is not a residence sentence, and "Join us"
# or "Contact us" must not read as the United States.
_TITLE_NON_EU_SHORT = (
    "USA",
    "US",
    r"U\.S\.A\.",
    r"U\.S\.",
    "UK",
    "LATAM",
    "APAC",
    "MENA",
    "UAE",
    "KSA",
    "ANZ",
    "NZ",
)
_TITLE_NON_EU_COUNTRY = re.compile(
    r"(?<![\w.])(?:(?-i:"
    + "|".join(_TITLE_NON_EU_SHORT)
    + r")|"
    + "|".join(re.escape(n) for n in sorted(_TITLE_NON_EU_NAMES, key=len, reverse=True))
    + r")(?!\w)",
    re.I,
)
_ONLY = re.compile(r"\bonly\b", re.I)

# Non-EU evidence in a posting's own text (HIR-534). Unlike the residence sentence above,
# which is read only when the location names no region, this is read whatever the location
# says: the jobs it was written for were stored under a location an adapter had filled in
# ("Remote (Germany)" from arbeitnow's German-facing feed, an Ashby country list), so the
# location was the one thing that could not be trusted. Each branch is a statement only a
# job tied to that country makes:
#   - arbeitnow's per-country footer ("Find Jobs in United Kingdom on Arbeitnow");
#   - a UK office the hire must attend some days a week;
#   - the right to work in the UK, or UK security clearance;
#   - a US security clearance (or a Secret / TS/SCI one) and US citizenship;
#   - "Remote - USA" written into the text, and "Remote (India preferred)".
# A sentence that also names an EU-wide region or Germany ("right to work in the UK or the
# EU") is not evidence: the job is open to the EU too.
_NON_EU_NAME = _TITLE_NON_EU_COUNTRY.pattern
_UK = r"(?:(?-i:UK|U\.K\.)|United Kingdom|Great Britain|Britain|England|Scotland|London)"
# HIR-779: "3–4 days" is written with an en dash as often as a hyphen.
# HIR-443: exclude 0 so "0 office days a week" is never treated as required office time.
_DAY_COUNT = (
    r"(?:[1-9]|one|two|three|four|five)(?:\s*(?:-|–|—|to|or)\s*(?:[1-9]|two|three|four|five))?"
)
_DAYS = _DAY_COUNT + r"\s+days?\b"
_AT_LEAST = r"(?:(?:at\s+least|a\s+minimum\s+of|minimum)\s+)?"
_FOR_AT_LEAST = r"(?:for\s+)?" + _AT_LEAST
_PER_WEEK_EN = r"\s*(?:/\s*|(?:a|per|each|every)\s+)week\b"
_PER_WEEK_ANY = r"(?:\s*/\s*|\s+(?:a|per|each|every|pro|die|je|in\s+der)\s+)(?:week|woche)\b"
# HIR-700: Tekfortune's "remote or hybrid work in the PST zone … requires USC status", job
# 3302. Work done in a US time zone (not an overlap with one, which EU teams ask for too),
# US citizen status ("USC"), and US work authorisation.
_US_ZONE_OR_STATUS = (
    r"\b(?:in|within)\s+(?:the\s+|a\s+)?(?-i:PST|PDT|PT|EST|EDT|ET|CST|CDT|CT|MST|MDT|MT)"
    r"\s+(?:time\s*)?zones?\b"
    r"|\b(?:in|within)\s+(?:the\s+|a\s+)?(?:(?-i:US|U\.S\.)|Pacific|Eastern|Central|Mountain)"
    r"\s+(?:standard\s+)?time\s*zones?\b"
    r"|\b(?-i:USC)\s+(?:status|only|citizens?|or\s+(?-i:GC))\b"
    r"|(?<![\w.])(?-i:US|U\.S\.)\s+work\s+authori[sz]ation\b"
    r"|\bwork\s+authori[sz]ation\s+(?:in|for)\s+the\s+(?:(?-i:US|U\.S\.)|United States)(?!\w)"
)
_NON_EU_EVIDENCE = re.compile(
    r"\bfind jobs in (?:the )?"
    + _NON_EU_NAME
    + r"\s+on arbeitnow\b"
    + r"|\b"
    + _UK
    + r"\s+office\b[^.\n]{0,60}?\b"
    + _DAYS
    + r"|\b"
    + _DAYS
    + r"[^.\n]{0,40}?\b(?:in|at|from)\s+(?:our|the)\s+"
    + _UK
    + r"\s+office\b"
    + r"|\b(?:right|eligib\w*|authori[sz]\w*|entitle\w*|permission)\s+to\s+work\s+in\s+(?:the\s+)?"
    r"(?:(?-i:UK|U\.K\.)|United Kingdom|Great Britain|Britain)(?!\w)"
    + r"|\b(?-i:UK|U\.K\.)\s+security\s+clearance\b"
    + r"|(?<![\w.])(?-i:US|U\.S\.)\s+(?:government\s+|security\s+|secret\s+)*clearance\b"
    + r"|\b(?:active|current)\s+(?:top\s+secret|secret|TS/SCI)\b[^.\n]{0,40}?\bclearance\b"
    + r"|\bTS/SCI\b"
    + r"|(?<![\w.])(?-i:US|U\.S\.)\s+citizenship\b"
    + r"|\bremote\s*[-–—,]\s*(?:(?-i:USA|US|U\.S\.)|United States)(?![\w-])"
    # HIR-647: "Remote United States" with nothing between (a JoinStartup header), and the
    # US tax status a staffing posting hires on ("Looking for W2 candidates", "W-2 only").
    + r"|\bremote\s+United States(?!(?-i:[a-z]))"
    + r"|(?<![\w-])(?-i:W-?2)\s+(?:candidates?|only|employees?|employment|contracts?|consultants?|basis)\b"
    + r"|\b(?:on|via)\s+(?:an?\s+)?(?-i:W-?2)(?![\w-])"
    # A UK degree grade ("a minimum 2.1 Bachelor's degree", "2:1 degree", HIR Dec 6: Reply's
    # graduate role, filed as Remote (EU)) is how UK employers write a degree requirement.
    + r"|\b2[.:]1\s+(?:\w+'?s?\s+){0,2}degree\b|\bminimum\s+(?:of\s+)?(?:an?\s+)?2[.:]1\b"
    + r"|\bremote\b[^.\n]{0,15}?\(\s*"
    + _NON_EU_NAME
    + r"\s+(?:preferred|only)\b"
    + r"|"
    + _US_ZONE_OR_STATUS
    # HIR-769: a pay range "for new hires of this position across all U.S. locations" (LRS,
    # jobs 3882 and 3878): the range covers every place the job may be done, all in the US.
    + r"|\bacross\s+all\s+(?-i:US|U\.S\.)\s+locations\b"
    # HIR-805: "We are currently looking for a Senior AI Engineer to join us remotely in the
    # UK" (Datapao, job 4149): remote work in one country outside the EU. A sentence that
    # offers Europe beside it ("remotely in the UK or the EU") is not evidence, as above.
    + r"|\bremotely\s+(?:with)?in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY
    # HIR-820: "In this remote US role" (Twilio, job 4017), and "U.S. employees may live in any
    # of the 50 United States" (Zillow, job 4174).
    + r"|\bremote\s+(?-i:US|U\.S\.)\s+(?:position|role|job|opportunity)\b"
    + r"|\blive\s+in\s+any\s+of\s+the\s+(?:50|fifty)\s+(?:United\s+|(?-i:US|U\.S\.)\s+)?states\b"
    # HIR-743: "We offer relocation assistance to San Francisco" (fal, job 1588): the job is
    # done where the hire moves to.
    + r"|\brelocat\w*\s+(?:assistance\s+|support\s+|package\s+|help\s+)?to\s+(?:"
    + "|".join(re.escape(a) for c, al in CITIES.items() if REGION_OF.get(c) != EUROPE for a in al)
    + r"|"
    + _NON_EU_NAME
    + r")(?!\w)",
    re.I,
)

# The HIR-700 branches on their own, so the stored-job repair can tell what is new.
US_ZONE_OR_STATUS = re.compile(_US_ZONE_OR_STATUS, re.I)
# The HIR-805 branch on its own, for the same reason.
REMOTELY_IN_NON_EU = re.compile(r"\bremotely\s+(?:with)?in\s+(?:the\s+)?" + _NON_EU_COUNTRY, re.I)

# Pay in pounds or Swiss francs (HIR-534). Weaker than the evidence above — a UK company can
# hire across Europe and quote pounds — so it counts only when neither the title nor the
# text names an EU-wide region or Germany. Dollars are not on it: EU companies quote USD too,
# and DECISIONS 2026-10-26 (HIR-109) keeps a USD band out of the residence evidence.
_NON_EU_PAY = re.compile(r"£\s?\d|(?<![\w.])(?-i:GBP|CHF)(?!\w)", re.I)

# A US retirement plan, 401(k) (HIR-647: Motus, Netflix and Skadden came in as Remote (EU)
# with "401k program with company match" and nothing naming Europe). Weak in the same way as
# pay in pounds — a US company hiring across Europe may list its US benefits — so it counts
# under the same condition: the title and text name no EU-wide region or Germany, and the
# posting is not worldwide remote.
_US_BENEFIT = re.compile(r"\b401\s?\(?\s?k\s?\)?(?!\w)", re.I)

# A remote posting that names its own office in a tracked city ("our office in Berlin
# Schöneberg") counts under that city, the way "Berlin or remote" is Berlin (HIR-534). The
# singular "office" and an article in front keep a company's list of offices ("offices in
# Berlin, London and NYC") out of it.
_OFFICE_IN = re.compile(
    r"\b(?:our|the|an?)\s+(?:\w+\s+)?office\s+in\s+(?:the\s+(?:heart|centre|center)\s+of\s+)?"
    r"(?:central\s+)?([^.;\n]{1,40})",
    re.I,
)

# A posting open to remote workers anywhere in the world (HIR-575). Chandler, 2026-12-02:
# worldwide remote counts as Remote (EU), because a candidate in the EU can take the job.
# So a board fact (arbeitnow's "Find Jobs in United Kingdom" footer) or pay in pounds does
# not take the tag off such a posting; a residence rule in its text ("must be based in the
# UK", a US clearance) still does. The phrases are the ones stored postings write: GitLab's
# "Remote-Global" and "hires new team members in countries around the world", Tether's
# "100% Remote Worldwide" and "working remotely from every corner of the world", Zone &
# Co's "fully remote, global team". A company's "customers worldwide" is not on it.
_WORLDWIDE_REMOTE = re.compile(
    r"\bremote[\s-]*global\b"
    r"|\bremote\s*[-–—,(]?\s*(?:worldwide|anywhere in the world)\b"
    r"|\bremotely\s+from\s+(?:every\s+corner\s+of\s+the\s+world|anywhere\s+in\s+the\s+world)\b"
    r"|\b(?:work|working)\s+from\s+anywhere\s+in\s+the\s+world\b"
    r"|\bhires?\s+(?:new\s+)?team\s+members\s+in\s+countries\s+around\s+the\s+world\b"
    r"|\bfully\s+remote,?\s+(?:and\s+)?global\s+team\b"
    # HIR-806: Will Werk's "100% remote werken, wereldwijd" (job 4112).
    r"|\bremote\s+werken,?\s+(?:vanuit\s+)?wereldwijd\b",
    re.I,
)

# The arbeitnow country footer: what the board is, not where the job may be done.
_BOARD_FOOTER = re.compile(r"^find jobs in\b", re.I)


# Description phrases strong enough to stand in for an empty location. Plain "remote" is
# not: hybrid postings say "remote days".
_STRONG_REMOTE_TEXT = re.compile(
    r"\b(fully remote|100\s?% remote|remote[- ]first|remote[- ]only|work from anywhere|fully distributed)\b",
    re.I,
)

# Remote work offered as a benefit for a stretch of life, not as how the job is done
# (HIR-769: Helsing's "100% remote work option during pregnancy", job 3905, an office job
# that came in as Remote (EU)). The whole line or sentence holding it is set aside.
_REMOTE_BENEFIT = re.compile(
    r"\b(?:remote|remotely|work from home|home ?office)\b[^.;\n]{0,40}?\b(?:during|while|throughout)"
    r"\s+(?:your\s+|the\s+)?(?:pregnan\w*|maternity|paternity|parental\s+leave|return\s+from)",
    re.I,
)


def _without_remote_benefits(text: str | None) -> str:
    """The text with every line or sentence that offers remote work as a benefit for a
    stretch of life (`_REMOTE_BENEFIT`) left out."""
    return " ".join(s for s in _SENTENCE.split(text or "") if not _REMOTE_BENEFIT.search(s))


def remote_only_as_benefit(text: str | None) -> bool:
    """Does the text mention remote work only as a benefit for a stretch of life, such as
    pregnancy (HIR-769)? Then a bare "Remote" beside it is the board's reading, not the
    employer's: Helsing's office role, job 3905, says nothing else about remote work."""
    return bool(
        text and _REMOTE_BENEFIT.search(text) and not _REMOTE.search(_without_remote_benefits(text))
    )


# A posting that says the job is done in the office only (HIR-718: Air Apps' "This is a
# fully onsite position, based at our office in Lisbon", job 3071, came in as "Remote
# (Germany)" from a search). Not after "not": "this is not a fully on-site role".
_ONSITE_ONLY = re.compile(
    r"(?<!\bnot\s)(?<!\bnot\sa\s)\b(?:fully|100\s?%|entirely)\s+on[- ]?site\b"
    r"|\bon[- ]?site\s+only\b",
    re.I,
)

# A location line or heading that says the job is on site (HIR-774: Clera's "LOCATION\n\nOn-site.
# The primary location was not provided.", job 4006, came in as a bare "Remote"). The word
# "location" must be set off from "on-site" by a colon or dash, a line break or a wide gap, so
# a sentence such as "lunch at our location on site" does not count; nor does a line that
# offers remote work beside it ("Location: On-site or remote").
_ONSITE_LOCATION = re.compile(
    r"\blocation(?:[ \t]*[:\u2013\u2014|-][ \t]*\n?\s*|[ \t]*\n\s*|[ \t]{2,})on[- ]?site\b"
    r"(?!\s*(?:or|/|,|&|and|\+|-)\s*(?:remote|hybrid|home))",
    re.I,
)


# A posting that requires set time in an office is hybrid, not Remote (EU) (HIR-743):
# BaFin's "Mobiles Arbeiten mit grds. 40% Mindest-Präsenz im Büro" (job 2638), Grabarz &
# Partner's "hybrides Arbeiten (50 % Büro …, 50 % Remote …)" (875), Passion for People's
# "Die anderen 50% sollte man in der Zentrale in Frankfurt am Main … sein" (389), QuBit's
# "ein Tag pro Woche im Raum Bern" (2723), Medwing's "2 days per week in the office" (1028).
# Three shapes: a share of time ("40% … im Büro"), a number of days a week in an office or
# on site, and the words for a minimum presence ("Mindest-Präsenz", "Präsenzpflicht").
# "Home office" / "Homeoffice" is remote work, never an office; and a sentence that makes the
# office optional ("you can work from our Berlin office 2 days a week", "bis zu") is not a
# requirement.
_OFFICE_WORD = r"(?:büro|office|zentrale|präsenz|hq|headquarters|on[- ]?site|vor\s+ort|raum\s+\w+)"
_DAYS_DE = (
    r"(?:[1-9]|eine?n?|zwei|drei|vier|fünf)"
    r"(?:\s*(?:-|bis|oder)\s*(?:[1-9]|zwei|drei|vier|fünf))?\s+tage?n?\b"
)
_OFFICE_SHARE = re.compile(
    r"\b(?:mindest-?\s?präsenz|präsenzpflicht|anwesenheitspflicht|präsenztage?)\b"
    r"|\bminimum\s+(?:office\s+)?(?:presence|attendance)\b"
    r"|\b\d{1,3}\s?%(?!\s*(?:remote|home|from\s+home|mobil))[^.\n%]{0,40}?(?<!home )(?<!home-)\b(?:büro|office|zentrale|präsenz)\b"
    r"|\b(?:" + _DAYS + r"|" + _DAYS_DE + r")" + _PER_WEEK_ANY + r"[^.\n]{0,40}?"
    r"\b(?:in|at|from|on|im|vor|in\s+der|in\s+unserem)\s+"
    r"(?:the\s+|our\s+|an?\s+|dem\s+|der\s+|unserem\s+)?(?:[\w/-]+\s+){0,2}"
    + _OFFICE_WORD
    + r"(?!\w)"
    # HIR-443: "work from our London/United Kingdom office at least 3 days a week" (bjakcareer).
    r"|\b(?:in|at|from)\s+(?:the|our)\s+(?:[\w/-]+\s+){0,2}(?<!home )(?<!home-)office\s+"
    + _FOR_AT_LEAST
    + _DAYS
    + _PER_WEEK_EN
    + r"|\b"
    + _DAYS
    + r"\s+(?:in[- ]office|on[- ]?site|in\s+the\s+office)\b"
    + r"|\b"
    + _DAYS
    + _PER_WEEK_EN
    + r"\s+(?:in[- ]office|on[- ]?site)\b"
    # HIR-443: "3 office days a week", "2–3 on-site days per week", "2 in-office days every week".
    + r"|\b"
    + _DAY_COUNT
    + r"\s+(?:office|in[- ]office|on[- ]?site)\s+days?"
    + _PER_WEEK_EN
    # HIR-779 / HIR-443: "in-office 3–4 days a week" (job 4096), "on-site four days a week".
    + r"|\b(?:in[- ]office|on[- ]?site)\s+"
    + _FOR_AT_LEAST
    + _DAYS
    + _PER_WEEK_EN,
    re.I,
)
# What makes office time a choice rather than a rule, in the sentence that names it.
_OFFICE_OPTIONAL = re.compile(
    r"\b(?:optional\w*|option|if\s+you\s+(?:want|like|prefer|wish)|you\s+(?:can|may|could)"
    r"|welcome\s+to|up\s+to|bis\s+zu|kann|kannst|können|möglich\w*|freiwillig\w*|travel\w*|reise\w*)\b"
    r"|\bhome[- ]?office\b",
    re.I,
)
# HIR-443: negations count only immediately before the office-days match so an unrelated
# "we do not require a degree" or "we do not have a relocation budget" earlier in the
# sentence never hides a real office-days requirement.
_OFFICE_NEGATED_BEFORE = re.compile(
    r"(?:"
    r"\bno\s+(?:required|mandatory)\s+"
    r"(?:(?:office\s+days?|in[- ]office\s+days?|on[- ]?site(?:\s+days?)?|attendance|presence)"
    r"\s*(?:[-–—:]\s*)?)?"
    r"|\bnot\s+required\s*:\s*"
    r"|\b(?:(?:do|does)\s+not|(?:don|doesn)['’]t)\s+(?:require|have)"
    r"(?::\s*"
    r"|\s+(?:any\s+|mandatory\s+|required\s+)?"
    r"(?:(?:office\s+days?|in[- ]office\s+days?|on[- ]?site(?:\s+days?)?|attendance|presence)"
    r"\s*[-–—:]\s*"
    r"|(?:at\s+least|a\s+minimum\s+of|minimum)\s+)?"
    r")"
    r"|\b(?:office\s+days?|attendance|presence)\s+(?:is|are)\s+not\s+required\s*(?:[-–—:]\s*)?"
    r")$",
    re.I,
)
# HIR-443: trailing qualifiers only when they clearly qualify the office-time phrase itself
# (not unrelated optional perks like "(optional lunch provided)" or "(optionally 4 days ...)").
_OFFICE_OPTIONAL_AFTER = re.compile(
    r"^\s*(?:\(\s*|[,;:\-–—]\s*)?"
    r"(?:"
    r"(?:(?:is|are)\s+)?(?:only\s+|completely\s+|totally\s+|entirely\s+|strictly\s+)?"
    r"(?:optional|not\s+required|not\s+mandatory)"
    r"(?:\s+(?:only|for|if|when|but|and)\b|\s*(?:[).,;!\n]|$))"
    r"|(?:is|are)n['’]t\s+(?:required|mandatory)"
    r"(?:\s+(?:only|for|if|when|but|and)\b|\s*(?:[).,;!\n]|$))"
    r"|(?:only\s+)?if\s+you\s+(?:want|like|prefer|wish)(?=\s*(?:[).,;!\n]|$))"
    r")",
    re.I,
)
# HIR-443: "0-2 office days a week", "zero to two office days", "0 and 2", "null bis zwei"
# start at zero and must never match their upper bound alone.
_ZERO_RANGE_SEP = r"(?:\s*(?:-to-|-|–|—|to|or|and|bis|oder|und)\s*)"
_ZERO_RANGE_UPPER = r"(?:\d+|two|three|four|five|zwei|drei|vier|fünf)"
_ZERO_RANGE_BEFORE = re.compile(
    r"(?<!\w)(?:0|zero|null)" + _ZERO_RANGE_SEP + r"(?:" + _ZERO_RANGE_UPPER + r")?$",
    re.I,
)
_ZERO_RANGE_INSIDE = re.compile(
    r"(?<!\w)(?:0|zero|null)" + _ZERO_RANGE_SEP + _ZERO_RANGE_UPPER + r"\b",
    re.I,
)


def _office_time_match(text: str | None) -> re.Match[str] | None:
    """First non-optional, non-zero-range `_OFFICE_SHARE` match in `text`, or None."""
    text = text or ""
    for m in _OFFICE_SHARE.finditer(text):
        start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
        ends = [i for i in (text.find(".", m.end()), text.find("\n", m.end())) if i != -1]
        # Only what sits before the requirement can make it optional ("50% remote, 50%
        # office" names home work beside the office share, which is the hybrid itself), plus
        # explicit trailing qualifiers like "(optional)" or "are not required".
        before = text[start : m.start()]
        inside = m.group(0)
        after = text[m.end() : min(ends) if ends else len(text)]
        if _ZERO_RANGE_BEFORE.search(before) or _ZERO_RANGE_INSIDE.search(inside):
            continue
        if (
            _OFFICE_OPTIONAL.search(before)
            or _OFFICE_OPTIONAL.search(inside)
            or _OFFICE_NEGATED_BEFORE.search(before)
            or _OFFICE_OPTIONAL_AFTER.match(after)
        ):
            continue
        return m
    return None


def required_office_time(text: str | None) -> bool:
    """Does the posting require set time in an office (HIR-743)? True for a share of time, a
    number of days a week in an office or on site, or a minimum presence, in a sentence that
    does not make it optional."""
    return _office_time_match(text) is not None


# A Workday-style "Primary Work Location" with a street (BD's "DEU Heidelberg -
# Tullastrasse", job 1073, HIR-743): the job's own site, not remote work.
_PRIMARY_WORK_LOCATION = re.compile(
    r"^[\s*•·-]*primary\s+work\s+location\s*:?[ \t]*\n?[ \t]*([^\n]+)$", re.I | re.M
)


def primary_work_site(text: str | None) -> bool:
    """Does the posting name a primary work location that is not remote (HIR-743)?"""
    return any(
        m.group(1).strip() and not _REMOTE.search(m.group(1))
        for m in _PRIMARY_WORK_LOCATION.finditer(text or "")
    )


def names_eu_region(location_raw: str | None) -> bool:
    """Does this location string name Germany or an EU-wide region? Source adapters ask
    before adding a remote marker of their own, so they never invent a region."""
    return bool(location_raw and _EU_WIDE.search(location_raw))


def remote_location(location_raw: str | None) -> str:
    """The location to store for a posting its board marks remote in a field of its own
    (Ashby's `workplaceType`, Lever's), so the rules below see a remote posting whatever the
    location text says (HIR-325: ElevenLabs lists ten countries and never writes "remote").

    A location that names a tracked city, or already says remote, is returned unchanged:
    a city match wins anyway, and its own wording is judged as before. Anything else
    becomes one segment, "Remote (United Kingdom, France, Germany)", so `is_remote_eu`
    decides it by the existing rule: Germany or an EU-wide region among the names counts,
    "Remote (United States)" or "Remote (France, Spain)" does not. No location at all is
    plain "Remote", a remote posting naming no region."""
    if not location_raw or not location_raw.strip():
        return "Remote"
    if _cities_in(location_raw) or _REMOTE.search(location_raw):
        return location_raw
    return "Remote (" + re.sub(r"\s*[;|/]\s*", ", ", location_raw.strip()) + ")"


def _cities_in(location_raw: str | None) -> list[str]:
    """Every tracked city the location names, in CITIES order (the San Jose rule applied)."""
    if not location_raw:
        return []
    cities = [c for c, pat in _PATTERNS.items() if pat.search(location_raw)]
    if (
        "San Jose" in cities
        and "San Francisco" in cities
        and not _PATTERNS["San Francisco"].search(_BAY_AREA.sub(" ", location_raw))
    ):
        cities.remove("San Francisco")
    return cities


def city_of(location_raw: str | None) -> str | None:
    return (_cities_in(location_raw) or [None])[0]


def _segment_remote(segment: str) -> str | None:
    """One location segment → 'eu' (remote, EU region named), 'open' (remote, no region),
    or None (not remote, or remote tied to another country)."""
    if not _REMOTE.search(segment):
        return None
    if _EU_WIDE.search(segment):
        return "eu"
    rest = [w for w in re.findall(r"[a-zäöüß0-9]+", segment.lower()) if w not in _FILLER]
    return "open" if not rest else None


def _remote_kind(location_raw: str | None, title: str | None, text: str | None) -> str | None:
    if location_raw and location_raw.strip():
        segments = [s for s in re.split(r"[;|/]", location_raw) if s.strip()]
        kinds = [_segment_remote(s) for s in segments]
        if "eu" in kinds:
            return "eu"
        if "open" not in kinds:
            return None
        # "Remote; United States", "Canada | Remote" (HIR-511): a bare remote part beside
        # parts that all name a country outside the EU is that country's remote job, the
        # way "Remote - United States" is. A tracked city still wins before this is read.
        others = [s for s, k in zip(segments, kinds) if k != "open"]
        if others and all(_TITLE_NON_EU_COUNTRY.search(s) for s in others):
            return None
        return "open"
    # No location: the title's remote part ("AI Engineer - Remote", "(Remote, EU)"), then
    # the description's strong phrases.
    for piece in re.split(r"[()\[\]|–—]|\s-\s", title or ""):
        kind = _segment_remote(piece)
        if kind:
            return kind
    # A remote benefit for a stretch of life ("100% remote work option during pregnancy",
    # HIR-769) is not the job's way of working.
    rest = _without_remote_benefits(text)
    if rest and (_STRONG_REMOTE_TEXT.search(rest) or _WORLDWIDE_REMOTE.search(rest)):
        return "open"
    return None


def title_restricts_to_non_eu(title: str | None) -> bool:
    """Does the title tie a remote job to a country outside the EU? True when it names
    one ("USA", "Australia", "Switzerland", "APAC"), beside a remote word or "only" ("Remote - USA",
    "(US only)"), and names no EU-wide region or Germany. The remote word or "only" is
    what keeps "AI Engineer, US Market" out of it: that title says who the customers are,
    not where the engineer may live."""
    return bool(
        title
        and _TITLE_NON_EU_COUNTRY.search(title)
        and (_REMOTE.search(title) or _ONLY.search(title))
        and not _EU_WIDE.search(title)
    )


def worldwide_remote(title: str | None, text: str | None) -> bool:
    """Does the title or text say the job is remote from anywhere in the world (HIR-575)?"""
    return bool(_WORLDWIDE_REMOTE.search(title or "") or _WORLDWIDE_REMOTE.search(text or ""))


def text_ties_to_non_eu(title: str | None, text: str | None) -> bool:
    """Does the posting's own text tie it to a country outside the EU, whatever its location
    says (HIR-534)? True for a sentence of non-EU evidence (`_NON_EU_EVIDENCE`) or a residence
    sentence (`_NON_EU_ONLY`, HIR-589) that names no EU-wide region, or for pay in pounds or francs,
    or a 401(k) (HIR-647), in a posting whose title and text name no EU-wide region at all. A worldwide-remote posting (`worldwide_remote`) is not tied by the
    board footer or by its pay, only by a residence rule in its text (HIR-575)."""
    if not text:
        return False
    worldwide = worldwide_remote(title, text)
    # The residence sentence ("candidates must be based in United Kingdom") counts here too
    # (HIR-589): read only for a no-region location before, so an adapter's "Remote, Europe"
    # outranked a posting that says the hire must live in the UK.
    matches = [*_NON_EU_EVIDENCE.finditer(text), *_NON_EU_ONLY.finditer(text)]
    for m in matches:
        if worldwide and _BOARD_FOOTER.match(m.group(0)):
            continue
        start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
        ends = [i for i in (text.find(".", m.end()), text.find("\n", m.end())) if i != -1]
        if not _EU_WIDE.search(text[start : min(ends) if ends else len(text)]):
            return True
    return bool(
        not worldwide
        and (_NON_EU_PAY.search(text) or _US_BENEFIT.search(text))
        and not text_names_eu_for_hire(text)
        and not (title and _EU_WIDE.search(title))
    )


# arbeitnow's footer in any of its wordings ("Find Jobs in United Kingdom on Arbeitnow",
# "Find more English Speaking Jobs in Germany on Arbeitnow"): the board's country site, not
# the job's (HIR-743: CircuitHub, job 3782, paid "UK £80k–£125k · US $125k–$250k", kept
# Remote (EU) through the "Germany" in this line).
_ARBEITNOW_FOOTER = re.compile(
    r"\bfind\b[^.\n]{0,40}?\bjobs\s+in\b[^.\n]{0,40}?\bon\s+arbeitnow\b", re.I
)

# A sentence about where the company is, naming Europe beside regions outside it (Egen's "78
# top-tier engineers across North America, Europe, and India", job 695, HIR-743), says
# nothing about where this hire may live, unless it uses a word about hiring or remote work
# ("we hire remotely across the US and Europe").
_HIRE_WORDS = re.compile(
    r"\b(?:remote\w*|hir\w+|candidat\w*|applicant\w*|based|located|locations?|live|living"
    r"|resid\w*|anywhere|time\s*zones?|timezones?|work\s+from|open\s+to)\b",
    re.I,
)


_EURO_PAY = re.compile(r"€\s?\d|\d\s?€|(?<![\w.])(?-i:EUR)(?!\w)")


def text_names_eu_for_hire(text: str | None) -> bool:
    """Does the text name Europe, the EU or Germany as somewhere this job may be done
    (HIR-743)? An EU-wide word counts, except in arbeitnow's footer and in a sentence that
    lists the company's regions (`_HIRE_WORDS` absent, a region outside the EU beside it).
    Pay in euros counts as naming Europe (DuckDuckGo's "All other regions*: €195,750 EUR",
    job 3318: open to the EU, whatever the board's footer says)."""
    if _EURO_PAY.search(text or ""):
        return True
    for s in _SENTENCE.split(_ARBEITNOW_FOOTER.sub(" ", text or "")):
        if not _EU_WIDE.search(s):
            continue
        if _TITLE_NON_EU_COUNTRY.search(s) and not _HIRE_WORDS.search(s):
            continue
        return True
    return False


# A posting's own "Location: Dubai, UAE (On-site)" line (Dec 6: Puffy's on-site Dubai role was
# filed under Berlin, the city of the alert or search it came from). When that line names a
# country or city outside the EU and no tracked city or EU-wide region, the job is done there,
# whatever the stored location says.
_LOCATION_LINE = re.compile(
    r"^[\s*•·-]*(?:job\s+|work\s+|office\s+)?location\s*:\s*([^\n]{1,100})$", re.I | re.M
)


def text_location_non_eu(text: str | None) -> bool:
    """Does the posting's own "Location: …" line put the job outside the EU? True when a
    location line names a non-EU country or city and names no tracked city and no EU-wide
    region or Germany."""
    for m in _LOCATION_LINE.finditer(text or ""):
        line = m.group(1)
        if _cities_in(line) or _EU_WIDE.search(line):
            continue
        if _TITLE_NON_EU_COUNTRY.search(line):
            return True
    return False


# Boards that may file a job under the town of the search that found it (HIR-686):
# JobLeads' European sites (Capgemini's "Public Sector in Deutschland" role, job 3449, filed
# as …--frankfurt--) and Jooble (Zypp's Rotterdam role, job 3472, filed under Amsterdam from
# nl.jooble.org). JobLeads' US site is not one: its town is the listing's own (`link_us`).
# Not every town there is a search's: AVIV Group's Berlin role on jobleads.com/de never
# names Berlin and is in Berlin, so the town is dropped only when the posting places itself
# elsewhere (`_PLACED_ELSEWHERE`).
_JOOBLE = re.compile(r"^https?://(?:[a-z]{2}\.)?jooble\.org/", re.I)

# Where a posting on such a board says the job is, other than a tracked city: the whole
# country ("Public Sector in Deutschland", "deutschlandweit") or another named place ("een
# werkplek in het hart van Rotterdam", "based in Utrecht"). The place after the phrase must
# be capitalised, so "based in our office" is not one.
_PLACED_ELSEWHERE = re.compile(
    r"\b(?:in|innerhalb|within|across|anywhere\s+in)\s+(?:ganz\s+)?"
    r"(?:deutschlands?|germany|nederland|the\s+netherlands)\b"
    r"|\b(?:deutschlandweit|bundesweit|landelijk)\b"
    r"|\b(?:in\s+het\s+hart\s+van|gevestigd\s+in|werkplek\s+in|kantoor\s+in|based\s+in"
    r"|located\s+in)\s+(?:the\s+(?:heart|centre|center)\s+of\s+)?(?-i:[A-ZÄÖÜ][a-zäöüß-]+)",
    re.I,
)


# The board's own copy of the listing's title, in its link (HIR-686 fix round 1): Jooble's
# "/jdp/<id>/Senior-Research-Engineer-…-AI-for-Science-Berlin" (Microsoft, job 711), and
# JobLeads' slug before its "--<town>--". A city named there is the listing's own, not the
# search's (JobLeads' town part is not read: that is the search's).
_JOOBLE_TITLE = re.compile(r"^https?://[^/]*jooble\.org/jdp/-?\d+/([^?#]+)", re.I)

# A tracked city the posting names as its own office or place of work ("option to work
# from our Munich office", StellDirVor, job 933).
_OUR_CITY_OFFICE = re.compile(
    r"\b(?:our|the|unser(?:em|en)?)\s+((?-i:[A-ZÄÖÜ])[\w .-]{1,30}?)\s+(?:office|büro|hub)\b",
    re.I,
)


def link_title(url: str | None) -> str:
    """The listing's title as a search-town board writes it in its link, or "" (HIR-686)."""
    url = url or ""
    m = _JOOBLE_TITLE.match(url)
    if m:
        return urllib.parse.unquote(m.group(1)).replace("-", " ")
    m = _JOBLEADS.match(url)
    if m:
        slug = re.sub(r"^https?://[^/]+/[a-z]{2}/job/", "", url, flags=re.I).split("--")[0]
        return urllib.parse.unquote(slug).replace("-", " ")
    return ""


def own_office_cities(text: str | None) -> list[str]:
    """Tracked cities the text names as the job's own office (HIR-686), in CITIES order."""
    found = [office_city(text)] if office_city(text) else []
    for m in _OUR_CITY_OFFICE.finditer(text or ""):
        found += _cities_in(m.group(1))
    return [c for c in CITIES if c in found]


def search_town_link(url: str | None) -> bool:
    """Is the posting's link on a board that may file it under a search's town (HIR-686)?"""
    m = _JOBLEADS.match(url or "")
    return bool((m and m.group(1).lower() != "us") or _JOOBLE.match(url or ""))


# learn4good writes the town of the search into its link ("/jobs/frankfurt-am-main/
# deutschland/…" for GP Triage's Birmingham role, job 3581, HIR-700), so its path is not the
# listing's own place; nor is arbeitnow's slug, which HIR-650 found carrying a search's
# town ("-berlin-"); nor XING's, which starts with the board's location field
# ("xing.com/jobs/hamburg-…" for a posting whose text says "Ort: Bundesweit", job 3906,
# HIR-700 round 2).
_LEARN4GOOD = re.compile(
    r"^https?://(?:[a-z]+\.)?(?:learn4good\.com|arbeitnow\.[a-z.]+|xing\.com)/", re.I
)


def listing_link_text(url: str | None) -> str:
    """The words of a posting's link that are the listing's own, not a search's (HIR-700):
    Jooble's and JobLeads' copy of the title (`link_title`); nothing for learn4good,
    arbeitnow and XING; else the
    link's path with its separators as spaces ("talents.vaia.com/companies/tekfortune-inc/
    san-jose/genai-engineer-…" names San Jose). The query string is never read."""
    url = url or ""
    if _JOOBLE.match(url) or _JOBLEADS.match(url):
        return link_title(url)
    if _LEARN4GOOD.match(url):
        return ""
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    return re.sub(r"[-_/+]+", " ", path)


# Wording that makes a list of places the company's presence, not this job's workplace
# (HIR-700 fix round 1). Office wording alone is not enough: "3 days in office (Mannheim,
# Berlin or Munich)" (pplwise, jobs 84/88), "2 days per week in the office and is based in
# Munich, Berlin, or Dublin" (Personio, 1028) and "stehen dir unsere Offices in Köln, Berlin
# und Hamburg offen" (Sunhat, 325) all offer the hire those cities.
_COMPANY_PRESENCE = re.compile(
    r"\b(?:weltweit|worldwide|globally|around\s+the\s+world|gibt\s+es|vertreten|präsent"
    r"|present\s+in|headquarter\w*|hauptsitz|niederlassungen|with\s+offices\s+in"
    r"|offices\s+(?:across|around|all\s+over))\b",
    re.I,
)


def _office_list(sentence: str) -> bool:
    """Is this sentence a company's list of its offices ("von Hamburg über Berlin, Düsseldorf
    und Frankfurt am Main bis nach München – und in unseren Büros weltweit", "With offices in
    New York, Berlin, London")? Two or more tracked cities and wording about where the
    company is (`_COMPANY_PRESENCE`)."""
    return len(_cities_in(sentence)) >= 2 and bool(_COMPANY_PRESENCE.search(sentence))


_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n")

# Words glued together when a page's markup is stripped ("(m/w/d)BerlinVollzeit",
# "Business ApplicationsLocation: London"): a space goes in where a lower-case letter is
# followed by a capitalised word.
_GLUED = re.compile(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ][a-zäöüß])")

# Other ways a posting names its city (HIR-700 fix round 1): the German adjective ("im
# Berliner Office"), a district ("Shoreditch", "lunch aan de Keizersgracht"), the city's
# public transport ("BVG company ticket"). Transport names count in capitals only.
_CITY_ALSO = {
    "Berlin": r"berliner\w*|kreuzberg|friedrichshain|prenzlauer\s+berg|charlottenburg"
    r"|schöneberg|neukölln|adlershof|moabit|(?-i:BVG)",
    "Munich": r"münchner\w*|muenchner\w*|schwabing|maxvorstadt|(?-i:MVV)",
    "Hamburg": r"hamburger\w*|hafencity|altona|ottensen|eppendorf|(?-i:HVV)",
    "Frankfurt": r"frankfurter\w*|(?-i:RMV)",
    "London": r"londoner\w*|shoreditch|marylebone|canary\s+wharf|king'?s\s+cross|clerkenwell"
    r"|farringdon|holborn|southwark|soho|mayfair|islington|camden|(?-i:TfL)",
    "Amsterdam": r"amsterdamse?|keizersgracht|herengracht|prinsengracht|zuidas|(?-i:GVB)",
}
_CITY_ALSO_PATTERNS = {c: re.compile(r"\b(?:" + p + r")\b", re.I) for c, p in _CITY_ALSO.items()}


def _names(city: str, s: str) -> bool:
    """Does this piece of text name the city, by name or by `_CITY_ALSO`?"""
    also = _CITY_ALSO_PATTERNS.get(city)
    return bool(_PATTERNS[city].search(s) or (also and also.search(s)))


def posting_names_city(
    city: str,
    title: str | None,
    text: str | None,
    urls: list[str] | tuple = (),
    company: str | None = None,
) -> bool:
    """Does the posting itself name this tracked city (HIR-700)? In its title or the
    employer's name ("Charité – Universitätsmedizin Berlin"), in a sentence of its text that
    is not a list of the company's offices (`_office_list`), or in the listing's own words in
    one of its links (`listing_link_text`). Glued words are pulled apart first, and an
    adjective, district or transport name counts (`_CITY_ALSO`)."""
    for s in (title or "", company or ""):
        if _names(city, _GLUED.sub(" ", s)):
            return True
    if any(
        _names(city, s) and not _office_list(s)
        for s in _SENTENCE.split(_GLUED.sub(" ", text or ""))
    ):
        return True
    return any(_PATTERNS[city].search(listing_link_text(u)) for u in urls)


def unnamed_cities(
    places: list[str],
    title: str | None,
    text: str | None,
    urls: list[str] | tuple = (),
    company: str | None = None,
) -> list[str]:
    """The tracked cities among `places` that the posting never names (HIR-700). A job
    board that hands us the location of a search ("AI engineer in Berlin") files postings
    under that town, so a city from such a board is the job's only when the posting names
    it. Remote (EU) is never in this list: it is judged by `is_remote_eu`."""
    return [
        p for p in places if p in CITIES and not posting_names_city(p, title, text, urls, company)
    ]


# A posting tied to the UK (HIR-700 fix round 1: Nominal's "Staff Machine Learning Engineer,
# Time Series & Statistical Methods - UK", £180,000 – £220,000, job 2832, which had Los
# Angeles from another sighting): "UK" in its title, pay in pounds, or the right to work in
# the UK.
_UK_TITLE = re.compile(
    # "New England" (the US region) and "New South Wales" (Australia) are not the UK.
    r"(?<![\w.])(?:(?-i:UK|U\.K\.)|United Kingdom|(?<!new )England|Scotland|(?<!south )Wales)"
    r"(?!\w)",
    re.I,
)
_UK_TEXT = re.compile(
    r"£\s?\d|(?<![\w.])(?-i:GBP)(?!\w)"
    r"|\b(?:right|eligib\w*|authori[sz]\w*)\s+to\s+work\s+in\s+(?:the\s+)?"
    r"(?:(?-i:UK|U\.K\.)|United Kingdom|Great Britain|Britain)(?!\w)",
    re.I,
)


def uk_tied(title: str | None, text: str | None) -> bool:
    """Is the posting tied to the UK by its title, its pay or the right to work there?"""
    return bool(_UK_TITLE.search(title or "") or _UK_TEXT.search(text or ""))


def search_town_cities(
    places: list[str],
    title: str | None,
    text: str | None,
    urls: list[str] | tuple = (),
    company: str | None = None,
) -> list[str]:
    """The cities to take off a posting found through a search (HIR-700): every European
    city it never names (`unnamed_cities`), and a US city it never names when the posting is
    tied to the UK (`uk_tied`). A US city is otherwise kept: on the recorded US search Google
    gives the city with its state and the jobs are there, even where the text never names
    it."""
    gone = unnamed_cities(places, title, text, urls, company)
    uk = uk_tied(title, text)
    return [c for c in gone if REGION_OF.get(c) == EUROPE or (uk and REGION_OF.get(c) == US)]


# The one office a role is done at, named with its state, where we track no city (HIR-820:
# Appian's "This role is based at our headquarters in McLean, Virginia", job 4193, filed under
# Austin, the town in its Monster link). "This role", so a sentence about the company ("we are
# based at our headquarters in …") is not one.
_ROLE_OFFICE = re.compile(
    r"\b(?:this|the)\s+(?:role|position|job)\s+is\s+(?:based|located)\s+(?:at|in|out\s+of)\s+"
    r"(?:our|the)\s+(?:\w+\s+)?(?:headquarters|hq|office)\s+in\s+"
    r"((?-i:[A-Z])[\w.' -]{1,30},\s*(?-i:[A-Z])[^.;\n]{1,40})",
    re.I,
)


# German cities we do not track and no suburb of one we do (HIR-939).
_OTHER_GERMAN_CITY = (
    r"(?:stuttgart|leipzig|k(?:ö|oe|o)ln|cologne|d(?:ü|ue|u)sseldorf|dortmund|bremen|dresden"
    r"|hannover|hanover|n(?:ü|ue|u)rnberg|nuremberg|karlsruhe|mannheim|bonn)"
)

# An Arbeitnow link ends in the listing's own town and its number ("…-in-produktion-python-
# stuttgart-135958", Rockstardevelopers, job 4334, HIR-939).
_ARBEITNOW_OTHER_TOWN = re.compile(
    r"^https?://(?:www\.)?arbeitnow\.[a-z.]+/[^?#]*-" + _OTHER_GERMAN_CITY + r"-\d+/?(?:[?#]|$)",
    re.I,
)

# "hybrid work from Leipzig" (Cyber Insight, job 4326, filed under Berlin, HIR-939).
_HYBRID_OTHER_TOWN = re.compile(
    r"\bhybrid\s+work(?:ing)?\s+(?:from|in)\s+" + _OTHER_GERMAN_CITY + r"\b", re.I
)


# The US state or the country each tracked city is in (HIR-890). A role's office in a town of
# the same state or country is taken as a suburb of the city ("our headquarters in Menlo
# Park, California" on a San Francisco Bay Area job; "Garching, Germany" on a Munich one), not
# as a place elsewhere. The two-letter codes are matched in capitals only.
_HOME_AREA: dict[str, str] = {
    "San Francisco": r"California|(?-i:CA)",
    "San Jose": r"California|(?-i:CA)",
    "Los Angeles": r"California|(?-i:CA)",
    "New York": r"New\s+York|(?-i:NY)",
    "Boston": r"Massachusetts|(?-i:MA)",
    "Austin": r"Texas|(?-i:TX)",
    "Seattle": r"Washington|(?-i:WA)",
    "Chicago": r"Illinois|(?-i:IL)",
    "Berlin": r"Germany|Deutschland|Brandenburg|(?-i:DE)",
    "Hamburg": r"Germany|Deutschland|Schleswig[- ]Holstein|Lower\s+Saxony|Niedersachsen|(?-i:DE)",
    "Frankfurt": r"Germany|Deutschland|Hesse|Hessen|(?-i:DE)",
    "Munich": r"Germany|Deutschland|Bavaria|Bayern|(?-i:DE)",
    "London": (
        r"England|United\s+Kingdom|Greater\s+London|Berkshire|Surrey|Hertfordshire"
        r"|Essex|Kent|Buckinghamshire|Middlesex|(?-i:UK|U\.K\.|GB)"
    ),
    "Amsterdam": r"(?:the\s+)?Netherlands|(?:(?:North|Noord)[- ])?Holland|Nederland|(?-i:NL)",
}
_HOME_AREA_RE = {c: re.compile(rf"^\s*(?:{a})(?!\w)", re.I) for c, a in _HOME_AREA.items()}
_US_HOME_RE = re.compile(r"^\s*(?:United\s+States|(?-i:USA|U\.S\.A\.|U\.S\.|US))(?!\w)", re.I)
# Known suburbs per tracked US metro when an office names the country instead of the state
# ("Menlo Park, USA", HIR-1180), so non-tracked US cities ("Denver, USA", "McLean, USA") still
# leave the metro city.
_US_SUBURBS: dict[str, frozenset[str]] = {
    "San Francisco": frozenset(
        {
            "menlo park",
            "redwood city",
            "san mateo",
            "burlingame",
            "emeryville",
            "oakland",
            "berkeley",
            "foster city",
            "south san francisco",
            "san bruno",
            "san rafael",
            "walnut creek",
            "pleasanton",
            "palo alto",
            "mountain view",
            "sunnyvale",
            "cupertino",
            "santa clara",
        }
    ),
    "San Jose": frozenset(
        {
            "menlo park",
            "milpitas",
            "campbell",
            "los gatos",
            "saratoga",
            "fremont",
            "morgan hill",
            "redwood city",
        }
    ),
    "Los Angeles": frozenset(
        {
            "el segundo",
            "culver city",
            "burbank",
            "glendale",
            "pasadena",
            "beverly hills",
            "west hollywood",
            "marina del rey",
            "venice",
            "playa vista",
            "torrance",
            "inglewood",
            "long beach",
            "irvine",
            "costa mesa",
        }
    ),
    "New York": frozenset(
        {
            "white plains",
            "yonkers",
            "long island city",
            "astoria",
            "flushing",
            "staten island",
            "bronx",
        }
    ),
    "Boston": frozenset(
        {
            "waltham",
            "cambridge",
            "somerville",
            "newton",
            "brookline",
            "burlington",
            "lexington",
            "watertown",
            "quincy",
            "needham",
            "bedford",
            "framingham",
        }
    ),
    "Austin": frozenset(
        {"round rock", "cedar park", "pflugerville", "lakeway", "bee cave", "georgetown"}
    ),
    "Seattle": frozenset(
        {
            "kirkland",
            "bellevue",
            "redmond",
            "bothell",
            "renton",
            "issaquah",
            "mercer island",
            "tukwila",
            "shoreline",
            "woodinville",
        }
    ),
    "Chicago": frozenset(
        {
            "evanston",
            "oak brook",
            "schaumburg",
            "naperville",
            "skokie",
            "deerfield",
            "downers grove",
            "lincolnshire",
        }
    ),
}
_OTHER_GERMAN_TOWN = re.compile(r"^\s*" + _OTHER_GERMAN_CITY + r"(?!\w)", re.I)

# Californian cities that are no suburb of Los Angeles or the Bay Area (HIR-1131).
_OTHER_CALIFORNIA_TOWN = re.compile(r"^\s*(?:carlsbad|san\s+diego)\s*$", re.I)


def _near_any(place: str, cities: list[str]) -> bool:
    """Is a "Town, State" (or "Town, Country") office in the same state or country as one
    of `cities` (HIR-890)? A large German city we do not track (Stuttgart, Leipzig, …) is
    never near: it is a city of its own, not a suburb (HIR-939); nor is San Diego or
    Carlsbad (HIR-1131). A US country spelling ("Town, USA") matches only known suburbs of
    the metro city (HIR-1180)."""
    town, _, area = place.partition(",")
    if _OTHER_GERMAN_TOWN.match(town) or _OTHER_CALIFORNIA_TOWN.match(town):
        return False
    if any(c in _HOME_AREA_RE and _HOME_AREA_RE[c].match(area) for c in cities):
        return True
    norm_town = " ".join(town.split()).lower()
    return bool(_US_HOME_RE.match(area)) and any(
        norm_town in _US_SUBURBS.get(c, ()) for c in cities
    )


def link_town_elsewhere(url: str | None) -> bool:
    """Does an Arbeitnow link end in a German city we do not track (HIR-939)?"""
    return bool(_ARBEITNOW_OTHER_TOWN.match(url or ""))


# beBee's German site puts the town of its search in the link ("…-wirtgen-gmbh-berlin--talent-…"
# for two Wirtgen jobs in Windhagen, near Bonn, jobs 4622 and 4624, HIR-1227).
_BEBEE_DE = re.compile(r"^https?://(?:www\.)?bebee\.com/de/", re.I)

# A German address in a posting: "53578 Windhagen".
_GERMAN_ADDRESS = re.compile(r"(?<![\w.,-])(?:D-)?(\d{5})\s+([A-ZÄÖÜ][\wäöüß-]+)")

# The postcodes of each German city and of the towns people commute to it from, by their first
# digits. An address there ("82166 Gräfelfing", "24558 Henstedt-Ulzburg") is never a place
# elsewhere. Drawn wide on purpose: a city wrongly kept is what we had before the rule, a city
# wrongly taken off hides the job.
_POSTCODES_NEAR = {
    "Berlin": ("03", "068", "069", "10", "12", "13", "14", "15", "16", "172", "193", "393", "395"),
    "Hamburg": ("19", "20", "21", "22", "23", "24", "25", "27", "29"),
    "Frankfurt": ("35", "36", "55", "56", "60", "61", "63", "64", "65", "67", "68", "69", "97"),
    "Munich": ("80", "81", "82", "83", "84", "85", "86", "87", "93"),
}


def site_elsewhere(cities: list[str], title: str | None, text: str | None, url: str | None) -> bool:
    """Is the posting on a board that files jobs under a search's town, and does it place the
    employer in another German town and never name `cities` (HIR-1227)? It must both name the town as its site ("Am
    Unternehmensstandort Windhagen") and give an address there ("53578 Windhagen"): an address
    alone can be a recruiter's or a head office's. An address in or around one of `cities`
    keeps them."""
    if not (_BEBEE_DE.match(url or "") or search_town_link(url) or _LEARN4GOOD.match(url or "")):
        return False
    if not cities or not all(c in _POSTCODES_NEAR for c in cities):
        return False
    if any(_PATTERNS[c].search(link_title(url)) for c in cities):
        return False  # the listing's own title, in its link, names the city (HIR-686)
    if any(posting_names_city(c, title, text) for c in cities):
        return False
    if set(cities) & set(
        work_cities(text)
        + pay_line_cities(text)
        + named_cities(title, text, url)
        + own_office_cities(text)
    ):
        return False  # a workplace, even in a sentence that reads as the company's offices
    if germany_only_remote(title, text, strong=True):
        return False  # remote across Germany: listed under every German city (HIR-498)
    addresses = _GERMAN_ADDRESS.findall(text or "")
    if any(code.startswith(_POSTCODES_NEAR[c]) for code, _ in addresses for c in cities):
        return False
    return any(
        not _cities_in(town)
        and re.search(rf"(?i:standort)(?:\s+in)?\s+{re.escape(town)}(?!\w)", text or "")
        for _, town in addresses
    )


def based_elsewhere(
    cities: list[str], title: str | None, text: str | None, url: str | None = None
) -> bool:
    """Does the posting place the role in a town we do not track, and never name any of
    `cities` in its title or text? By an office sentence naming a town in another state or
    country than all of `cities` (HIR-820, HIR-890), by a list of the US towns the role is
    available in (`_available_elsewhere`, HIR-1131), by "hybrid work from Leipzig", or by the town at the end of its Arbeitnow link (HIR-939). Any other board's
    link is not read: the role's own sentence outranks it."""
    m = _ROLE_OFFICE.search(text or "")
    elsewhere = (
        (m and not _cities_in(m.group(1)) and not _near_any(m.group(1), cities))
        or _available_elsewhere(cities, text)
        or _HYBRID_OTHER_TOWN.search(text or "")
        or link_town_elsewhere(url)
    )
    return bool(
        elsewhere and cities and not any(posting_names_city(c, title, text) for c in cities)
    )


def own_location(
    cities: list[str], title: str | None, text: str | None, url: str | None = None
) -> str | None:
    """Where the posting itself says the job is, when that contradicts the board's cities
    (HIR-650); else None. Aggregators file a job under the town of the search that found it
    (jobleads.com/de "--berlin--", jooble "-Berlin", arbeitnow "-berlin-", Mercor gigs
    reposted on de.talent.com), so the stored location can name a city the posting never
    does. It is contradicted when the title and text never name any of `cities`, and the
    posting gives its own place: a "Location: …" line that is remote or names a tracked
    city ("Location: Remote", "Location: Remote (Europe)"), or, with no such line, a title
    that says remote ("Lead AI Engineer – Remote", "Prompt Engineer - 100% remote"). A
    remote phrase in the text alone is not enough: hybrid postings write "fully remote team".

    Returns the location to read instead: the posting's own "Location:" lines, or "" when
    the remote evidence is in the title. A "Location:" line that names neither a
    tracked city nor remote ("Location: Germany", "Location: EU") leaves the board's city
    alone: it does not say the job is elsewhere.

    On a board that may file a job under a search's town (`search_town_link`, HIR-686), a
    city the title and text never name is also contradicted when the text places the job
    in the whole country or in another named place (`_PLACED_ELSEWHERE`): the posting's own
    remote or tracked-city "Location:" lines are read instead, else "" (the title and text
    alone decide, usually no place). Not when the listing's own title in the board's link
    names the city (`link_title`); and a tracked city the text names as the job's own
    office is read instead (`own_office_cities`).

    A role based in a town we do not track (`based_elsewhere`, HIR-820, HIR-939) is there:
    ""."""
    if not text or not cities:
        return None
    if based_elsewhere(cities, title, text, url):
        return ""
    if any(_PATTERNS[c].search(title or "") or _PATTERNS[c].search(text) for c in cities):
        return None
    # HIR-700: the listing's own words in its link name the city (Tekfortune's
    # talents.vaia.com/companies/tekfortune-inc/san-jose/…, job 3302, a remote title).
    if any(_PATTERNS[c].search(listing_link_text(url)) for c in cities):
        return None
    lines = [
        cleaned
        for m in _LOCATION_LINE.finditer(text)
        if (cleaned := _HQ_CLAUSE.sub("", m.group(1)).strip(" ,;|-–—"))
    ]
    if search_town_link(url) and _PLACED_ELSEWHERE.search(text):
        if any(_PATTERNS[c].search(link_title(url)) for c in cities):
            return None  # the listing's own title, in its link, names the city
        offices = own_office_cities(text)
        if offices:
            return "; ".join(offices)  # the office the posting itself names
        return "; ".join(l for l in lines if _REMOTE.search(l) or _cities_in(l))
    if lines:
        if all(_REMOTE.search(line) or _cities_in(line) for line in lines):
            return "; ".join(lines)
        return None
    pieces = re.split(r"[()\[\]|–—]|\s-\s", title or "")
    return "" if any(_segment_remote(p) for p in pieces) else None


def office_city(text: str | None) -> str | None:
    """The tracked city a posting names as its own office ("our office in Berlin
    Schöneberg"), or None (HIR-534)."""
    for m in _OFFICE_IN.finditer(text or ""):
        rest = m.group(1)
        for city in _cities_in(rest):
            hit = _PATTERNS[city].search(rest)
            if hit and hit.start() == 0:
                return city
    return None


# A sentence placing the hire in the employer's office (HIR-647: Skadden's "based in our
# White Plains office or New York office (hybrid)"): a tracked city written right before
# "office" inside it.
_BASED_AT = re.compile(
    r"\b(?:based|located)\s+(?:in|at|out\s+of)\s+(?:our|the|one\s+of\s+our)\s+[^.;\n]{0,80}",
    re.I,
)

# The parts of a title after its role ("Gen AI Engineer - Austin, TX, Houston, TX",
# "AI/ML Engineer - Chicago, IL"); the role itself is left out, so "Boston Dynamics ML
# Engineer" names no city.
_TITLE_TAIL = re.compile(r"\s[-–—|@]\s|[(\[]|--")  # "--": "Entwickler--remote/Frankfurt" (HIR-718)

# A remote job's rule on where the hire must live (HIR-718: Conquest Consulting's "100%
# remote but must be in living in Austin TX", job 3640): the place is the job's own.
_MUST_LIVE_IN = re.compile(
    r"\b(?:must|need\s+to|required\s+to)\s+(?:be\s+)?(?:in\s+)?"
    r"(?:living|located|based|residing|resident|local)\s+(?:in|to)\s+([^.;\n]{1,40})",
    re.I,
)

# A posting asking the hire to live in a tracked city's metro area (HIR-779: Sonder Health's
# "Are based in the NYC metro area and excited to work together in-office 3–4 days a week",
# job 4096, came in from arbeitnow as remote). "Metro" keeps it narrow: the area around one
# city, not a company's list of offices.
_BASED_IN_METRO = re.compile(
    r"\b(?:based|located|living|live|resid\w*)\s+(?:in|near|within)\s+(?:the\s+)?("
    + "|".join(re.escape(a) for al in CITIES.values() for a in al)
    + r")\s+metro(?:politan)?\b",
    re.I,
)

# JobLeads' links carry the country site and the listing's town (HIR-647):
# jobleads.com/us/job/<slug>--seattle--e582…, …-remote--chicago--e015…. The US site lists
# US jobs, and its town is the one the listing is for. The town is read on the US site only:
# the European sites write the town of the search that found the job (a remote Projekt 3T
# role, "100 % remote innerhalb von Deutschland", is …--berlin--; FullStack's US-only role,
# job 1826, is …--geldern--), not where it is done.
_JOBLEADS = re.compile(
    r"^https?://(?:www\.)?jobleads\.com/([a-z]{2})/job/[^?#]*?--([a-z0-9-]+)--e[0-9a-f]+/?(?:[?#]|$)",
    re.I,
)


# HIR-769: Monster's and CareerBuilder's US sites (Levi, Ray & Shoup's contract roles, jobs
# 3882 and 3878, "monster.com/job-openings/…-remote-chicago-il--…"; SynergisticIT, job 3881,
# "careerbuilder.com/job-details/…-remote-san-jose-ca--…"). Their European sites live on
# other domains (monster.de, monster.co.uk, careerbuilder.de), so only the .com host counts.
# The town in the link is not read: these remote listings carry one the job is not tied to.
# HIR-774: Indeed's US site, www.indeed.com (Block, job 3970, "indeed.com/viewjob?jk=…", "U.S.
# roles are typically open for an average of 55 days"). Indeed's other countries live on their
# own subdomains (de.indeed.com, uk.indeed.com), which never match.
_US_BOARD = re.compile(
    r"^https?://(?:www\.)?(?:monster\.com/job-openings/|careerbuilder\.com/job-details?/"
    r"|indeed\.com/)"
    # HIR-939: Trabajo's US site (Code Metal, job 4302); its other countries have their own
    # subdomains (de.trabajo.org).
    r"|^https?://us\.trabajo\.org/",
    re.I,
)


def link_us(url: str | None) -> bool:
    """Is the posting's link on a US-only job site (JobLeads' /us/ site, HIR-647; Monster's
    and CareerBuilder's .com sites, HIR-769; Indeed's www.indeed.com, HIR-774; us.trabajo.org,
    HIR-939)?"""
    m = _JOBLEADS.match(url or "")
    return bool((m and m.group(1).lower() == "us") or _US_BOARD.match(url or ""))


# "Hamburg or remote within Germany" (DeepRec.ai, job 2628, HIR-769): a tracked city offered
# beside remote work is a place of the job, the way a location "Berlin or remote" is Berlin.
# The city must stand right before "or remote", so a list of offices never reads as one.
_CITY_OR_REMOTE = re.compile(
    r"\b("
    + "|".join(re.escape(a) for al in CITIES.values() for a in al)
    + r")\s+(?:or|oder)\s+(?:fully\s+|100\s?%\s+)?remote\b",
    re.I,
)


# A recruiter's pin line, "📍 Hamburg | 💶 …" (Code Compass, job 4343, HIR-939): the pin's own
# short part only, so a sentence after a pin is not one.
_PIN = re.compile(r"📍[ \t]*([^|\n]{1,40})(?=\||\n|$)")

# The German label for the job's places, "Standort(e): Berlin, Frankfurt a.M., …" (BridgingIT,
# job 1058, HIR-939). Not the plain plural "Standorte:", which may be the company's offices.
_STANDORT_LINE = re.compile(r"^[\s*•·-]*standort(?:\(e\))?\s*:[ \t]*([^\n]{1,200})$", re.I | re.M)


# Head-office mention inside a Location / Standort / pin line (HIR-1078):
# "📍 Remote (Europe), HQ in Berlin", "Standort: Remote (Europe), Firmensitz in Berlin",
# "Location: Remote (Europe), HQ in Berlin". A head office is where the company sits, not
# where a remote hire must work.
_HQ_CLAUSE = re.compile(
    r"(?:^|[,;|–—]|\s+-\s+|(?<=\())\s*"
    r"(?:(?:our|the|company|global|european|eu|us|german|de)\s+)?"
    r"(?:hq|headquarter(?:s|ed)?|head\s+office|hauptsitz|firmensitz)"
    r"(?:\s+(?:in|at|near)|[:\s-])[^,;|–—()\n]*",
    re.I,
)


def named_cities(title: str | None, text: str | None, url: str | None = None) -> list[str]:
    """The tracked cities a posting names as its own place outside the location field
    (HIR-647), in CITIES order: its "Location: …" line, the part of its title after the role,
    an office sentence ("based in our New York office"), a rule on where the hire must live
    ("must be living in Austin TX", HIR-718), a city offered beside remote work ("Hamburg or
    remote within Germany", HIR-769), a metro area the hire must live in ("based in the NYC
    metro area", HIR-779), a "📍 Hamburg" or "Standort(e): …" line (HIR-939), or the town in a
    link on JobLeads' US site. []
    when none does. A remote posting with no city in its location counts under these."""
    found: list[str] = []
    for pat in (_LOCATION_LINE, _PIN, _STANDORT_LINE):
        for m in pat.finditer(text or ""):
            found += _cities_in(_HQ_CLAUSE.sub("", m.group(1)))
    for piece in _TITLE_TAIL.split(title or "")[1:]:
        found += _cities_in(piece)
    for m in _MUST_LIVE_IN.finditer(text or ""):
        found += _cities_in(m.group(1))
    for m in _CITY_OR_REMOTE.finditer(text or ""):
        found += _cities_in(m.group(1))
    for m in _BASED_IN_METRO.finditer(text or ""):
        found += _cities_in(m.group(1))
    for m in _BASED_AT.finditer(text or ""):
        for city, pat in _PATTERNS.items():
            if any(
                re.match(r"\s+office\b", m.group(0)[h.end() :], re.I)
                for h in pat.finditer(m.group(0))
            ):
                found.append(city)
    m = _JOBLEADS.match(url or "")
    if m and m.group(1).lower() == "us":
        found += _cities_in(m.group(2).replace("-", " "))
    return [c for c in CITIES if c in found]


# Where a posting lists the cities the hire may work from (HIR-652): a labelled line
# ("Standorte: Leipzig, Berlin, …", "Location: München, DE" with the other places on the
# lines below it), "am Standort Berlin oder Frankfurt am Main", "für unser Team in Hamburg,
# Berlin oder remote", or a short line that is nothing but a list of places ("BERLIN,
# HAMBURG, COLOGNE, MUNICH, HYBRID", "In Frankfurt am Main, Düsseldorf oder Berlin").
# A company's own list of offices is not one: "Grabarz & Partner gibt es in Hamburg und
# Berlin", "offices in Berlin, London and NYC" carry no such wording, and a clause that
# names an office, a headquarters or "gibt es" is left out even when it does.
_WORK_LABEL = re.compile(
    r"^[\s*•·-]*(?:job\s+|work\s+|office\s+)?(?:locations?|standort(?:e|en|\(e\))?"
    r"|einsatzorte?|arbeitsorte?)\s*:[ \t*_]*([^\n]*)$",
    re.I | re.M,
)
_WORK_PHRASE = re.compile(
    # HIR-1131: "ab sofortan einem unserer deutschen Standorte in München, …, Berlin oder
    # Frankfurt am Main" (Alexander Thamm, job 2789), "sofort an" glued by the board.
    r"(?:\b|(?<=\bsofort))(?:am|an\s+(?:den|unseren?|einem\s+unserer(?:\s+deutschen)?))"
    r"\s+standort(?:en|e)?\b\s*([^\n]{1,150})"
    r"|\b(?:für|fuer)\s+(?:unser(?:e[mn]?)?|das|die|den)\s+team\s+(in\s+[^\n]{1,150})"
    r"|\bfor\s+our\s+(?:team|labs?)\s+(in\s+[^\n]{1,150})"  # labs: Microsoft, job 812 (HIR-718)
    # HIR-743: "This role requires 2 days per week in the office and is based in Munich,
    # Berlin, or Dublin" (Medwing, job 1028). Only the list right after "based in" is read.
    # HIR-891: not when the offices sentence below follows, so it reads every city.
    r"|\b(?:role|position|job|stelle)\b[^.;\n]{0,80}?\bbased\s+in\s+"
    r"(?!(?:any\s+)?one\s+of\s+(?:our\s+|the\s+)?(?:several\s+|many\s+)?offices)([^\n]{1,150})"
    # HIR-820: "based in one of several offices including San Francisco, New York, Los Angeles,
    # Austin, Seattle, or London" (Nominal, job 4207): the hire picks one of the offices.
    r"|\bbased\s+in\s+(?:any\s+)?one\s+of\s+(?:our\s+|the\s+)?(?:several\s+|many\s+)?offices"
    r"(?:\s+(?:including|in)|\s*:)\s+([^\n]{1,150})"
    # HIR-939: "You're based in or near San Francisco, New York, or Washington, DC" (Peregrine,
    # job 4276): where the hire must live, so each city is one of the job's.
    r"|\byou(?:['’]re|\s+are)\s+based\s+in\s+or\s+near\s+([^\n]{1,150})",
    re.I,
)
# HIR-1078: "If/Whether/When you're based in or near X, you can use our offices" is a
# condition, not where the hire must live.
_CONDITIONAL_BEFORE = re.compile(r"\b(?:if|whether|when)\s+$", re.I)
_LIST_SPLIT = re.compile(r"\s*(?:[,;/|•]|\s(?:und|oder|or|and)\s)\s*", re.I)
# "vertreten", "präsent", "present in": where the company is, not where this job is (Deutsche
# InfraSoft, job 329: "Wir sind aktuell an den Standorten Berlin, …, Frankfurt … vertreten",
# while the job itself is "am Standort Leipzig, Berlin, Magdeburg oder Neubrandenburg").
_NOT_WORKPLACE = re.compile(
    r"\b(?:offices?|büros?|niederlassung(?:en)?|hauptsitz|firmensitz|headquarter(?:s|ed)?|hq"
    r"|gibt\s+es|vertreten|präsent|present\s+in)\b",
    re.I,
)
# A section about the company, not the role ("ABOUT MISTRAL", "Über uns", "Who we are"):
# a list of places in it is the company's offices (mistral.ai, job 1972: "Locations: Paris,
# London, Munich, …" under "ABOUT MISTRAL"). "About you" and "About the role" are not.
_ABOUT_HEADING = re.compile(
    r"^(?:(?:about|über)\b(?!\s+(?:you|dich|sie|the\s+role|this\s+role|the\s+job|the\s+position"
    r"|die\s+(?:stelle|rolle|position))\b)|who\s+we\s+are\b|wer\s+wir\s+sind\b|das\s+sind\s+wir\b"
    r"|(?:unser\s+)?unternehmen\b|our\s+company\b|company\s+(?:description|overview)\b)",
    re.I,
)
_HEADING_MAX = 60


def _heading(line: str) -> bool:
    """Is this line a section heading: short, not a bullet, no list separator, no closing
    punctuation, and a colon only at its end ("Deine Aufgaben:")? A line naming two or more
    of our cities is a list of places, never a heading ("BERLIN, HAMBURG, MUNICH", "Berlin
    oder München", "Standort Berlin oder Frankfurt am Main")."""
    s = line.strip().strip("*_#").strip()
    body = s[:-1].rstrip() if s.endswith(":") else s
    return bool(
        body
        and len(body) <= _HEADING_MAX
        and len(body.split()) <= 6
        and body[0].isalpha()
        and not any(ch in body for ch in ":,;/|•")
        and body[-1] not in ".!?"
        and len(_cities_in(body)) < 2
    )


# A singular "Standort:" / "Location:" label names this job's place, so it ends a company
# section even with no heading before it. The plural ("Locations:", "Standorte:") does not:
# inside a company section it is the company's list of offices (mistral.ai, job 1972).
_SINGULAR_LABEL = re.compile(
    r"^[\s*•·-]*(?:job\s+|work\s+)?(?:location|standort|einsatzort|arbeitsort)\s*:", re.I
)


_CLAUSE_END = re.compile(r"\.(?:\s|$)|[;!?]|\n")
_LIST_LINE_MAX = 100  # a line of places; a sentence is longer, or has long pieces
_LIST_PIECE_WORDS = 3  # "Frankfurt am Main"


def _clause(s: str) -> str:
    """The text up to the end of its sentence."""
    m = _CLAUSE_END.search(s)
    return s[: m.start()] if m else s


def _list_line_cities(line: str) -> list[str]:
    """The tracked cities a line that is only a list of places names, or []. The list must
    name two tracked cities, so a heading or a one-word line is never read as one."""
    line = re.sub(r"^[\s*•·-]*(?:in\s+)?", "", line.strip(), flags=re.I).strip(" .*_")
    if not line or len(line) > _LIST_LINE_MAX or _NOT_WORKPLACE.search(line):
        return []
    pieces = [p for p in _LIST_SPLIT.split(line) if p.strip()]
    if len(pieces) < 2 or any(len(p.split()) > _LIST_PIECE_WORDS for p in pieces):
        return []
    cities = _cities_in(line)
    return cities if len(cities) >= 2 else []


def _leading_list(clause: str) -> str:
    """The list of places a clause starts with: its pieces up to the first one longer than a
    place name ("London, working with our team in Berlin" is "London")."""
    kept = []
    for piece in _LIST_SPLIT.split(clause):
        if len(piece.split()) > _LIST_PIECE_WORDS:
            break
        kept.append(piece)
    return ", ".join(kept)


# A US pay line per city (HIR-743: Capital One's "San Francisco, CA: $293,600 - $335,100 for
# Director, Machine Learning Engineer San Jose, CA: $293,600 …", job 3718): pay is stated
# for each city the hire may work in. The city must end right at its state code.
_PAY_LINE = re.compile(r",\s*(?-i:[A-Z]{2})\s*:\s*\$\s?\d")
_AMAZON_PAY_LINE = re.compile(
    r"^[ \t*•·-]*(?P<town>[^\n,]{2,40}),\s*(?P<state>(?-i:[A-Z]{2})),\s*"
    r"(?:(?-i:USA|US)|United States)\s*[-–—:]\s*"
    r"\$?\s?\d[\d,.]*(?:\s*[-–—]\s*\$?\s?\d[\d,.]*)?\s*(?:USD)?\s*"
    r"(?:annually|per\s+year|/\s*y(?:ea)?r|hourly|per\s+hour)\b",
    re.I | re.M,
)

# The same lines with the country first (HIR-1131: "USA, NY, New York - 158,100.00 -
# 213,800.00 USD annually", AWS, job 4493).
_AMAZON_PAY_LINE_US_FIRST = re.compile(
    r"^[ \t*•·-]*(?:(?-i:USA|US)|United States),\s*(?P<state>(?-i:[A-Z]{2})),\s*"
    r"(?P<town>[^\n,]{2,40}?)\s+[-–—]\s*"
    r"\$?\s?\d[\d,.]*(?:\s*[-–—]\s*\$?\s?\d[\d,.]*)?\s*(?:USD)?\s*"
    r"(?:annually|per\s+year|/\s*y(?:ea)?r|hourly|per\s+hour)\b",
    re.I | re.M,
)


def pay_line_cities(text: str | None) -> list[str]:
    """The tracked cities a posting states US pay for, one line per city ("San Francisco,
    CA: $…", HIR-743; "Boston, MA, USA - 129,000.00 USD Annually", HIR-769; "USA, NY, New
    York - 158,100.00 - 213,800.00 USD annually", HIR-1131), in CITIES order."""
    found: list[str] = []
    for m in _PAY_LINE.finditer(text or ""):
        tail = text[max(0, m.start() - 40) : m.start() + len(m.group(0).split(":")[0])]
        for city, pat in _PATTERNS.items():
            if any(h.end() in (len(tail), tail.rfind(",")) for h in pat.finditer(tail)):
                found.append(city)
    # HIR-769: Amazon's lines, one per city at the start of a line ("Boston, MA, USA -
    # 129,000.00 USD Annually", AWS, job 3827). The city must start the line, so "East Palo
    # Alto, CA, USA" is not Palo Alto (San Jose). Include the state code so "Bellevue, WA"
    # and "Cambridge, MA" match Seattle and Boston (HIR-1180).
    for line in (_AMAZON_PAY_LINE, _AMAZON_PAY_LINE_US_FIRST):
        for m in line.finditer(text or ""):
            place = f"{m.group('town').strip()}, {m.group('state')}"
            for city, pat in _PATTERNS.items():
                h = pat.search(place)
                if h and h.start() == 0:
                    found.append(city)
    return [c for c in CITIES if c in found]


# A bare city-only footer at the end of a posting ("Berlin | Hamburg | München", HIR-655)
# is the company's office bar, not this job's places, unless it opens with "In " or names a
# work mode / choice ("Hybrid", "Remote", "oder", "or"). Also handles a trailing copyright /
# imprint line right below the office bar.
_FOOTER_KEEP = re.compile(r"^\s*[\s*•·-]*in\b|\b(?:hybrid|remote|oder|or)\b", re.I)
_COPYRIGHT_LINE = re.compile(
    r"^\s*(?:©|\(c\)|copyright\b|impressum\b|imprint\b"
    r"|all\s+rights\s+reserved\b|alle\s+rechte\s+vorbehalten\b)",
    re.I,
)


def work_cities(text: str | None) -> list[str]:
    """The tracked cities a posting's text lists as where the hire may work (HIR-652), in
    CITIES order: a "Standorte:" / "Location:" line (with the place lines right under it),
    "am Standort X oder Y", "für unser Team in X, Y oder remote", "based in one of several
    offices including X, Y or Z" (HIR-820), "you're based in or near X or Y" (HIR-939), or a line that is only a
    list of two or more of our cities. [] when none does. Never a city the text names only
    as one of the company's offices, nothing inside a section about the company
    ("About us", "Über uns", "Who we are"), which runs to the next heading, and never a bare
    city-only footer at the very end of a multi-line posting (HIR-655)."""
    if not text:
        return []
    found: list[str] = []
    lines = text.splitlines()
    non_empty = [idx for idx, ln in enumerate(lines) if ln.strip()]
    footer_idx = non_empty[-1] if non_empty else -1
    if len(non_empty) >= 2 and _COPYRIGHT_LINE.match(lines[footer_idx]):
        footer_idx = non_empty[-2]
    about = False
    for i, line in enumerate(lines):
        label = _WORK_LABEL.match(line)
        if _SINGULAR_LABEL.match(line):
            about = False
        elif not label and _heading(line):
            # A label standing alone ("Standort:", places below it) is read, not a heading.
            about = bool(_ABOUT_HEADING.match(line.strip().strip("*_#").strip()))
            continue
        if about:
            continue
        for p in _WORK_PHRASE.finditer(line):
            if p.lastindex == 6 and _CONDITIONAL_BEFORE.search(line[: p.start()]):
                continue
            clause = _clause(next(g for g in p.groups() if g is not None))
            if p.lastindex in (4, 5, 6):
                clause = _leading_list(clause)
            if not _NOT_WORKPLACE.search(clause):
                found += _cities_in(clause)
        m = label
        if m:
            parts = [m.group(1)] if m.group(1).strip() else []
            # The places under the label, one per line ("Berlin, DE, 10178"), until a blank
            # line or the next "Label:" line; the first line too when the label stood alone.
            for nxt in lines[i + 1 : i + 8]:
                if not nxt.strip() or ":" in nxt or len(nxt.strip()) > 40:
                    break
                parts.append(nxt)
            for part in parts:
                found += _cities_in(_clause(_HQ_CLAUSE.sub("", part)))
            continue
        if not (i == footer_idx and len(non_empty) >= 4 and not _FOOTER_KEEP.search(line)):
            found += _list_line_cities(line)
    return [c for c in CITIES if c in found]


# Qualifiers allowed in a title-tail place list (HIR-655: "… - Hybrid, Berlin/Frankfurt",
# job 1118). Every item in the split piece must be made only of tracked/known cities and
# these qualifiers so company names ("London & Partners", "New York & Company") and prose
# clauses ("Supporting our London, Berlin and Munich teams") reject the whole piece.
_TITLE_CITY_QUALIFIERS = frozenset(
    """
    am main city area metro de germany deutschland uk us usa nl ca ny tx wa ma il
    hybrid remote remotely onsite on site office flexible fully full time part
    location standort in at or oder and und 100
    """.split()
)
_TITLE_LIST_SPLIT = re.compile(r"\s*(?:[,;/|&•]|\s+(?:or|and|oder|und)\s+)\s*", re.I)


def title_work_cities(title: str | None) -> list[str]:
    """Tracked cities listed in the part of a title after the role (HIR-655), in CITIES order.

    Reads tail pieces after `_TITLE_TAIL` ("… - Hybrid, Berlin/Frankfurt", "… (Berlin / Munich)")
    and keeps cities from a piece only when every item in that piece contains no words beyond
    city names and place/work-mode qualifiers (`_TITLE_CITY_QUALIFIERS`), so "… - Boston
    Dynamics", "… - London & Partners", or "… - Supporting our London, Berlin and Munich teams"
    adds nothing."""
    if not title:
        return []
    found: list[str] = []
    for piece in _TITLE_TAIL.split(title)[1:]:
        cleaned = piece.strip(" ()[].,;:")
        if not cleaned:
            continue
        piece_cities: list[str] = []
        valid_piece = True
        for item in _TITLE_LIST_SPLIT.split(cleaned):
            item = item.strip(" ()[].,;:")
            if not item:
                continue
            cities = _cities_in(item)
            rest = item
            for city in cities:
                rest = _PATTERNS[city].sub(" ", rest)
            leftover = [
                w
                for w in re.findall(r"[a-zäöüß0-9]+", rest.lower())
                if w not in _TITLE_CITY_QUALIFIERS and w not in _STEPSTONE_OTHER_CITIES
            ]
            if leftover:
                valid_piece = False
                break
            piece_cities.extend(cities)
        if valid_piece and piece_cities:
            found.extend(piece_cities)
    return [c for c in CITIES if c in found]


# StepStone job listing URLs encode the listing's own work locations between the title and the
# employer name (HIR-655: PTA, job 204, "…-Berlin-Dresden-Duesseldorf-Frankfurt-Hamburg-…-
# Muenchen-u-a-PTA-GmbH--14670162-inline.html"). Only a contiguous run of 2+ German/European
# cities counts, and US cities / city-prefixed employer names ("Berlin-Chemie-AG",
# "Hamburg-Sued", "Frankfurt-School-of-Finance", "Munich-Re") are excluded.
_STEPSTONE_SLUG = re.compile(
    r"^https?://(?:www\.)?stepstone\.(?:de|at)/stellenangebote--([^?#]+?)--\d+(?:-inline)?\.html(?:[?#]|$)",
    re.I,
)
_STEPSTONE_TRACKED: dict[str, str] = {
    "berlin": "Berlin",
    "hamburg": "Hamburg",
    "frankfurt": "Frankfurt",
    "muenchen": "Munich",
    "münchen": "Munich",
    "munich": "Munich",
    "london": "London",
    "amsterdam": "Amsterdam",
}
_STEPSTONE_OTHER_CITIES = frozenset(
    """
    aachen augsburg basel bern bielefeld bochum bonn braunschweig bremen chemnitz cologne
    darmstadt dortmund dresden duesseldorf düsseldorf duisburg erfurt erlangen essen freiburg
    goettingen göttingen graz halle hannover heidelberg heilbronn ingolstadt jena karlsruhe
    kassel kiel koblenz koeln köln konstanz leipzig leverkusen linz ludwigshafen luebeck
    lübeck magdeburg mainz mannheim muenster münster nuernberg nürnberg nuremberg offenbach
    oldenburg osnabrueck osnabrück passau pforzheim potsdam regensburg reutlingen rostock
    saarbruecken saarbrücken salzburg stuttgart trier ulm vienna walldorf wien wiesbaden
    wolfsburg wuerzburg würzburg wuppertal zuerich zürich zurich
    """.split()
)
# Employer/institution/legal tokens that, immediately following a city token in a StepStone
# slug, mark a city-prefixed employer name ("Berlin-Chemie-AG", "Hamburg-Sued",
# "Frankfurt-School-of-Finance", "Munich-Re") rather than a work location.
_STEPSTONE_EMPLOYER_NEXT = frozenset(
    """
    academy ag airlines airport allgemeine bank brands capital chemie clinic college
    commercial consulting corp digital energy ev flughafen gmbh group health hospital inc
    institut institute kg labs ltd media messe nord ohg ost partners pharma re rundschau
    school se solutions sparkasse stadtwerke sud sued süd systems technologies ug
    universitaet universität university ventures verkehrsbetriebe verlag wasserbetriebe
    west zeitung
    """.split()
)


def stepstone_link_cities(url: str | None) -> list[str]:
    """Tracked cities from a multi-city run in a StepStone `.de`/`.at` listing URL (HIR-655),
    in CITIES order. Requires a contiguous run of at least two distinct cities in the URL slug
    so single-city listings and employer names ("Boston-Consulting-Group", "Munich-Re",
    "Berlin-Chemie-AG", "Hamburg-Sued", "Frankfurt-School-of-Finance", "Bank-of-Berlin")
    never add a city."""
    m = _STEPSTONE_SLUG.match(url or "")
    if not m:
        return []
    tokens = [t.lower() for t in urllib.parse.unquote(m.group(1)).split("-") if t]
    found: list[str] = []
    run_cities: list[str] = []
    run_tracked: list[str] = []

    def _flush() -> None:
        if len(set(run_cities)) >= 2:
            found.extend(run_tracked)
        run_cities.clear()
        run_tracked.clear()

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok in _STEPSTONE_TRACKED:
            if nxt in _STEPSTONE_EMPLOYER_NEXT:
                _flush()
                i += 2
                continue
            city = _STEPSTONE_TRACKED[tok]
            run_cities.append(city)
            run_tracked.append(city)
            # "Frankfurt-am-Main" is one city token.
            if tok == "frankfurt" and tokens[i + 1 : i + 3] == ["am", "main"]:
                i += 3
                continue
            i += 1
            continue
        if tok in _STEPSTONE_OTHER_CITIES:
            if nxt in _STEPSTONE_EMPLOYER_NEXT:
                _flush()
                i += 2
                continue
            run_cities.append(tok)
            i += 1
            continue
        if run_cities and tok == "u" and nxt == "a":
            # "...-Muenchen-u-a-..." ("und andere") ends the city run cleanly.
            _flush()
            i += 2
            continue
        _flush()
        i += 1
    _flush()
    return [c for c in CITIES if c in found]


# A fully remote job open to people living in Europe (HIR-779: Mimica's "This is a fully
# remote position. To make sure we work well together, we're only considering candidates
# based in the UK or Europe", job 4103, filed under London only). The residence sentence must
# name Europe, the EU or the EEA, and sit in the same paragraph as the fully-remote phrase.
_LIVING_IN_EUROPE = re.compile(
    r"\b(?:candidates?|applicants?|people|anyone|you)\s+(?:who\s+(?:are|is)\s+)?"
    r"(?:based|located|living|residing|resident)\s+(?:in|within|across)\s+(?:the\s+)?"
    r"(?:[^.\n]{1,30}?\s(?:or|and)\s+(?:the\s+|anywhere\s+in\s+)?)?"
    r"(?:Europe|European\s+Union|(?-i:EU|EEA))(?!\w)",
    re.I,
)


# The role itself is remote across Europe, in one sentence (HIR-1000): Recare's "the role is
# fully remote within the European time zone" (job 4428) and DocuSketch's "The position will be
# remote in any location of choice in Europe" (job 4442), both filed under Berlin only. The
# sentence must be about the role or be a "Location:" line; one that turns to the team, the
# company or its customers before the remote words is not.
# HIR-1076: any negation before the remote words ("isn't", "cannot be", "no longer") refuses
# it, as "not" did.
_ROLE_REMOTE_IN_EUROPE = re.compile(
    r"(?:\b(?:role|position|job)\b|\blocation\s*:)"
    r"(?:(?!\b(?:not|never|cannot|no\s+longer|\w+n['’]t|team|company|we|our|customers?)\b)"
    r"[^.;\n]){0,60}?"
    r"(?:\b(?:fully|100\s?%)\s+remote(?:ly)?\s+(?:within|in|across|throughout)"
    r"|\bremote(?:ly)?\s+(?:in|from)\s+any(?:where|\s+(?:location|place|country)\b[^.;,\n]{0,15}?)"
    r"\s+(?:with)?in)"
    r"\s+(?:the\s+)?(?:Europe|European\s+(?:Union|time\s*zones?)|(?-i:EU|EEA))(?!\w)",
    re.I,
)


# A share of the year the remote work is limited to, straight after the remote words ("from
# anywhere in the EU for up to 30 days a year", "for 4 weeks per year"): a benefit of an office
# job, not a remote role (HIR-1076). A yearly holiday or team meetup later in the sentence is
# not one.
_TIME_PER_YEAR = re.compile(
    r"\s*,?\s*for\s+(?:up\s+to\s+|a\s+maximum\s+of\s+|at\s+most\s+)?"
    r"(?:\d+|a\s+few|several)\s+(?:days?|weeks?|months?)\s+(?:a|per|each|every|of\s+the)\s+"
    r"(?:year|annum)\b",
    re.I,
)


_SENTENCE_BREAK = re.compile(
    r"\n"
    r"|(?<!\b[A-Za-z])\.(?=\s|$)"
    r"|(?<=\b[A-Z])\.(?=\s+(?!(?:Citizens?|Residents?|Persons?|Only)\b)[A-Z])"
)


def _sentence_around(text: str, m: re.Match) -> str:
    start = 0
    end = len(text)
    for b in _SENTENCE_BREAK.finditer(text):
        if b.end() <= m.start():
            start = b.end()
        elif b.start() >= max(m.end() - 1, m.start()):
            end = b.start() if b.group() == "\n" else b.end()
            break
    return text[start:end]


def _non_eu_residence_alone(text: str) -> bool:
    """A residence sentence that limits the hire to a country outside the EU and names no
    EU-wide region ("Candidates must be based in the UK.")."""
    return any(not _EU_WIDE.search(_sentence_around(text, m)) for m in _NON_EU_ONLY.finditer(text))


# Residence wording that limits the hire to a country outside the EU, rather than adding
# one as an option ("but you must be based in the UK", "UK-only", "US residents"). Used
# inside a sentence that already names Europe/EU, where declarative "candidates can also be
# based in the UK" or "with candidates based in the UK also welcome" widens the role rather
# than narrowing it (HIR-1076 review round 3). Short country codes are case-sensitive so
# ordinary words ("contact us only via email") never match.
_NON_EU_COUNTRY_CASE = (
    r"(?:(?-i:US|U\.S\.|USA|U\.S\.A\.|LATAM|UK)"
    r"|United States|Canada|North America|Latin America|India|United Kingdom)(?!\w)"
)
_NON_EU_LIMIT = re.compile(
    r"\b(?:must|need to|needs to|required to|should)\s+(?:be\s+)?"
    r"(?:located|based|resid\w*|living|live)\s+in\s+(?:the\s+)?"
    + _NON_EU_COUNTRY_CASE
    + r"|\bauthori[sz](?:ed|ation) to work in the (?:(?-i:USA|US|U\.S\.A?\.?)|United States)(?!\w)"
    + r"|\b"
    + _NON_EU_COUNTRY_CASE
    + r"[- ]only\b"
    + r"|\b(?-i:US|U\.S\.) (?:citizens?|residents?|persons?)\b",
    re.I,
)


def _non_eu_limit_alone(sentence: str) -> bool:
    """Does `sentence` limit the hire to a non-EU country without also naming an EU-wide
    region or Germany after it ("must be based in the UK", not "must be based in the UK or
    the EU" / "UK or Europe" / "UK or Germany")?"""
    return any(not _EU_WIDE.search(sentence[lm.end() :]) for lm in _NON_EU_LIMIT.finditer(sentence))


# A "Location: EU\n(Remote)" or "Location: Europe (Remote)" block (HIR-655: Makersite, job
# 1753, "Location: EU\n\n(Remote)"). Requires an EU-wide region (not Germany alone, which is
# HIR-498's GERMAN_CITIES) and either a same-line remote marker (never negated: "Remote: No",
# "Remote: Nein", "Remote not available", "Non-remote") or a standalone "(Remote)" / "Remote"
# / "Remote: Yes" line right below it.
_REMOTE_NEGATED_AFTER = (
    r"(?!\s*(?::\s*(?:no|nein|false|none|not|nicht|unavailable)\b"
    r"|(?:work\s+)?(?:is\s+)?(?:not|nicht)\b"
    r"|unavailable\b))"
)
_LOCATION_EU_REMOTE = re.compile(
    r"^[\s*•·-]*(?:job\s+|work\s+)?location\s*:[ \t]*"
    r"(?:(?:the\s+)?(?:Europe|European\s+Union|(?-i:EU|EEA|EMEA))"
    r"(?:(?:[ \t]*[,/–—-][ \t]*|[ \t]+)\(?[ \t]*(?:fully\s+|100\s?%\s+)?(?<!non-)remote\b"
    + _REMOTE_NEGATED_AFTER
    + r"|[ \t\u00a0]*\n[\s\u00a0]*(?:\([ \t]*(?:fully\s+|100\s?%\s+)?(?<!non-)remote"
    r"(?:\s*[-–—,/]\s*(?:eu|eea|emea|europe))?[ \t]*\)"
    r"|(?:fully\s+|100\s?%\s+)?(?<!non-)remote(?:\s*:\s*yes)?)[ \t\u00a0]*$)"
    r"|\(?[ \t]*(?:fully\s+|100\s?%\s+)?(?<!non-)remote\b" + _REMOTE_NEGATED_AFTER + r"[ \t)*,/-]*"
    r"(?:(?:in|within|across)\s+)?(?:the\s+)?(?:Europe|European\s+Union|(?-i:EU|EEA|EMEA))(?!\w))",
    re.I | re.M,
)

# "Remote-First Flexibility – Work from anywhere in the EU" (HIR-655: Makersite, job 1753).
# Counts only in the same paragraph as an explicit full/remote-first phrase (not "work from
# anywhere" itself, which would self-trigger on a workation perk) and not when followed by a
# days-per-year limit (`_TIME_PER_YEAR`, HIR-1076) or set office time.
_REMOTE_FIRST_OR_FULL = re.compile(
    r"\b(?:fully\s+remote|100\s?%\s*remote|remote[- ]first|remote[- ]only|fully\s+distributed)\b",
    re.I,
)
_WORK_ANYWHERE_EU = re.compile(
    r"\bwork(?:ing)?\s+(?:remotely\s+)?from\s+anywhere\s+(?:with)?in\s+(?:the\s+)?"
    r"(?:Europe|European\s+Union|(?-i:EU|EEA))(?!\w)",
    re.I,
)


def remote_open_to_europe(text: str | None) -> bool:
    """Does one paragraph of the posting say the job is fully remote and open to people
    living in Europe (HIR-779), or one sentence that the role is remote across Europe, with no
    set office time (HIR-1000), or a "Location: EU\\n(Remote)" / "Remote-First … work from
    anywhere in the EU" statement (HIR-655)? A posting stored under a city then counts as
    Remote (EU) too. The sentence is not one when it limits the remote work to days a year, or
    the hire to one country outside the EU, in that sentence ("but you must be based in the UK")
    or in a residence sentence of its own that names no EU-wide region (HIR-1076, as HIR-589)."""
    text = text or ""
    office_required = required_office_time(text)
    for m in _ROLE_REMOTE_IN_EUROPE.finditer(text):
        sentence = _sentence_around(text, m)
        if _TIME_PER_YEAR.match(text, m.end()) or _non_eu_limit_alone(sentence):
            continue
        if _non_eu_residence_alone(text):
            continue
        if not office_required:
            return True
    blocked = bool(
        office_required
        or _ONSITE_ONLY.search(text)
        or _ONSITE_LOCATION.search(text)
        or primary_work_site(text)
        or _NOT_REMOTE.search(text)
        or _non_eu_residence_alone(text)
        or _germany_sentences(text)
    )
    if not blocked:
        for m in _LOCATION_EU_REMOTE.finditer(text):
            sentence = _sentence_around(text, m)
            if _TIME_PER_YEAR.search(sentence) or _non_eu_limit_alone(sentence):
                continue
            return True
    for para in text.split("\n"):
        if (
            not office_required
            and _STRONG_REMOTE_TEXT.search(para)
            and _LIVING_IN_EUROPE.search(para)
        ):
            return True
        if blocked or not _REMOTE_FIRST_OR_FULL.search(para):
            continue
        for m in _WORK_ANYWHERE_EU.finditer(para):
            if _TIME_PER_YEAR.match(para, m.end()) or _non_eu_limit_alone(
                _sentence_around(para, m)
            ):
                continue
            return True
    return False


# A hybrid job offered with relocation to one place (HIR-805: Celonis's "a relocation
# opportunity to Germany. Right to work in the region and fluent German will be required" and
# "a flexible hybrid work model", job 1680, came in from arbeitnow as remote). The hire moves
# to that place and works from its office part of the week: not remote work. The place must
# be a name (a capital letter), so "willing to relocate to work with us" is not one.
_RELOCATION_TO = re.compile(
    r"\brelocat\w*\s+(?:(?:opportunity|assistance|support|package|help|offered)\s+)?to\s+"
    r"(?:the\s+)?(?-i:[A-Z])",
    re.I,
)
_HYBRID = re.compile(r"\bhybrid\b", re.I)


def relocation_hybrid(text: str | None) -> bool:
    """Does the posting offer relocation to a named place and a hybrid way of working, with
    no strong remote phrase ("fully remote", "remote-first") anywhere (HIR-805)?"""
    return bool(
        text
        and _RELOCATION_TO.search(text)
        and _HYBRID.search(text)
        and not _STRONG_REMOTE_TEXT.search(text)
    )


def is_remote_eu(
    location_raw: str | None, title: str | None = None, text: str | None = None
) -> bool:
    if title_restricts_to_non_eu(title) or text_ties_to_non_eu(title, text):
        return False
    if relocation_hybrid(text):
        return False  # HIR-805: relocation to one place and a hybrid model is not remote
    if text and _ONSITE_ONLY.search(text):
        return False  # HIR-718: the posting says the job is done in the office only
    if text and _ONSITE_LOCATION.search(text):
        return False  # HIR-774: the posting's location line says on-site
    if required_office_time(text) or primary_work_site(text):
        return False  # HIR-743: set office time, or a site of its own, is not remote work
    kind = _remote_kind(location_raw, title, text)
    if kind == "eu":
        return True
    if kind == "open" and remote_only_as_benefit(text) and not _REMOTE.search(title or ""):
        return False  # HIR-769: a bare "Remote" beside a text whose only remote is a benefit
    return kind == "open" and not (text and _NON_EU_ONLY.search(text))


def place_of(
    location_raw: str | None,
    title: str | None = None,
    text: str | None = None,
    url: str | None = None,
) -> str | None:
    """A tracked city, else REMOTE_EU, else None: the first of `places_of`."""
    return (places_of(location_raw, title, text, url) or [None])[0]


# Vaia's talents site writes a town between the company and the listing's slug
# (talents.vaia.com/companies/nubeero-limited/new-york/…-remote-usa-…, job 4117; …/mcgraw-hill/
# chicago/remote-…, job 4144, HIR-806). For a remote job it is the town of the search that found
# it, the way JobLeads' European sites write theirs (HIR-686).
_VAIA_TOWN = re.compile(r"^https?://(?:www\.)?talents\.vaia\.com/companies/[^/]+/([^/?#]+)/", re.I)

# A posting that says, in its own words, that the job is remote (HIR-806): a strong phrase
# ("fully remote"), a worldwide phrase, a location line that is remote ("Location: Remote",
# "Location Type: Remote", inline in a one-line posting), "this remote position", or a remote
# title. Hybrid and on-site wording, or set office time, takes it back (Tekfortune's "remote or
# hybrid work in the PST zone", job 3302, keeps its San Jose).
_REMOTE_LOCATION_WORDS = re.compile(
    r"\blocation(?:\s+type)?\s*:\s*(?:100\s?%\s+|fully\s+)?remote\b"
    # HIR-1131: "in a Remote full‑time role" (AmperaTech AI, job 4464).
    r"|\b(?:this|the|a)\s+(?:\w+\s+)?remote\s+(?:(?-i:US|U\.S\.)\s+)?(?:full[-‑\s]time\s+)?"
    r"(?:position|role|job|opportunity)\b"
    # HIR-820: Netflix's "… - Machine Learning Remote, United States" (job 4218).
    r"|\bremote\s*[-–—,]\s*United\s+States\b",
    re.I,
)

# "This role is not eligible for 100% remote work" (Slalom, job 2703, HIR-820). Only a
# sentence about the job itself (HIR-891): "We do not require remote employees to travel" or
# "Whether or not you have worked remote before" leaves a remote job remote.
# HIR-1076: "is currently not", "cannot be", "can't be", "is no longer" are the same refusal;
# "This is not your average remote job" is not one (a word that compares the job to others).
_NOT_REMOTE_ROLE = r"\b(?:role|position|job|opportunity)\s+"
_NOT_REMOTE_REFUSE_VERB = (
    r"(?:(?:offer|allow|support|permit|provide|include|enable|accommodate)s?|qualif(?:y|ies))"
)
_NOT_REMOTE = re.compile(
    # A bare "not" needs its verb ("role is not", "role does not"): "This role not only offers
    # fully remote work" is no refusal; nor is "not only".
    # Copula / "be" refusals ("is not", "isn't", "will never be", "will not be", "cannot be",
    # "can't be", "is no longer", HIR-1076 review rounds 2–3):
    r"(?:" + _NOT_REMOTE_ROLE + r"(?:(?:is|will\s+be)\s+(?:currently\s+)?(?:not|never|no\s+longer)"
    r"|isn['’]t"
    r"|(?:(?:will|can|could|may|would|should)\s+(?:currently\s+)?(?:not|never|no\s+longer)"
    r"|(?:currently\s+)?(?:cannot|no\s+longer)|(?:can|won|wouldn|shouldn|couldn)['’]t)\s+be)\s+"
    r"(?!only\b)(?:(?!require\w*\b)\w+\s+){0,3}"
    # Active-verb refusals ("does not allow", "never offers", "cannot support"): only verbs
    # that refuse remote work, so "does not expect remote employees to travel", "never asks
    # remote staff to relocate", "does not need remote experience", and "doesn't mean remote
    # employees are second class" stay remote (HIR-1076 review round 3).
    r"|"
    + _NOT_REMOTE_ROLE
    + r"(?:(?:does|will|can|could|may|would|should)\s+(?:currently\s+)?(?:not|never|no\s+longer)"
    r"|(?:currently\s+)?(?:never|cannot|no\s+longer)"
    r"|(?:doesn|can|won|wouldn|shouldn|couldn)['’]t)\s+"
    + _NOT_REMOTE_REFUSE_VERB
    + r"\s+(?:\w+\s+){0,2}"
    # Only after "This is not": a word comparing the job to others is no refusal, with or
    # without "a", "the" or "your" before it ("not your average", "not a typical"). "This is
    # not an entirely remote role" still refuses.
    r"|\bthis\s+is\s+not\s+"
    r"(?!(?:(?:your|our|the|a|an)\s+)?(?:only|just|another|typical|average|ordinary|usual"
    r"|regular|standard|traditional|classic)\b)(?:\w+\s+){0,3})(?:(?:100\s?%|fully)\s+)?remote\b"
    r"|\bnot\s+an?\s+(?:(?:100\s?%|fully)\s+)?remote\s+(?:(?-i:US|U\.S\.)\s+)?"
    r"(?:(?:full|part)[-‑\s]time\s+)?(?:role|position|job|opportunity)\b",
    re.I,
)


# German wording that says the job itself is remote ("Die Stelle ist komplett remote.",
# "Du arbeitest vollständig remote.", "Arbeitsort: Remote", HIR-1227). A label line must
# contain only remote filler words and/or exact EU-wide region tokens (no town names,
# non-EU/single-country qualifiers, negations, or "Homeoffice möglich" perks).
_GERMAN_REMOTE_LABEL = re.compile(
    r"\b(?:arbeitsort|einsatzort|standort|ort)\s*:[ \t]*([^\n]{1,100})",
    re.I,
)
_GERMAN_REMOTE_PHRASE = re.compile(
    r"(?<!\bnicht\s)\b(?:komplett|vollständig|rein)\s+remote\b",
    re.I,
)
_GERMAN_REMOTE_FILLER = (_FILLER - {"possible", "hybrid"}) | frozenset(
    {"komplett", "vollständig", "rein"}
)
_GERMAN_LABEL_NEGATION = re.compile(r"\b(?:nicht|kein\w*|not|no)\b", re.I)


def _german_remote_job(text: str) -> bool:
    """Does German wording say the job itself is remote (HIR-1227)?"""
    if _GERMAN_REMOTE_PHRASE.search(text):
        return True
    for m in _GERMAN_REMOTE_LABEL.finditer(text):
        value = m.group(1).strip()
        if not _REMOTE.search(value) or _GERMAN_LABEL_NEGATION.search(value):
            continue
        tokens = re.findall(r"[a-zäöüß0-9]+", value.lower())
        if tokens and all(w in _GERMAN_REMOTE_FILLER or _EU_WIDE.fullmatch(w) for w in tokens):
            return True
    return False


def says_remote_job(title: str | None, text: str | None) -> bool:
    """Does the posting say the job is remote, with no hybrid or on-site wording (HIR-806)?"""
    text = text or ""
    remote = (
        _STRONG_REMOTE_TEXT.search(text)
        or _WORLDWIDE_REMOTE.search(text)
        or _REMOTE_LOCATION_WORDS.search(text)
        or _german_remote_job(text)
        or _REMOTE.search(title or "")
    )
    return bool(
        remote
        and not _NOT_REMOTE.search(text)
        and not _HYBRID.search(text)
        and not _HYBRID.search(title or "")
        and not _ONSITE_ONLY.search(text)
        and not required_office_time(text)
    )


def link_search_town_cities(url: str | None) -> list[str]:
    """The tracked cities in the town part of a Vaia talents link (HIR-806), or []."""
    m = _VAIA_TOWN.match(url or "")
    return _cities_in(urllib.parse.unquote(m.group(1)).replace("-", " ")) if m else []


# New York in a list of US states is the state (HIR-820: Zillow's "In California, Connecticut,
# Maryland, Massachusetts, New Jersey, New York, Washington state, and Washington DC the
# standard base pay range", job 4174): at least two other states right before or after it.
_US_STATE = (
    r"(?:Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida"
    r"|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland"
    r"|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada"
    r"|New\s+Hampshire|New\s+Jersey|New\s+Mexico|North\s+Carolina|North\s+Dakota|Ohio|Oklahoma"
    r"|Oregon|Pennsylvania|Rhode\s+Island|South\s+Carolina|South\s+Dakota|Tennessee|Texas|Utah"
    r"|Vermont|Virginia|Washington(?:\s+state)?|West\s+Virginia|Wisconsin|Wyoming)"
)
# The US towns a role is offered in (HIR-1131: "The full-time, onsite role is available in
# Carlsbad, California; Lafayette, Indiana; or Northern Virginia", job 4499, filed under Los
# Angeles). Every place in the list must be a town or an area with its state.
_AVAILABLE_IN = re.compile(
    r"\b(?:role|position|job)\s+is\s+available\s+(?:on[- ]?site\s+)?in\s+([^.\n]{3,200})", re.I
)
_TOWN_AND_STATE = re.compile(
    rf"^\s*(?:(?:or|and)\s+)?([A-Z][\w' -]*?)(?:\s*,\s*|\s+)({_US_STATE})\s*$"
)


def _available_elsewhere(cities: list[str], text: str | None) -> bool:
    """Does the posting list the US towns its role is available in, none of them a tracked
    city or near one of `cities` (HIR-1131)?"""
    m = _AVAILABLE_IN.search(text or "")
    if not m or _cities_in(m.group(1)):
        return False
    towns = [_TOWN_AND_STATE.match(p) for p in m.group(1).split(";")]
    return all(t and not _near_any(f"{t.group(1)}, {t.group(2)}", cities) for t in towns)


_AND = r"(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+)"
_STATE_NEW_YORK = re.compile(
    rf"(\b{_US_STATE}{_AND}{_US_STATE}{_AND})New\s+York\b(?!\s+(?i:city)\b)"  # HIR-891/1078
    rf"|(\b{_US_STATE}{_AND})New\s+York(?={_AND}{_US_STATE}\b)"
    rf"|\bNew\s+York(?={_AND}{_US_STATE}{_AND}{_US_STATE}\b)"
)

# Reposting boards that end a listing's title with the town of their search ("AI Research
# Engineer (Agentic Post-training) in Amsterdam", via Will Werk on Jooble, job 4260, HIR-820).
_TOWN_IN_TITLE = re.compile(
    r"^https?://(?:(?:[a-z]{2}\.)?jooble\.org|(?:www\.)?willwerk\.nl)/", re.I
)
_TITLE_IN_TOWN = re.compile(r"\s+in\s+([^\s,()|]+(?:\s[^\s,()|]+)?)\s*$")


def _without_search_town(title: str | None, text: str | None, url: str | None) -> str | None:
    """The title without the "in <tracked city>" such a board puts at its end, for a
    worldwide-remote posting whose text never names that city (HIR-820)."""
    m = _TITLE_IN_TOWN.search(title or "") if _TOWN_IN_TITLE.match(url or "") else None
    towns = _cities_in(m.group(1)) if m else []
    if not towns or not worldwide_remote(title, text) or not says_remote_job(title, text):
        return title
    if any(posting_names_city(c, None, text) for c in towns):
        return title
    return title[: m.start()]


# Jooble files a listing under the town of the search (HIR-686). A remote job there loses a
# town it never names only on the plainest wording, "This is a remote position." (Maximus, job
# 4199, filed under Boston, HIR-820).
_THIS_IS_REMOTE = re.compile(
    r"\bthis\s+is\s+an?\s+(?:(?:100\s?%|fully|full-time)\s+)?remote\s+(?:position|role|job)\b", re.I
)


def unnamed_remote_cities(
    cities: list[str], title: str | None, text: str | None, url: str | None
) -> list[str]:
    """The cities among `cities` that are not the job's place, for a remote posting that never
    names them in its title or text (HIR-806): the town in a Vaia talents link; every city of a
    posting on Jooble that says "This is a remote position", unless the listing's title in its
    link names it (HIR-820); and, for a
    worldwide-remote posting ("100% remote werken, wereldwijd"), every city. A worldwide job
    then counts as Remote (EU), the rule of HIR-575.

    Not a naming (HIR-820): New York in a list of US states, and, for a worldwide-remote
    posting, the "in Amsterdam" a reposting board puts at the end of the title."""
    if not cities or not says_remote_job(title, text):
        return []
    text = _STATE_NEW_YORK.sub(lambda m: m.group(1) or m.group(2) or "", text or "")
    urls: tuple = ()
    if worldwide_remote(title, text):
        pool = cities
        title = _without_search_town(title, text, url)
    elif _JOOBLE.match(url or "") and _THIS_IS_REMOTE.search(text):
        pool, urls = cities, (url,)
    else:
        pool = link_search_town_cities(url)
    return [c for c in cities if c in pool and not posting_names_city(c, title, text, urls)]


def _us_search(gone: list[str], title: str | None, text: str | None) -> bool:
    """Was a remote job found by a search in a US city (`gone`), with nothing in it that opens
    it to Europe (HIR-820: Aretiforce's "This fully remote role", job 4029, under New York)?
    Then it is no Remote (EU) job: "fully remote" alone is remote within the US there."""
    return (
        all(REGION_OF.get(c) == US for c in gone)
        and not worldwide_remote(title, text)
        and not text_names_eu_for_hire(text)
        and not _EU_WIDE.search(title or "")
    )


# HIR-498. Chandler, 14 Dec 2026: a remote job open only to people living in Germany is
# listed under every German city we cover, and under no other place (not Remote (EU)).
GERMAN_CITIES: tuple[str, ...] = ("Berlin", "Hamburg", "Frankfurt", "Munich")

# What says a remote job is open only to people living in Germany, in the posting's own text.
# The location is never read for it: adapters fill in "Remote (Germany)" from the board's
# country (arbeitnow, JSearch's German search), so it says where the board is, not the job.
# Every branch names Germany beside remote work or residence; "within Germany" alone ("our
# customers within Germany") is not one.
# HIR-892: between the remote word and a bare "in Germany" there may be no word that makes the
# phrase about the company ("a remote-first company founded in Germany", "remote-friendly
# startup based in Germany"). "Within Germany" and every other branch are never about the
# company and are not held to this. "Business" counts only as "business based in Germany"
# ("remote Business Analyst in Germany" is the job), and "registered" alone never counts
# ("fully remote, as long as you are registered in Germany" is the person).
_THE_COMPANY = (
    r"\b(?:compan(?:y|ies)|start[- ]?ups?|scale[- ]?ups?|employer|firm|consultancy|agency|gmbh"
    r"|organi[sz]ations?|teams?"
    r"|business\s+(?:based|registered|located)|headquarter\w*|hq|founded|incorporated"
    r"|(?:first|friendly)(?:,\s*|\s+and\s+|\s+)(?:based|located|registered))\b"
)
_REMOTE_START = r"\b(?:remote|remotely|mobile\s+work\w*|work(?:ing)?\s+from\s+home)\b"
# HIR-1116: plain "people in/from Germany" ("We help people in Germany", "5 million people
# in Germany") is usually about customers or users; count it only when an immediate hiring
# phrase or "only" introduces it ("only hire people from Germany", "open to people from
# Germany", "hiring 2 people in Germany").
_HIRING_PREFIX = (
    r"(?:"
    r"\b(?:hires?|hiring(?:\s+for)?|employs?|employing|recruits?|recruiting"
    r"|accepts?|accepting|considers?|considering|seeking)"
    r"|\b(?:open|available|restricted|limited)\s+(?:only\s+|exclusively\s+)?(?:to|for)"
    r"|\b(?:looking|searching)\s+(?:only\s+|exclusively\s+)?for"
    r"|\binterested\s+(?:only\s+|exclusively\s+)?in"
    r"|\b(?:only|exclusively)\s+for"
    r")\s+(?:only\s+|exclusively\s+)?"
    r"(?:(?:\d{1,2}(?:\s*[-–—]\s*\d{1,2})?|a|an|any|all|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"more|new|additional|talented|great|motivated|experienced|skilled|remote|full[- ]time)\s+){0,2}"
)
_HIRING_BEFORE_PERSON = re.compile(_HIRING_PREFIX + r"$", re.I)
_NEGATED_BEFORE = re.compile(
    r"(?:\b(?:not|never)|n['’]t)\s+(?:only\s+|exclusively\s+)?$",
    re.I,
)
# HIR-1116: a country-specific pay disclosure ("For candidates based in Germany, the salary
# range is 70–90k.") is not a residence restriction when no hiring phrase introduces it.
_PAY_SENTENCE = re.compile(
    r"\b(?:salar(?:y|ies)|compensation|remuneration|pay\s+(?:range|band|scale|rate|is|starts?)|"
    r"ote|gehalt\w*|vergütung\w*|eur|usd|chf|gbp)\b|[€£$]\s?\d|\d\s?[€£$]"
    r"|\b\d{2,3}\s?[-–—]\s?\d{2,3}k\b|\b\d{2,3}k\b",
    re.I,
)
_GERMANY_ONLY = re.compile(
    # "remote within Germany" (DeepRec, 2628), "100% mobile work within Germany" (Sport
    # Alliance, 2202), "working fully remotely from anywhere in Germany" (Findr, 4162)
    _REMOTE_START + r"[^.\n]{0,40}?\bwithin\s+germany\b"
    r"|" + _REMOTE_START + r"(?:(?!" + _THE_COMPANY + r")[^.\n]){0,40}?\bin\s+germany\b"
    # "the company can only hire in Germany", "our company only employs staff in Germany" (HIR-1180)
    r"|(?<!\bnot\s)(?<!n't\s)(?<!n’t\s)(?<!\bnever\s)\bonly\s+"
    r"(?:hires?|hiring|employs?|employing)\b[^.\n]{0,30}?\b(?:in|from)\s+germany\b"
    r"|(?<!\bnot\s)(?<!n't\s)(?<!n’t\s)(?<!\bnever\s)\b"
    r"(?:hires?|hiring|employs?|employing)\b[^.\n]{0,30}?\b(?:in|from)\s+germany\s+only\b"
    r"|\banywhere\s+in\s+germany\b"
    # "as long as you have a residency in Germany" (Synera, 1064 / 1910)
    r"|\bresiden(?:cy|ce|t)\s+in\s+germany\b"
    r"|\b(?:must|need\s+to|needs\s+to|required\s+to|should)\s+(?:be\s+)?"
    r"(?:located|based|resid\w*|living|live)\s+in\s+germany\b"
    # "we would be interested in applicants from Germany" (Grafana Labs, 3036)
    r"|(?P<person>\b(?:applicants?|candidates?|anyone)\s+(?:who\s+(?:are|is)\s+)?"
    r"(?:from|in|based\s+in|located\s+in|living\s+in|residing\s+in)\s+germany\b"
    r"|\bpeople\s+(?:who\s+(?:are|is)\s+)?(?:based|located|living|residing)\s+in\s+germany\b)"
    # Plain "people in/from Germany" only with an immediate hiring phrase or "only" (HIR-1116)
    r"|(?P<hiring_people>"
    + _HIRING_PREFIX
    + r"people\s+(?:who\s+(?:are|is)\s+)?(?:from|in)\s+germany\b"
    r"|\bonly\s+people\s+(?:who\s+(?:are|is)\s+)?(?:from|in)\s+germany\b"
    r"|\bpeople\s+(?:who\s+(?:are|is)\s+)?(?:from|in)\s+germany\s+only\b)"
    # "Remote (Germany-based)" (Alignerr, 1101)
    r"|\bremote\W{0,4}germany[- ]based\b"
    # "100 % remote innerhalb von Deutschland" (Projekt 3T, 2806), "remote deutschlandweit"
    r"|\b(?:remote|mobil\w*|home\s?office)\b[^.\n]{0,40}?"
    r"\b(?:innerhalb\s+(?:von\s+)?deutschlands?|(?:überall\s+)?in\s+ganz\s+deutschland"
    r"|deutschlandweit|bundesweit)\b"
    r"|\b(?:deutschlandweit|bundesweit)\b[^.\n]{0,20}?\bremote\b"
    # "Innerhalb Deutschlands kannst du überall wohnen" (Trust In SODA, 2241), "flexible
    # Arbeitsorte (innerhalb Deutschlands)" (anacision, 951)
    r"|\binnerhalb\s+(?:von\s+)?deutschlands?\b[^.\n]{0,40}?\b(?:wohnen|wohnsitz|leben|arbeiten)\b"
    r"|\barbeitsort\w*\W{0,4}innerhalb\s+(?:von\s+)?deutschlands?\b"
    # "dein Wohnsitz muss in Deutschland liegen" (MAIA, 367)
    r"|\bwohnsitz\b[^.\n]{0,30}?\bin\s+deutschland\b"
    r"|\büberall\s+in\s+deutschland\b",
    re.I,
)

# A sentence that names another country or a wider region beside Germany ("Germany or the
# UK", "remote within Germany or anywhere in the EU", "remote (DACH)") is not Germany-only,
# nor one about travel ("Reisebereitschaft innerhalb Deutschlands").
_EU_COUNTRIES = (
    "austria österreich netherlands niederlande nederland belgium belgien france frankreich "
    "spain spanien portugal italy italien poland polen ireland irland denmark dänemark sweden "
    "schweden finland finnland czechia tschechien luxembourg luxemburg greece griechenland "
    "romania rumänien bulgaria bulgarien croatia kroatien hungary ungarn slovakia slowakei "
    "slovenia slowenien estonia estland latvia lettland lithuania litauen cyprus zypern malta "
    "schweiz"
).split()
_OTHER_REGION = re.compile(
    r"\b(?:europe|european|europa|eu|eea|emea|dach|eu-ausland|ausland|abroad|worldwide|weltweit|"
    + "|".join(_EU_COUNTRIES)
    + r")s?\b|"
    + _TITLE_NON_EU_COUNTRY.pattern,
    re.I,
)
_TRAVEL_WORD = re.compile(r"\b(?:travel\w*|reise\w*|dienstreise\w*)\b", re.I)

# HIR-1123: a time-limited stay abroad (workation) in the same sentence as a Germany-only
# remote rule ("with up to 30 days a year from abroad", "bis zu 20 Arbeitstage im Ausland",
# "Workation im EU-Ausland (bis zu 30 Tage)") is a perk of a Germany-based job, not an
# open-ended remote-abroad offer ("or from abroad"). Requires a limit in days, weeks or months
# beside "abroad" / "(EU-)Ausland" with no clause break, "or"/"oder", recurring weekly/monthly
# cadence, or vacation wording between them.
_STAY_DURATION = (
    r"(?<!\bafter\s)(?<!\bnach\s)(?<!\bfirst\s)(?<!\bersten\s)"
    r"\b(?:\d+(?:\s*[-–—]\s*\d+)?|a\s+few|several|einige|ein\s+paar"
    r"|one|two|three|four|five|six|einen?|zwei|drei|vier|fünf|sechs)\s+"
    r"(?:(?:work(?:ing)?|business)\s+days?|workdays?|days?|weeks?|months?"
    r"|(?:arbeits|werk|kalender)?tage?n?|wochen?|monate?n?)\b"
    r"(?!\s*(?:/|a|per|each|every|pro|im|je)\s*(?:week|woche|month|monat)\w*\b)"
)
_ABROAD_WORD = r"\b(?:abroad|(?:eu[- ]?)?ausland)\b"
_NOT_VACATION_OR_BREAK = r"(?!\b(?:or|oder|vacation|holiday\w*|urlaub\w*|pto|leave)\b)[^,.;\n]"
_ABROAD_PERK = re.compile(
    _STAY_DURATION
    + r"(?:"
    + _NOT_VACATION_OR_BREAK
    + r"){0,35}?"
    + _ABROAD_WORD
    + r"|"
    + _ABROAD_WORD
    + r"(?:\s*\(?\s*(?:for|of|für|von)?\s*(?:up\s+to|at\s+most|a\s+maximum\s+of|max\.?|bis\s+zu|maximal)?\s*)"
    + _STAY_DURATION
    + r"(?![^,.;)\n]{0,30}\b(?:vacation|holiday\w*|urlaub\w*|pto|leave|paid\s+time\s+off)\b)",
    re.I,
)

# A Germany-only phrase that is itself about remote work, strong enough to make a job filed
# under a German city a remote one ("Hamburg or remote within Germany", "100 % remote
# innerhalb von Deutschland"). "Mobiles Arbeiten innerhalb Deutschlands möglich" in an office
# job is a benefit of that office job, not this.
_GERMANY_REMOTE_STRONG = re.compile(
    r"\bremote(?:ly)?\b[^.\n]{0,30}?\b(?:with)?in\s+germany\b"
    r"|\bremote\b[^.\n]{0,20}?\b(?:innerhalb|deutschlandweit|bundesweit)\b"
    r"|\b(?:deutschlandweit|bundesweit)\b[^.\n]{0,20}?\bremote\b"
    r"|\b(?:100\s?%|fully|voll\w*|komplett\w*)\s+mobil\w*",
    re.I,
)

# HIR-1078: Germany-wide remote / anywhere-in-Germany work wording that stands on its own
# even without an English "remote" word ("100% mobiles Arbeiten innerhalb Deutschlands",
# "Du kannst überall in Deutschland arbeiten", "anywhere in Germany"). Bare residency or
# applicant clauses ("Wohnsitz in Deutschland", "applicants from Germany", "only hire in
# Germany") and office-job perks ("mobiles Arbeiten innerhalb Deutschlands möglich") do not.
_GERMANY_ANYWHERE_WORK = re.compile(
    _GERMANY_REMOTE_STRONG.pattern
    + r"|\büberall\s+in\s+(?:ganz\s+)?deutschland\b"
    + r"|\banywhere\s+in\s+germany\b",
    re.I,
)

# Part-remote wording beside the Germany phrase: a share under 100 % or a hybrid job ("Berlin,
# Munich, or Frankfurt (Hybrid / Up to 80% Remote within Germany)", Xcede, 2136) keeps the job in
# its own cities. "Dresden (hybrid) oder remote deutschlandweit" (accompio, 714) offers full
# remote as the other choice, so a hybrid followed by "or remote" is not one.
_PART_REMOTE = re.compile(
    r"(?<![\d.,])\d{1,2}\s?%\s*(?:remote|mobil\w*|home\s?office)"
    r"|\bhybrid\w*\b(?!\W{0,3}(?:or|oder)\s+(?:(?:100\s?%|fully|full|voll\w*)\s+)?remote\b)",
    re.I,
)

_GERMANY_WORDS = frozenset({"germany", "deutschland", "deutschlandweit", "bundesweit"})
# HIR-1122: words that may sit beside another country or region inside a title's country-list
# piece ("Remote, Spain", "Austria or Switzerland", "the Netherlands"). Kept narrow so
# non-country clauses ("UK market", "European team", "EU work permit required", "US timezone")
# never read as the next country in a list.
_COUNTRY_PIECE_FILLER = frozenset(
    {"remote", "remotely", "fully", "full", "100", "or", "and", "oder", "und", "the", "in"}
)


def _germany_only_match(sentence: str) -> re.Match[str] | None:
    """First `_GERMANY_ONLY` match in `sentence` that is a real Germany-only rule:
    skips negated hiring phrases, Germany pay-range disclosures with no hiring phrase or
    trailing "only" (HIR-1116), travel words before or inside the match (HIR-1123), and
    matches beside another place (other than a time-limited stay abroad) or part-remote."""
    for m in _GERMANY_ONLY.finditer(sentence):
        before = sentence[: m.start()]
        if m.group("hiring_people") and _NEGATED_BEFORE.search(before):
            continue
        after = sentence[m.end() :]
        if m.group("person"):
            if (
                _PAY_SENTENCE.search(sentence)
                and not _HIRING_BEFORE_PERSON.search(before)
                and not re.match(r"\s+only\b", after, re.I)
            ):
                continue
        before_near = sentence[max(0, m.start() - 30) : m.end()]
        near = sentence[max(0, m.start() - 30) :]
        if (
            _TRAVEL_WORD.search(before_near)
            or _OTHER_REGION.search(before_near)
            or _OTHER_REGION.search(_ABROAD_PERK.sub(" ", after))
            or _PART_REMOTE.search(near)
        ):
            continue
        return m
    return None


def _germany_sentences(text: str | None) -> list[str]:
    """The sentences of the text that say the job is open only to people living in Germany:
    a Germany-only phrase with no travel wording before/inside it, no other country or wider
    region (other than a time-limited stay abroad, HIR-1123), and no part-remote wording
    (`_PART_REMOTE`) from just before it to the end of its sentence. Earlier in the sentence is the company, not the hire ("A
    leading European consultancy is hiring …, working fully remotely from anywhere in
    Germany", Findr, 4162)."""
    return [s for s in re.split(r"(?<=[.!?])\s+|\n|[|•]", text or "") if _germany_only_match(s)]


def _is_other_country_piece(piece: str) -> bool:
    """Is this title piece only another country or wider region (with optional remote or
    connector words), like "Spain", "Remote, Poland", or "the Netherlands" (HIR-1122)? A
    piece with other words ("UK market", "European team", "EU work permit required") is not."""
    if not _OTHER_REGION.search(piece):
        return False
    rest = _OTHER_REGION.sub(" ", piece)
    words = set(re.findall(r"[a-zäöüß0-9]+", rest.lower())) - _COUNTRY_PIECE_FILLER - _GERMANY_WORDS
    return not words


def _germany_title(title: str | None, need_remote: bool) -> bool:
    """Does a part of the title tie the job to Germany alone ("Remote (Germany)", "Remote
    Deutschland", "deutschlandweit")? With `need_remote`, the part must also say remote.
    A title that also carries a country-list piece naming another country or wider region
    ("Remote - Germany / Spain", "Germany | Poland", "(Germany) (Spain)", HIR-1122) is
    not Germany-only; a clause with other words ("UK market", "European team", "EU work
    permit required") is not such a piece."""
    pieces = re.split(r"[()\[\]|–—·]|\s-\s|\s/\s", title or "")
    if any(_is_other_country_piece(p) for p in pieces):
        return False
    for piece in pieces:
        words = set(re.findall(r"[a-zäöüß0-9]+", piece.lower())) - _FILLER
        if words and words <= _GERMANY_WORDS and (not need_remote or _REMOTE.search(piece)):
            return True
    return False


def germany_only_remote(title: str | None, text: str | None, strong: bool = False) -> bool:
    """Does the posting say the job is open only to people living in Germany (HIR-498)? Its
    title ("Remote (Germany)") or a sentence of its text (`_GERMANY_ONLY`) that names no
    other country or wider region. A title naming another place ("Remote (EU)") rules it out.

    `strong` is for a job filed under a German city: then the job must also be a remote one,
    not an office job with home-office days. Its text or title says remote with no hybrid or
    office-time wording (`says_remote_job`), or the Germany phrase is itself remote work
    ("Hamburg or remote within Germany"); set office time always rules it out."""
    if title and _OTHER_REGION.search(title) and not _germany_title(title, False):
        return False
    sentences = _germany_sentences(text)
    if not strong:
        return bool(sentences) or _germany_title(title, False)
    if required_office_time(text):
        return False
    if says_remote_job(title, text) and (sentences or _germany_title(title, False)):
        return True
    return any(_GERMANY_REMOTE_STRONG.search(s) for s in sentences) or _germany_title(title, True)


def _without_cities(location_raw: str, gone: list[str]) -> str | None:
    """The location with every part that names only cities in `gone` left out; None if
    nothing is left. A part that also names a city not in `gone` ("Berlin, Munich", "Berlin /
    Munich") keeps that city and loses the names of the cities in `gone` (HIR-838: left
    whole, it made `places_of` read the same location again without end)."""
    parts = [s.strip() for s in re.split(r"[;|]", location_raw) if s.strip()]
    keep = []
    for part in parts:
        named = set(_cities_in(part))
        if named and named <= set(gone):
            continue
        if named & set(gone):
            for city in gone:
                part = _PATTERNS[city].sub("", part)
            part = re.sub(r"\s*([,/])(?:\s*[,/])+\s*", r"\1 ", part).strip(" ,/-")
        if part:
            keep.append(part)
    return "; ".join(keep) or None


def places_of(
    location_raw: str | None,
    title: str | None = None,
    text: str | None = None,
    url: str | None = None,
    *,
    _site_checked: bool = False,
) -> list[str]:
    """Every place the posting names, in CITIES order: each tracked city its location
    mentions, or [REMOTE_EU] when it names none and is EU-remote, or []. The first is
    `place_of`; a city match still wins over remote, so "Berlin or remote" is ["Berlin"]
    (HIR-289: a Berlin + Munich posting counts under both). An EU-remote posting that
    names its own office in a tracked city counts under that city instead (HIR-534).

    A remote posting whose location names no city never falls back to Remote (EU) when it
    names its own tracked city elsewhere (`named_cities`: its "Location:" line, its title,
    an office sentence, JobLeads' town in its link), and counts under that city instead,
    whether or not it is open to the EU; nor when its link is on a US-only site (HIR-647).

    A posting whose location names a city also counts under every other tracked city its
    text lists as a place to work (`work_cities`, HIR-652): a source's location field holds
    one city ("Berlin") where the text says "am Standort Berlin oder Frankfurt am Main".

    A city in the location that the posting never names, where the posting says it is
    remote or elsewhere, is the aggregator's search town, not the job's place (HIR-650,
    `own_location`): the posting's own location is read instead. On JobLeads' European
    sites and Jooble the town may be the search's, so a city the posting never names is
    dropped there when the posting places itself in the whole country or elsewhere (HIR-686).
    On those boards and beBee it is also dropped when the employer's site and address are in
    another German town; the rest of the location is read, with the cities the posting gives
    as its workplace (`site_elsewhere`, HIR-1227).

    A posting under a city whose text says it is fully remote and open to people living in
    Europe (`remote_open_to_europe`, HIR-779) counts as Remote (EU) too, after its cities.

    A remote posting loses a city its title and text never name when the city is the town in
    its Vaia talents link, when the posting is on Jooble (HIR-820), or when it is remote
    worldwide (`unnamed_remote_cities`, HIR-806); the rest of its location is read instead. A
    US city taken off this way never leaves Remote (EU) behind unless the posting names
    Europe (`_us_search`, HIR-820).

    A remote job open only to people living in Germany (`germany_only_remote`, HIR-498) is
    every German city we cover (`GERMAN_CITIES`) and nothing else: never Remote (EU), and
    never a city outside Germany. Filed under a German city, it must be plainly remote."""
    if text_location_non_eu(text):
        return []
    title = _without_search_town(title, text, url)
    cities = _cities_in(location_raw)
    # HIR-806: a remote posting's Vaia search town, or any city of a worldwide-remote posting,
    # that its title and text never name is not the job's place.
    gone = unnamed_remote_cities(cities, title, text, url)
    if gone:
        rest = _without_cities(location_raw, gone)
        if set(_cities_in(rest)) & set(gone):
            # HIR-838: a city that could not be taken out of the location; reading it again
            # would never end. Its other cities are the job's places.
            return [c for c in cities if c not in gone]
        places = places_of(rest, title, text, url, _site_checked=_site_checked)
        if _us_search(gone, title, text) and not names_eu_region(rest):
            places = [p for p in places if p != REMOTE_EU]
        return places
    own = own_location(cities, title, text, url)
    if own is not None:
        return places_of(own or None, title, text, url, _site_checked=_site_checked)
    if not _site_checked and site_elsewhere(cities, title, text, url):
        # HIR-1227: only the search's town goes. The cities the posting itself gives as its
        # workplace ("Einsatzort: Windhagen oder München") take its place and the steps below
        # run on them. Where the employer sits does not contradict a remote job either, so
        # "Remote (Germany)" beside the town, the posting's "Location: Remote", or a remote
        # job's own wording (`says_remote_job`) still places it (beBee's link carries the
        # search's town, so `own_location` is asked without).
        rest = _without_cities(location_raw, cities)
        if _cities_in(rest):
            rest = None  # a name that could not be taken out: never read it again
        stated = own_location(cities, title, text)
        if stated:
            rest = "; ".join(filter(None, [rest, stated]))
        if not _REMOTE.search(rest or ""):
            stripped = location_raw or ""
            for city in cities:
                stripped = _PATTERNS[city].sub("", stripped)
            if (
                _segment_remote(stripped) is not None
                or remote_open_to_europe(text)
                or says_remote_job(title, text)
            ):
                rest = "; ".join(filter(None, [rest, "Remote"]))  # "Berlin (Remote)"
        elif remote_open_to_europe(text):
            rest = "; ".join(filter(None, [rest, "Remote"]))
        places = work_cities(text) + pay_line_cities(text)
        if not _REMOTE.search(rest or ""):  # for a remote job the steps below read these themselves
            places += _cities_in(title) + named_cities(title, text, url) + own_office_cities(text)
        kept = [c for c in CITIES if c in places and c not in cities]
        return places_of(
            "; ".join(filter(None, [*kept, rest])) or None,
            title,
            text,
            url,
            _site_checked=True,
        )
    if cities:
        # HIR-498: a remote job filed under a German city that is open only to people living
        # in Germany is listed under every German city, and nowhere else.
        if set(cities) <= set(GERMAN_CITIES) and germany_only_remote(title, text, strong=True):
            return list(GERMAN_CITIES)
        extra = (
            work_cities(text)
            + pay_line_cities(text)
            + title_work_cities(title)
            + stepstone_link_cities(url)
        )
        found = [c for c in CITIES if c in cities or c in extra] if extra else cities
        # HIR-779: "fully remote … candidates based in the UK or Europe" beside a city.
        return found + [REMOTE_EU] if remote_open_to_europe(text) else found
    remote = bool(_REMOTE.search(location_raw or "")) or (
        _remote_kind(location_raw, title, text) is not None
    )
    named = named_cities(title, text, url) if remote else []
    if not is_remote_eu(location_raw, title, text) or link_us(url):
        return named
    # HIR-939: "remote" is then the board's word alone, beside a link to a job in Stuttgart,
    # unless the text itself says the job can be done remotely anywhere in Germany (HIR-1078).
    if (
        link_town_elsewhere(url)
        and not _REMOTE.search(f"{title or ''}\n{text or ''}")
        and not (
            germany_only_remote(title, text)
            and not required_office_time(text)
            and any(_GERMANY_ANYWHERE_WORK.search(s) for s in _germany_sentences(text))
        )
    ):
        return named
    if germany_only_remote(title, text):
        return list(GERMAN_CITIES)  # HIR-498: not Remote (EU), and no city outside Germany
    office = office_city(text)
    return [office] if office else (named or [REMOTE_EU])


def active_places(
    location_raw: str | None,
    title: str | None = None,
    text: str | None = None,
    url: str | None = None,
) -> list[str]:
    """places_of, keeping only ACTIVE_CITIES."""
    return [p for p in places_of(location_raw, title, text, url) if p in ACTIVE_CITIES]


def active_place(
    location_raw: str | None,
    title: str | None = None,
    text: str | None = None,
    url: str | None = None,
) -> str | None:
    """The place if it is tracked AND active, else None. This is the filter ingest uses."""
    place = place_of(location_raw, title, text, url)
    return place if place in ACTIVE_CITIES else None


def active_city(location_raw: str | None) -> str | None:
    """active_place on the location string alone."""
    return active_place(location_raw)
