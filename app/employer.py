"""Which company a posting is for: the employer, not the site or recruiter that reposted it (HIR-539).

The company a source hands us is often not the employer. A job board or a recruiter that
reposts a role puts its own name there ("SportsTechJobs" for a Flo Health role, "Loomans &
Matz" for a KPMG one, "wehrtyou" for Hudson River Trading postings that link to
hudsonrivertrading.com); a feed puts a URL slug ("Vinteden" for Vinted, "gitlab"); a
careers export leaves a number in front ("020 Cisco Systems, Inc.") or a space behind
("Deliveroo "). Candidates then cannot see who is hiring, and dedup, which matches on
company first, cannot see that two copies are the same job.

Does: `employer_of(company, text, url)` gives the name to store.
  1. Tidy the name (`clean_name`): spaces trimmed and collapsed, a leading number of two or
     more digits dropped, a trailing "Careers" / "Jobs" / "Karriere" dropped, and the few
     employers known under two names written one way (DISPLAY_ALIASES).
  2. If the name is a known reposting site or recruiter (REPOSTERS), read the employer off
     the posting: first the link's site name when the text spells it out
     ("hudsonrivertrading.com" and "Hudson River Trading"), then the phrases a posting uses
     to name its employer ("Capgemini is seeking", "on behalf of KPMG", "Join Melotech",
     "About Market Muse"). The name that most of those phrases agree on wins.
  3. Otherwise, if the name looks like a slug (one word, all lower case or only its first
     letter capital), take its spelling from the posting text ("Tomtom" → "TomTom",
     "Vinteden" → "Vinted").

  A name that only says the employer is not named ("Confidential", CONFIDENTIAL) is read
  off the posting the same way; when the posting names none either, it is stored as
  "Unnamed client" (HIR-601).

  A reposter whose posting names no employer is stored as "via <reposter>" (HIR-590): it
  is not the one hiring, and the mark says where the posting came from. A name already
  marked that way is read again as the reposter, so a later run can still find the employer.

Does NOT: call a model, fetch anything, or touch the database. Nor does it decide whether a
posting is stored: the agency screen in app/ingest.py does that, on the name as the
source gave it.

Add a name to REPOSTERS only from a stored job actually seen with it: a real employer put
there would have its name replaced by whatever its posting happens to mention.
"""

import json
import re
import urllib.parse
from collections import Counter
from functools import lru_cache
from pathlib import Path

from app import dedup, geo

# Job boards, reposting sites and recruiters seen stored as the employer, as
# dedup.company_key gives them (case, spaces, punctuation and legal forms gone). From
# HIR-539 and the data-quality audit of 2026-12-02. company_key drops a leading "the", so
# "The Briefed" is "briefed".
REPOSTERS = frozenset(
    (
        "loomansmatz",
        "primetime",
        "latentroles",
        "sportstechjobs",
        "talantir",
        "briefed",
        "developerrolefinder",
        "abundantcode",
        "energyjobline",
        "energyjoblinezr",
        "wehrtyou",
        "tradermath",
        "gohiring",
        "savvy",
        "linkedin",
    )
) | frozenset(
    dedup.company_key(n)
    for n in (
        # The data-quality audit of 2026-12-03 (HIR-590), as the names were stored.
        "Jobot",
        "Turing",
        "Tenth Revolution Group",
        "Hawksworth",
        "Digital Waffle",
        "Care IT Services",
        # The data-quality audit of 2026-12-04 (HIR-623): job boards the employer cleanup's dry
        # run read as the employer ("Wehrtyou" → "Arbeitnow"), or that a "Careers" tail hid.
        "Arbeitnow",
        "All European Careers",
        "All European",
        # The data-quality audit of 2026-12-04 (HIR-600, folded into HIR-601): job boards and
        # reposting sites stored as the employer, each seen on stored jobs.
        "eFinancialCareers",
        "FDE Times",
        "Talent.com",
        "Jobster",
        "ContentBuffer",
        "Sptix AI LLP",
        "Venturefizz Product Management Community",
        # The data-quality audit of 2026-12-03 (HIR-600): the rest of its list, each checked
        # against its stored job (Jobgether 2093/1999/2139, Xcede 2136, Free resume 933,
        # LinkedIn Job Wrapping 1932/1844, JoinStartup 2185, Jobtome 1556, Call For Referral
        # 1678, MaziCTools 2104). Braintrust is left out: its job (2807) is no longer stored,
        # and Braintrust is also a real AI company that posts its own roles.
        "Jobgether",
        "Xcede",
        "Free resume",
        "LinkedIn Job Wrapping",
        "JoinStartup",
        "Jobtome",
        "Call For Referral",
        "MaziCTools",
        # The data-quality audit of 2026-12-07 (HIR-687): Dutch and UK job boards stored as
        # the employer, each checked against its stored job (Vacaturebank 3475/1766, Jooble
        # 3472, Datacareers 3468).
        "Vacaturebank",
        "Jooble",
        "Datacareers",
    )
)

# Names a recruiter puts where the employer goes when the client is not named (HIR-601):
# "Confidential" (3076, 2143, 1613), "confidential" (1549). As dedup.company_key gives them.
CONFIDENTIAL = frozenset(
    dedup.company_key(n)
    for n in (
        "Confidential",
        "Confidential Company",
        "Confidential Client",
        "Confidential Employer",
        "Vertraulich",
        "Undisclosed",
        "Undisclosed Client",
        "Undisclosed Company",
        "Anonymous",
        "Anonymous Company",
        "Unnamed client",
    )
)

# What such a job is stored as when its posting names no employer either (HIR-601): it is
# shown as a client nobody named, not as a company called "Confidential".
UNNAMED = "Unnamed client"

# What a reposter whose posting names no employer is stored as (HIR-590): the posting stays
# findable, and the reposter is not shown as the one hiring.
VIA = "via "

# Employers known under several names, written the one way they are shown. Keyed by
# dedup.company_key, so its own aliases ("Ernst & Young" and "EY"; "AWS EMEA SARL" and
# "Amazon Web Services") land here already joined.
DISPLAY_ALIASES = {
    "ey": "EY",
    "amazonwebservices": "Amazon Web Services",
    # The data-quality audit of 2026-12-03 (HIR-590): board slugs and second names.
    "archer56": "Archer",
    "archer": "Archer",
    "axon": "Axon",
    "openai": "OpenAI",
    "doordash": "DoorDash",
    "doordashhighvolume": "DoorDash",
    "flagshippioneering": "Flagship Pioneering",
    "flagshippioneeringinc": "Flagship Pioneering",
    # HIR-623: the cleanup's dry run split one feed slug two ways ("Scale", "Scale AI"), and
    # read Hudson River Trading's own short name off a repost.
    "scaleai": "Scale AI",
    "hrt": "Hudson River Trading",
}

_SPACES = re.compile(r"\s+")
_LEADING_NUMBER = re.compile(r"^\d{2,}\s+(?=[^\d\s])")
_CAREERS_SUFFIX = re.compile(r"(?<=\S)(?:\s+(?:careers|jobs|karriere))+$", re.IGNORECASE)

# A company name in running text: up to five capitalised words, "&", "and" or "of" between
# them. Group "name" in every cue pattern below.
_WORD = r"[A-Z][\w&.'’-]*"
_NAME = rf"(?P<name>{_WORD}(?:[ \t]+(?:&|and|of|{_WORD})){{0,4}})"
_CUES = tuple(
    re.compile(p)
    for p in (
        rf"(?i:\bon behalf of|\bour client,?|\bclient:|\bemployer:|\bhiring company:|\bcompany:)\s+{_NAME}",
        # A label glued to the field before it by the scrape ("Full-timeCompany: Market Muse",
        # HIR-623): the same cue, after a lower-case letter instead of a word boundary.
        rf"(?<=[a-z])(?:Company|Employer):\s+{_NAME}",
        rf"{_NAME}\s+(?i:is|are)\s+(?i:seeking|hiring|looking for|searching for|recruiting)\b",
        # Not "X is a plus / bonus / must": that names a requirement, not the employer
        # ("German is a bonus", HIR-600).
        rf"{_NAME}\s+(?i:is)\s+(?i:a|an|the)\s+(?!(?i:(?:big|huge|strong|definite|great)\s+)?(?:plus|bonus|must|advantage|requirement|prerequisite|benefit|nice)\b)",
        rf"(?i:\bjoin|\babout)\s+{_NAME}",
        rf"(?i:\bat)\s+{_NAME},\s+(?i:we|you)\b",
        rf"(?i:\bfuture of)\s+{_NAME}['’]s\b",
        rf"{_NAME},\s+(?i:established|founded)\s+in\b",
        # Dutch postings on Dutch boards (HIR-687): "Omoda Brands zoekt een AI Engineer",
        # "Zypp is een innovatief softwarebedrijf", "Bij Zypp werken we", and the heading
        # "Over Zypp" (About Zypp) on a line of its own.
        rf"{_NAME}\s+(?i:zoekt|is op zoek naar)\b",
        # Not "Engels is een pré / pluspunt / must": a requirement, as in English above.
        rf"{_NAME}\s+(?i:is)\s+(?i:een)\s+(?!(?i:(?:grote|sterke)\s+)?(?:pr[eé]|plus|pluspunt|must|vereiste|voordeel|vereist)(?:\W|$))",
        rf"(?i:\bbij)\s+{_NAME}\s+(?i:werken we|werk je)\b",
        rf"(?:^|\n)(?i:over)[ \t]+{_NAME}[ \t]*(?=\n|$)",
    )
)
# Words that start a cue match without being a company.
_NOT_NAMES = frozenset(
    (
        "we",
        "our",
        "the",
        "this",
        "you",
        "your",
        "us",
        "it",
        "they",
        "he",
        "she",
        "a",
        "an",
        "join",
        "about",
        "company",
        "the company",
        "team",
        "the team",
        "role",
        "the role",
        "position",
        "job",
        "client",
        "our client",
        "candidate",
        "who",
        "what",
        "why",
        "how",
        "here",
        "there",
        "contact",
        "home",
        "jobs",
        "careers",
        "impressum",
        "imprint",  # page navigation (HIR-623)
    )
)
_CONNECTORS = ("&", "and", "of")
# Sentence openers a capitalised-word match can pick up in front of the name
# ("Today Capgemini is seeking"); dropped from the front.
_OPENERS = frozenset(
    (
        "today",
        "currently",
        "now",
        "here",
        "why",
        "at",
        "join",
        "about",
        "so",
        "this",
        "our",
        "your",
        "we",
        "and",
        "also",
        "role",
        "position",
    )
)
_TOKEN = re.compile(r"[\w&]+")
# A page's navigation glued onto the name by the scrape ("AboutContact", "CompanyMarket
# Muse"): only a run of navigation words is dropped ("AboutContact" is no name at all);
# anything else is kept whole (HIR-623), so CompanyCam, ContactOut, EmployerOne and
# "AboutYou GmbH" keep their names. "CompanyMarket Muse" stays as read and loses the vote
# to "Market Muse", which the glued "Company:" label gives the same posting.
_GLUED_LABEL = re.compile(r"^(?:About|Contact|Company|Employer|Unternehmen)(?=[A-Z])")
# The same navigation glued onto the end of a name ("Market MuseAbout the Company").
_GLUED_TAIL = re.compile(r"(?<=[a-z])(?:About|Contact|Company|Employer|Unternehmen)$")
_NAV_WORDS = frozenset(("about", "contact", "company", "employer", "unternehmen"))

# Names a cue can catch that are never the employer (HIR-623): a place ("New York is
# hiring" on a board's NYC roundup) and a skill ("LLMs is a plus", "Join Kubernetes…").
# Skills that are also companies stay possible employers; these are the ones seen as both.
_PLACE_WORDS = frozenset(
    (
        "germany deutschland europe emea dach uk unitedkingdom england usa us unitedstates america "
        "northamerica netherlands france spain italy switzerland austria ireland poland remote"
        # Languages (HIR-600): "German is a bonus" made job 933 "German".
        " german deutsch english englisch french französisch spanish italian dutch polish"
        # The same in Dutch (HIR-687): "Engels is een pré".
        " engels nederlands duits frans"
    ).split()
)
# Written as their names and keyed through company_key, so "Weights & Biases" matches
# however a posting spells it. "Gemini" and "Remote" stay blocked on purpose: in postings
# they are far more often a model and a work mode ("Gemini is a plus", "Remote is
# possible") than the employer of a repost. So does "Tableau" (HIR-600): it made a
# reposted analytics-engineer job (1063) "Tableau", and Tableau hires as Salesforce.
_VENDOR_SKILLS = frozenset(
    dedup.company_key(n)
    for n in (
        "Anthropic",
        "OpenAI",
        "Databricks",
        "Snowflake",
        "MongoDB",
        "Temporal",
        "Grafana",
        "Weaviate",
        "LangChain",
        "n8n",
        "Zapier",
        "Docker",
        "Dagster",
        "Prefect",
        "Cursor",
        "LiveKit",
        "Langfuse",
        "Weights & Biases",
        "Hugging Face",
        "CrewAI",
        "LlamaIndex",
        "Redis",
        "Elastic",
        "GitLab",
        "GitHub",
        "Pinecone",
        "Qdrant",
        "Chroma",
        "Agno",
        "Make",
    )
)
_TAXONOMY = Path(__file__).resolve().parent.parent / "taxonomy" / "skills.json"


@lru_cache(maxsize=1)
def _not_employers() -> frozenset[str]:
    """company_key of every tracked city and its other names, the place words above, and
    every skill's id, name and aliases except the vendors that are also employers."""
    keys = {dedup.company_key(n) for city, names in geo.CITIES.items() for n in (city, *names)}
    keys |= _PLACE_WORDS
    for skill in json.loads(_TAXONOMY.read_text(encoding="utf-8"))["skills"]:
        for n in (skill["id"], skill["display"], *skill.get("aliases", [])):
            keys.add(dedup.company_key(n))
            keys.add(dedup.company_key(n) + "s")  # "LLMs"
    return frozenset(keys - _VENDOR_SKILLS - {""})


def _squash(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def clean_name(name: str | None) -> str | None:
    """The name tidied: spaces, a leading number, a "Careers" tail, known second names.
    Pure; None stays None, and a name that is only spaces becomes ""."""
    if name is None:
        return None
    s = _SPACES.sub(" ", name).strip()
    s = _LEADING_NUMBER.sub("", s)
    s = _CAREERS_SUFFIX.sub("", s)
    return DISPLAY_ALIASES.get(dedup.company_key(s), s)


def is_reposter(name: str | None) -> bool:
    return dedup.company_key(name) in REPOSTERS


def is_via(name: str | None) -> bool:
    """Whether this is a stored "via <reposter>" mark rather than an employer's name."""
    return bool(name) and name.startswith(VIA) and is_reposter(name[len(VIA) :])


def is_confidential(name: str | None) -> bool:
    """Whether this name says the employer is not named ("Confidential", "Vertraulich", and
    the stored "Unnamed client" mark itself, so a later run can still find the employer)."""
    return dedup.company_key(name) in CONFIDENTIAL


def _looks_like_slug(name: str) -> bool:
    return (
        bool(name) and " " not in name and name.isalnum() and (name.islower() or name[1:].islower())
    )


def _spellings(squashed: str, text: str) -> list[str]:
    """Every run of words in the text whose letters and digits, lower-cased, are exactly
    `squashed` ("Hudson River Trading" for "hudsonrivertrading"). Pure."""
    found: list[str] = []
    if len(squashed) < 2:
        return found
    tokens = list(_TOKEN.finditer(text or ""))
    for i, first in enumerate(tokens):
        acc = ""
        for tok in tokens[i : i + 6]:
            acc += _squash(tok.group())
            if acc == squashed:
                found.append(text[first.start() : tok.end()])
                break
            if not squashed.startswith(acc):
                break
    return found


def _best_spelling(squashed: str, text: str) -> str | None:
    """The spelling the text uses most for this name, when it is a proper one: it has a
    capital letter, and is in capitals only when every word is short (ABN AMRO, SAP), so a
    shouted heading does not become the name. Pure."""
    good = [
        s
        for s in _spellings(squashed, text)
        if any(c.isupper() for c in s) and (not s.isupper() or all(len(w) <= 4 for w in s.split()))
    ]
    return Counter(good).most_common(1)[0][0] if good else None


def fix_case(name: str, text: str | None) -> str:
    """A slug-looking name spelled as the posting spells it; any other name unchanged.
    A feed's slug can carry a short tail after the name ("Vinteden", "Coreweaveu"), so up
    to two trailing letters are tried off when the whole slug is not in the text. Pure."""
    if not _looks_like_slug(name):
        return name
    squashed = _squash(name)
    for cut in (0, 1, 2):
        stem = squashed[: len(squashed) - cut]
        if len(stem) < 4 and cut:
            break
        found = _best_spelling(stem, text or "")
        if found:
            return found
    return name


def _site_label(url: str | None) -> str | None:
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    parts = [p for p in host.split(".") if p and p != "www"]
    if len(parts) < 2:
        return None
    label = parts[-2]
    if label in ("co", "com", "org", "net", "ac") and len(parts) >= 3:
        label = parts[-3]
    return label


def _trim(name: str) -> str:
    while True:
        rest = _GLUED_LABEL.sub("", name, count=1)
        if rest == name or rest.lower() not in _NAV_WORDS:
            break
        name = rest
    if " " in name:  # a one-word name ending so ("FastCompany") is the name itself
        name = _GLUED_TAIL.sub("", name)
    words = name.rstrip(".,'’").split()
    while len(words) > 1 and words[0].lower() in _OPENERS:
        words.pop(0)
    while len(words) > 1 and words[-1].lower() in _CONNECTORS:
        words.pop()
    return " ".join(words)


def employer_in_text(
    text: str | None, url: str | None = None, *, not_this: str | None = None
) -> str | None:
    """The employer a reposted posting names, or None. The link's site name wins when the
    text spells it out; then the name the employer cues agree on most, ties broken by how
    often the name appears. `not_this` (the reposter) and other reposters are never the
    answer. Pure."""
    text = text or ""
    skip = {dedup.company_key(not_this)} | set(REPOSTERS)
    label = _site_label(url)
    if label and label not in skip:
        found = _best_spelling(label, text)
        if found:
            return found
    votes: Counter[str] = Counter()
    for cue in _CUES:
        for m in cue.finditer(text):
            name = _trim(m.group("name"))
            key = dedup.company_key(name)
            if name.lower() in _NOT_NAMES or key in skip | {""} or key in _not_employers():
                continue
            votes[name] += 1
    if not votes:
        return None
    return max(votes, key=lambda n: (votes[n], text.count(n), -len(n)))


def employer_of(company: str | None, text: str | None, url: str | None = None) -> str | None:
    """The name to store as this posting's company (module docstring). Pure."""
    name = clean_name(company)
    if not name:
        return name
    if is_via(name):
        name = name[len(VIA) :]
    if is_reposter(name):
        found = employer_in_text(text, url, not_this=name)
        if found:
            return clean_name(found)
        return VIA + name
    if is_confidential(name):
        found = employer_in_text(text, url, not_this=name)
        return clean_name(found) if found else UNNAMED
    return fix_case(name, text)
